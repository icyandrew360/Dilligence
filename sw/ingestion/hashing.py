"""Deterministic JSON canonicalization and hashing utilities."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json_sha256(obj: Any) -> str:
    """Compute a stable SHA-256 hex digest for any JSON-serializable object."""
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
