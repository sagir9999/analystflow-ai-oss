"""Numerical representation and JSON serialization policies for Phase 4.1+.

Enforces strict separation between missing/undefined values (`None`), zero (`0` / `0.0`),
non-finite floating-point results (`NaN`/`±Infinity`), exact integer counts, fixed-precision
`Decimal` values, NumPy scalar unboxing, and UTC timestamp formatting (`HUMAN_GOVERNANCE.md`).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd


class NonFiniteNumberError(ValueError):
    """Raised when NaN, Infinity, or -Infinity appears where finite numbers are required."""


class UnsupportedNumericalValueError(ValueError):
    """Raised when an unsupported or ambiguous value type is serialized numerically."""


@dataclass(frozen=True, slots=True)
class NumericalTolerancePolicy:
    """Placeholder policy establishing explicit separation of tolerance classes.

    Exact method-specific floating-point tolerances will be established alongside independently
    verified benchmark implementations (`BENCH-001`-`BENCH-007`) in subsequent Phase 4 increments.
    Exact integer counts and financial `Decimal` values never use floating-point tolerances.
    """

    exact_counts_require_equality: bool = True
    decimal_fields_preserve_precision: bool = True
    illustrative_float_rtol: float = 1e-8
    illustrative_float_atol: float = 1e-8


def format_utc_timestamp(value: datetime) -> str:
    """Format an aware datetime as canonical `YYYY-MM-DDTHH:MM:SS.ffffffZ` UTC text."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamps must be timezone-aware UTC datetimes.")
    normalized = value.astimezone(UTC)
    return normalized.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalize_float(value: float) -> float:
    """Reject non-finite floats and normalize signed `-0.0` to `0.0`."""
    if math.isnan(value) or math.isinf(value):
        raise NonFiniteNumberError(f"Non-finite floating-point value rejected: {value!r}")
    if value == 0.0:
        return 0.0
    return float(value)


def normalize_decimal(value: Decimal) -> str:
    """Validate finite `Decimal`, normalize `-0` / trailing formatting safely as decimal text."""
    if not value.is_finite():
        raise NonFiniteNumberError(f"Non-finite Decimal value rejected: {value!r}")
    if value == 0:
        return "0"
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def sanitize_exact_count(value: Any) -> int:
    """Return an exact non-negative integer count while rejecting booleans, NA, and floats."""
    if value is None or value is pd.NA or value is pd.NaT:
        raise UnsupportedNumericalValueError("Missing sentinel is not a valid integer count.")
    if isinstance(value, bool | np.bool_):
        raise UnsupportedNumericalValueError("Boolean values are not valid integer counts.")
    if isinstance(value, int | np.integer):
        result = int(value)
        if result < 0:
            raise UnsupportedNumericalValueError("Counts must not be negative.")
        return result
    raise UnsupportedNumericalValueError(
        f"Exact count must be an integer type, got {type(value).__name__}."
    )


def sanitize_json_value(value: Any, *, allow_missing_sentinels: bool = False) -> Any:
    """Recursively convert analytical values into finite, JSON-safe primitives.

    Preserves `None` (undefined/missing) distinctly from `0`, rejects non-finite floats or
    `Decimal` values, converts NumPy scalars cleanly, optionally converts `pd.NA`/`pd.NaT`
    only when `allow_missing_sentinels=True`, preserves exact integers and `Decimal` strings,
    and formats timezone-aware `datetime` values as UTC microsecond ISO strings.
    """
    if value is None:
        return None
    if value is pd.NA or value is pd.NaT:
        if allow_missing_sentinels:
            return None
        raise UnsupportedNumericalValueError(
            "Pandas missing sentinel requires explicit allow_missing_sentinels=True."
        )
    if isinstance(value, bool | np.bool_):
        return bool(value)
    if isinstance(value, int | np.integer):
        return int(value)
    if isinstance(value, float | np.floating):
        return normalize_float(float(value))
    if isinstance(value, Decimal):
        return normalize_decimal(value)
    if isinstance(value, datetime):
        return format_utc_timestamp(value)
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise UnsupportedNumericalValueError(
                    f"JSON object keys must be strings, got {type(key).__name__}."
                )
            sanitized[key] = sanitize_json_value(
                item, allow_missing_sentinels=allow_missing_sentinels
            )
        return sanitized
    if isinstance(value, list | tuple):
        return [
            sanitize_json_value(item, allow_missing_sentinels=allow_missing_sentinels)
            for item in value
        ]
    raise UnsupportedNumericalValueError(
        f"Unsupported analytical serialization type: {type(value).__name__}."
    )


def dumps_json_strict(payload: Any, *, allow_missing_sentinels: bool = False) -> str:
    """Serialize sanitized payloads using strict JSON (`allow_nan=False`)."""
    sanitized = sanitize_json_value(payload, allow_missing_sentinels=allow_missing_sentinels)
    return json.dumps(sanitized, allow_nan=False, separators=(",", ":"), sort_keys=True)
