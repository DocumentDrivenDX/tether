"""Collect exact pytest node ids through its public plugin API."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest
from public_test_ids import validate_public_test_id


def _validated_ids(items: list[pytest.Item]) -> list[str]:
    nodes = [item.nodeid for item in items]
    try:
        for node in nodes:
            validate_public_test_id(node)
    except ValueError:
        pytest.exit("test_id_contains_credential_shape", returncode=1)
    return nodes


class Inventory:
    def __init__(self, destination: Path) -> None:
        self.destination = destination

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        _validated_ids(items)

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_finish(self, session: pytest.Session) -> None:
        # pytest calls this in finally even when modifyitems exits. Validate
        # before our destination write and the default terminal reporter.
        nodes = _validated_ids(session.items)
        self.destination.write_text(json.dumps(nodes), encoding="utf-8")


def check_inventory(nodes: list[str], path: Path, *, update: bool) -> int:
    if not nodes or len(nodes) != len(set(nodes)) or any(len(n.splitlines()) != 1 for n in nodes):
        raise ValueError("invalid_test_inventory")
    current = "".join(f"{node}\n" for node in sorted(nodes))
    if update:
        path.write_text(current, encoding="utf-8")
        return 0
    if path.is_file() and path.read_text(encoding="utf-8") == current:
        return 0
    print(
        "Test inventory changed. Run 'make test-inventory' and review the diff before committing."
    )
    return 1


def collect(destination: Path, paths: list[str], *, update: bool = False) -> int:
    code = int(
        pytest.main(
            ["--collect-only", "-q", "--no-cov", *paths],
            plugins=[Inventory(destination)],
        )
    )
    # Only the full checkout has a pinned inventory. Focused collections and
    # the independent embedder's copy of this script have different test roots.
    if not code and not paths and Path.cwd() == Path(__file__).resolve().parents[1]:
        nodes = json.loads(destination.read_text(encoding="utf-8"))
        return check_inventory(nodes, Path(__file__).with_name("test-inventory.txt"), update=update)
    return code


def main() -> int:
    if sys.argv[1:] in ([], ["--update"]):
        with tempfile.TemporaryDirectory() as directory:
            return collect(Path(directory) / "cases.json", [], update=len(sys.argv) == 2)
    return collect(Path(sys.argv[1]), sys.argv[2:])


if __name__ == "__main__":
    raise SystemExit(main())
