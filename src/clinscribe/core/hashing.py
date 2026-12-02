"""Canonical JSON and content hashes.

A content hash is the permanent name of one exact version of a record. For that to
work, the same data must always serialise to the same bytes, whatever order the
keys arrived in. `canonical_json` guarantees that.
"""

import hashlib
import json
from typing import Any


def canonical_json(obj: Any) -> bytes:
    """Serialise to bytes with sorted keys, no extra whitespace, UTF-8."""
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_hash(obj: Any) -> str:
    """SHA-256 of the canonical JSON form of `obj` (64 hex characters)."""
    return sha256_hex(canonical_json(obj))
