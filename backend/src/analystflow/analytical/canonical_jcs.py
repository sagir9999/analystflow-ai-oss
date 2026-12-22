"""Standards-compliant RFC 8785 (JCS) serializer and canonical_proposal_v1 SHA-256 digester.

Implements:
- RFC 8785 Section 3.2.2.2 literal UTF-8 string escaping
- RFC 8785 Section 3.2.2.3 / ES2015 Number::toString(10) finite IEEE-754 serialization
- RFC 8785 Section 3.2.3 recursive UTF-16BE code-unit object key sorting
- Preservation of array element ordering and zero insignificant whitespace
- Strict rejection of non-finite floats, lone surrogates, unsupported types,
  duplicate keys (including NFC normalization-induced key collisions), and
  integers outside the IEEE-754 safe range (|v| > 2^53 - 1).

Zero third-party dependencies.
"""

from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from datetime import datetime
from decimal import Decimal
from typing import Any

from analystflow.analytical.numerical import format_utc_timestamp, normalize_decimal

_JS_MAX_SAFE_INT = 9007199254740991
_CANONICAL_SCHEMA_VERSION = "1.0"


class CanonicalSerializationError(ValueError):
    """Raised when input violates RFC 8785 JCS or canonical_proposal_v1 invariants."""


def _validate_unicode_scalar_string(value: str) -> None:
    """Reject strings containing unpaired UTF-16 surrogate code points."""
    for ch in value:
        cp = ord(ch)
        if 0xD800 <= cp <= 0xDFFF:
            raise CanonicalSerializationError("Invalid unpaired UTF-16 surrogate in string.")


def _serialize_jcs_string(value: str) -> str:
    """Serialize a string per RFC 8785 Section 3.2.2.2 without unnecessary escaping."""
    _validate_unicode_scalar_string(value)
    out: list[str] = ['"']
    for ch in value:
        cp = ord(ch)
        if cp == 0x22:
            out.append('\\"')
        elif cp == 0x5C:
            out.append("\\\\")
        elif cp == 0x08:
            out.append("\\b")
        elif cp == 0x0C:
            out.append("\\f")
        elif cp == 0x0A:
            out.append("\\n")
        elif cp == 0x0D:
            out.append("\\r")
        elif cp == 0x09:
            out.append("\\t")
        elif cp < 0x20:
            out.append(f"\\u{cp:04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _serialize_jcs_number(value: int | float) -> str:
    """Serialize a finite IEEE-754 double per RFC 8785 Section 3.2.2.3 (ES2015)."""
    if isinstance(value, bool):
        raise CanonicalSerializationError("Boolean is not a JSON number.")
    if isinstance(value, int):
        if abs(value) > _JS_MAX_SAFE_INT:
            raise CanonicalSerializationError(
                "Integer exceeds IEEE-754 safe precision (2^53 - 1); use canonical decimal string."
            )
        return "0" if value == 0 else str(value)

    if math.isnan(value) or math.isinf(value):
        raise CanonicalSerializationError("Non-finite float rejected by RFC 8785 JCS.")
    if value == 0.0:
        return "0"

    sign = "-" if value < 0.0 else ""
    abs_val = abs(value)

    # Python's repr(float) produces the shortest decimal digits that round-trip to the
    # exact IEEE-754 double (David Gay's dtoa / Ryu semantics).
    raw = repr(abs_val).lower()
    if "e" in raw:
        mantissa_str, exp_str = raw.split("e", 1)
        exp = int(exp_str)
    else:
        mantissa_str = raw
        exp = 0

    if "." in mantissa_str:
        int_part, frac_part = mantissa_str.split(".", 1)
        digits = int_part + frac_part
        exp -= len(frac_part)
    else:
        digits = mantissa_str

    # Strip leading zeros (defensive) and trailing zeros to get shortest significand `s`.
    digits = digits.lstrip("0")
    stripped = digits.rstrip("0")
    trailing_zeros = len(digits) - len(stripped)
    digits = stripped
    exp += trailing_zeros

    k = len(digits)
    n = exp + k  # ES2015 exponent such that abs_val == int(digits) * 10^(n - k)

    if k <= n <= 21:
        body = digits + ("0" * (n - k))
    elif 0 < n <= 21:
        body = f"{digits[:n]}.{digits[n:]}"
    elif -6 < n <= 0:
        body = "0." + ("0" * (-n)) + digits
    else:
        exp_val = n - 1
        exp_sign = "+" if exp_val >= 0 else "-"
        exp_abs = abs(exp_val)
        if k == 1:
            body = f"{digits}e{exp_sign}{exp_abs}"
        else:
            body = f"{digits[0]}.{digits[1:]}e{exp_sign}{exp_abs}"

    return sign + body


def _jcs_utf16_sort_key(key: str) -> bytes:
    """RFC 8785 Section 3.2.3 comparator: unsigned 16-bit UTF-16 code units."""
    _validate_unicode_scalar_string(key)
    return key.encode("utf-16-be")


def jcs_serialize(value: Any) -> str:
    """Serialize a strict JSON value according to RFC 8785 (JCS)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return _serialize_jcs_number(value)
    if isinstance(value, str):
        return _serialize_jcs_string(value)
    if isinstance(value, list):
        return "[" + ",".join(jcs_serialize(item) for item in value) + "]"
    if isinstance(value, dict):
        items: list[tuple[str, Any]] = []
        for k, v in value.items():
            if not isinstance(k, str):
                raise CanonicalSerializationError(
                    f"JSON object key must be str, got {type(k).__name__}."
                )
            _validate_unicode_scalar_string(k)
            items.append((k, v))
        items.sort(key=lambda pair: _jcs_utf16_sort_key(pair[0]))
        return (
            "{" + ",".join(f"{_serialize_jcs_string(k)}:{jcs_serialize(v)}" for k, v in items) + "}"
        )
    raise CanonicalSerializationError(
        f"Unsupported runtime type for RFC 8785 JCS: {type(value).__name__}."
    )


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise CanonicalSerializationError(f"Duplicate JSON object key rejected: {k!r}.")
        out[k] = v
    return out


def parse_json_strict_no_duplicates(raw_json: str) -> Any:
    """Parse JSON rejecting duplicate keys and non-finite constants."""

    def _reject_const(token: str) -> Any:
        raise CanonicalSerializationError(f"Non-finite JSON constant rejected: {token}.")

    return json.loads(
        raw_json,
        object_pairs_hook=_reject_duplicate_json_keys,
        parse_constant=_reject_const,
    )


def normalize_proposal_domain_value(value: Any) -> Any:
    """Apply HUMAN_GOVERNANCE.md Stage-1 pre-serialization normalization prior to JCS.

    - Strings normalized to Unicode NFC (rejecting lone surrogates).
    - Object keys normalized to Unicode NFC (rejecting normalization-induced collisions).
    - Aware datetimes formatted as canonical UTC ISO-8601 `YYYY-MM-DDTHH:MM:SS.ffffffZ`.
    - Decimals formatted as exact normalized decimal strings.
    - `-0.0` normalized to integer `0`.
    - Non-finite floats and integers outside `[-2^53+1, 2^53-1]` rejected.
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        _validate_unicode_scalar_string(value)
        return unicodedata.normalize("NFC", value)
    if isinstance(value, int):
        if abs(value) > _JS_MAX_SAFE_INT:
            raise CanonicalSerializationError(
                "Integer exceeds IEEE-754 safe precision; encode as canonical decimal string."
            )
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise CanonicalSerializationError("Non-finite float rejected in canonical proposal.")
        if value == 0.0:
            return 0
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CanonicalSerializationError("Non-finite Decimal rejected in canonical proposal.")
        return normalize_decimal(value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise CanonicalSerializationError(
                "Naive datetime rejected; timezone-aware UTC datetime required."
            )
        return format_utc_timestamp(value)
    if isinstance(value, list | tuple):
        return [normalize_proposal_domain_value(item) for item in value]
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for raw_k, raw_v in value.items():
            if not isinstance(raw_k, str):
                raise CanonicalSerializationError(
                    f"Canonical object key must be str, got {type(raw_k).__name__}."
                )
            _validate_unicode_scalar_string(raw_k)
            norm_k = unicodedata.normalize("NFC", raw_k)
            if norm_k in normalized:
                raise CanonicalSerializationError(
                    f"Unicode NFC normalization caused duplicate key collision for {norm_k!r}."
                )
            normalized[norm_k] = normalize_proposal_domain_value(raw_v)
        return normalized
    raise CanonicalSerializationError(
        f"Unsupported type in canonical proposal normalization: {type(value).__name__}."
    )


def compute_canonical_proposal_hash(payload: dict[str, Any]) -> tuple[str, str]:
    """Compute `(canonical_jcs_json, sha256_hex)` for a `canonical_proposal_v1` payload."""
    normalized = normalize_proposal_domain_value(payload)
    if not isinstance(normalized, dict):
        raise CanonicalSerializationError("Canonical proposal payload must be a JSON object.")
    if normalized.get("canonical_schema_version") != _CANONICAL_SCHEMA_VERSION:
        raise CanonicalSerializationError(
            f"Expected canonical_schema_version == {_CANONICAL_SCHEMA_VERSION!r}."
        )
    serialized = jcs_serialize(normalized)
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return serialized, digest


def compute_request_fingerprint(payload: Any) -> str:
    """Compute deterministic RFC 8785 SHA-256 fingerprint for persistent idempotency checks."""
    normalized = normalize_proposal_domain_value(payload)
    serialized = jcs_serialize(normalized)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
