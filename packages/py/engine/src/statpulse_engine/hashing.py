"""JSON canonique et empreintes sha256 (variables figées, journal)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any


def _default(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"non sérialisable : {type(value)!r}")


def canonical_json(value: Any) -> str:
    """Sérialisation déterministe : clés triées, sans espaces, caractères non échappés."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_default
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_hash(value: Any) -> str:
    return sha256_hex(canonical_json(value))
