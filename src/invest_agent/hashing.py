"""Canonical JSON serialisation and content hashing.

Hashes cover material content only. Decimals are rendered in fixed-point
normalised form so that ``Decimal("10")`` and ``Decimal("10.00")`` hash the
same; datetimes are rendered as UTC ISO-8601.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel


def canonical_decimal(d: Decimal) -> str:
    n = d.normalize()
    s = format(n, "f")
    return "0" if s in ("-0", "0") else s


def _normalise(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return _normalise(obj.model_dump(mode="python"))
    if isinstance(obj, Decimal):
        return {"$dec": canonical_decimal(obj)}
    if isinstance(obj, datetime):
        if obj.tzinfo is None:
            raise ValueError("naive datetime cannot be hashed; use UTC-aware datetimes")
        return {"$dt": obj.astimezone(UTC).isoformat()}
    if isinstance(obj, date):
        return {"$date": obj.isoformat()}
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {str(k): _normalise(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [_normalise(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted((_normalise(v) for v in obj), key=lambda x: json.dumps(x, sort_keys=True))
    if isinstance(obj, float):
        raise ValueError("floats are not allowed in hashed financial content")
    return obj


def canonical_json(obj: Any) -> str:
    return json.dumps(_normalise(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_hex(text: str | bytes) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(data).hexdigest()


def content_hash(obj: Any) -> str:
    return sha256_hex(canonical_json(obj))
