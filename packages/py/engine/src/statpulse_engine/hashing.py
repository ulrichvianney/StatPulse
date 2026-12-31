"""JSON canonique et empreintes sha256 (variables figées, journal)."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from decimal import Decimal
from typing import Any


def _default(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"non sérialisable : {type(value)!r}")


# À partir de 1e16, Python écrit un flottant avec un exposant (`1e+16`) ; PostgreSQL rend ces
# mêmes chiffres sans exposant, complétés de zéros, donc relus comme un entier.
_EXPONENT_FROM = 1e16


def _as_stored(value: Any) -> Any:
    """Les nombres tels que JSONB (`numeric`) les rendra : `-0.0` -> `0.0`, `1e+16` -> entier."""
    if isinstance(value, float):
        if value == 0.0:
            return 0.0
        if math.isfinite(value) and abs(value) >= _EXPONENT_FROM:
            return int(Decimal(repr(value)))  # chiffres courts de Python, puis des zéros
        return value
    if isinstance(value, dict):
        return {k: _as_stored(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_as_stored(v) for v in value]
    return value


def canonical_json(value: Any) -> str:
    """Sérialisation déterministe : clés triées, sans espaces, caractères non échappés.

    Les nombres y sont écrits comme PostgreSQL les relira d'une colonne JSONB, pour qu'une
    empreinte recalculée sur le contenu relu soit la même (`tests/test_jsonb_roundtrip.py`).
    """
    return json.dumps(
        _as_stored(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_default,
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_hash(value: Any) -> str:
    return sha256_hex(canonical_json(value))
