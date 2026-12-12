"""Collect exact pytest node ids through its public plugin API."""

from __future__ import annotations

import hashlib
import json
import sys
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


def main() -> int:
    destination = Path(sys.argv[1])
    code = int(
        pytest.main(
            ["--collect-only", "-q", "--no-cov", *sys.argv[2:]],
            plugins=[Inventory(destination)],
        )
    )
    # Only the full checkout has a pinned inventory. Focused collections and
    # the independent embedder's copy of this script have different test roots.
    if not code and len(sys.argv) == 2 and Path.cwd() == Path(__file__).resolve().parents[1]:
        nodes = json.loads(destination.read_text(encoding="utf-8"))
        digest = hashlib.sha256("".join(f"{node}\n" for node in sorted(nodes)).encode()).hexdigest()
        expected = Path(__file__).with_name("test-inventory.sha256").read_text().strip()
        if digest != expected:
            print(f"Test inventory changed ({len(nodes)} cases, SHA-256 {digest}). Review IDs.")
            return 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
