"""Shared privacy guard for generated pytest node IDs."""

from __future__ import annotations

import re

_BEARER = re.compile(r"\bBearer[ \t]+\S+", re.IGNORECASE)
UNSAFE_TEST_ID = re.compile(
    _BEARER.pattern + r"|[A-Za-z][A-Za-z0-9+.-]*://[^/\s?#]*@", re.IGNORECASE
)


def validate_public_test_id(value: str) -> None:
    # Avoid scanning every possible scheme suffix in long parameter IDs.
    # The URL alternative can only match when its literal delimiter exists.
    pattern = UNSAFE_TEST_ID if "://" in value else _BEARER
    if pattern.search(value):
        raise ValueError("test_id_contains_credential_shape")


__all__ = ["UNSAFE_TEST_ID", "validate_public_test_id"]
