from __future__ import annotations

import os
import stat
import threading
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path

_SUFFIXES = ("", "-wal", "-shm", "-journal")
_LOCK = threading.Lock()


@contextmanager
def opening(path: Path) -> Generator[None]:
    with _LOCK:
        _make_parents(path.parent)
        _create(path)
        if not path.is_symlink():
            for suffix in _SUFFIXES:
                _tighten(path.with_name(path.name + suffix))
        yield


def _make_parents(directory: Path) -> None:
    missing: list[Path] = []
    while not directory.exists():
        missing.append(directory)
        directory = directory.parent
    for child in reversed(missing):
        try:
            child.mkdir(mode=0o700)
        except FileExistsError:
            if not child.is_dir():
                raise
        else:
            child.chmod(0o700, follow_symlinks=False)


def _create(path: Path) -> None:
    target = os.path.realpath(path)
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return
    try:
        os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)


def _tighten(path: Path) -> None:
    with suppress(FileNotFoundError, NotImplementedError):
        found = path.lstat()
        if not stat.S_ISREG(found.st_mode) or found.st_uid != os.geteuid():
            return
        mode = stat.S_IMODE(found.st_mode)
        if mode & 0o600 != mode:
            path.chmod(mode & 0o600, follow_symlinks=False)
