"""The session file and the directories made for it are private to the owner."""

import asyncio
import os
import stat
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from tether.stores.sqlite import SqliteStore
from tether.types.storage import RootBusy, SessionInit, StoreError

pytestmark = pytest.mark.anyio
OWNER = "fabricated-owner"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@contextmanager
def umask(value):
    previous = os.umask(value)
    try:
        yield
    finally:
        os.umask(previous)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


async def use(path: Path) -> None:
    store = await SqliteStore.open(path)
    try:
        await store.create(OWNER, SessionInit(title="fabricated"))
        for suffix in ("", "-wal", "-shm"):
            assert mode(path.with_name(path.name + suffix)) == 0o600
    finally:
        assert await store.aclose()


@pytest.mark.parametrize("value", [0o022, 0o277, 0o777])
async def test_new_sqlite_files_and_parents_are_private(tmp_path, value):
    path = tmp_path / "one" / "two" / "sessions.sqlite"
    existing = mode(tmp_path)
    with umask(value):
        await use(path)
        await use(path)
    assert mode(path) == 0o600
    assert mode(path.parent) == mode(path.parent.parent) == 0o700
    assert mode(tmp_path) == existing


async def test_existing_files_are_tightened_and_directories_are_not(tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    folder.chmod(0o755)
    path = folder / "sessions.sqlite"
    await use(path)
    path.chmod(0o664)
    await use(path)
    assert mode(path) == 0o600
    assert mode(folder) == 0o755


async def test_a_read_only_owner_mode_is_not_widened(tmp_path):
    path = tmp_path / "sessions.sqlite"
    await use(path)
    path.chmod(0o444)
    store = await SqliteStore.open(path)
    assert await store.aclose()
    assert mode(path) == 0o400


async def test_a_database_owned_by_another_user_opens_unchanged(tmp_path, monkeypatch):
    path = tmp_path / "sessions.sqlite"
    await use(path)
    path.chmod(0o660)
    other = path.stat().st_uid + 1
    monkeypatch.setattr(os, "geteuid", lambda: other)
    store = await SqliteStore.open(path)
    assert await store.aclose()
    assert mode(path) == 0o660


@pytest.mark.parametrize("exists", [True, False])
async def test_a_symlinked_database_target_is_private_only_when_new(tmp_path, exists):
    target = tmp_path / "target.sqlite"
    if exists:
        await use(target)
        target.chmod(0o644)
    path = tmp_path / "sessions.sqlite"
    path.symlink_to(target)
    with umask(0o022):
        store = await SqliteStore.open(path)
        assert await store.aclose()
    assert path.is_symlink()
    assert mode(target) == (0o644 if exists else 0o600)


async def test_a_symlinked_wal_target_is_not_chmodded(tmp_path):
    path = tmp_path / "sessions.sqlite"
    await use(path)
    target = tmp_path / "unrelated"
    target.touch()
    target.chmod(0o644)
    wal = path.with_name(path.name + "-wal")
    wal.unlink(missing_ok=True)  # it can outlive the close
    wal.symlink_to(target)
    with pytest.raises(StoreError):
        await SqliteStore.open(path)
    assert mode(target) == 0o644


@pytest.mark.parametrize("value", [0o022, 0o277])
@pytest.mark.parametrize("parent", [".", "one"])
async def test_concurrent_first_opens_share_one_private_database(tmp_path, value, parent):
    path = tmp_path / parent / "sessions.sqlite"
    with umask(value):
        await asyncio.gather(*(use(path) for _ in range(4)))
    assert mode(path) == 0o600


# Each child waits for a line so that both open together. RootBusy is retryable.
_CHILD = """
import asyncio, os, sys
from pathlib import Path
from test_sqlite_permissions import use_when_free
os.umask(0o077)
print("ready", flush=True)
sys.stdin.readline()
asyncio.run(use_when_free(Path(sys.argv[1])))
"""


async def use_when_free(path: Path) -> None:
    async with asyncio.timeout(30):
        while True:
            try:
                return await use(path)
            except RootBusy:
                await asyncio.sleep(0.01)


async def test_two_processes_first_open_under_a_restrictive_umask(tmp_path):
    path = tmp_path / "one" / "sessions.sqlite"
    environment = {"PYTHONPATH": os.pathsep.join(sys.path)}
    pipe = asyncio.subprocess.PIPE
    children = [
        await asyncio.create_subprocess_exec(
            sys.executable, "-c", _CHILD, str(path), env=environment, stdin=pipe, stdout=pipe
        )
        for _ in range(2)
    ]
    try:
        async with asyncio.timeout(60):
            for child in children:
                assert child.stdout is not None
                assert await child.stdout.readline() == b"ready\n"
            for child in children:
                assert child.stdin is not None
                child.stdin.write(b"go\n")
            assert [await child.wait() for child in children] == [0, 0]
    finally:
        for child in children:
            if child.returncode is None:
                child.kill()
                await child.wait()
    assert mode(path) == 0o600
    assert mode(path.parent) == 0o700


async def test_a_symlink_that_replaces_a_file_during_the_change_is_not_followed(
    tmp_path, monkeypatch
):
    path = tmp_path / "sessions.sqlite"
    await use(path)
    path.chmod(0o644)
    target = tmp_path / "unrelated"
    target.touch()
    target.chmod(0o644)
    change = Path.chmod

    def swap_then_change(self, *args, **kwargs):
        if self == path:
            self.unlink()
            self.symlink_to(target)
        change(self, *args, **kwargs)

    monkeypatch.setattr(Path, "chmod", swap_then_change)
    store = await SqliteStore.open(path)
    assert await store.aclose()
    assert path.is_symlink()
    assert mode(target) == 0o644


async def test_a_directory_made_by_someone_else_meanwhile_is_left_alone(tmp_path, monkeypatch):
    folder = tmp_path / "raced"
    make = Path.mkdir

    def lose(self, *args, **kwargs):
        make(self)
        self.chmod(0o750)
        raise FileExistsError(str(self))

    monkeypatch.setattr(Path, "mkdir", lose)
    await use(folder / "sessions.sqlite")
    assert mode(folder) == 0o750
