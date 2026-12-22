"""RFC 8785 (JCS) canonical_proposal_v1 serialization and SHA-256 digest verification tests."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime

import pytest

from analystflow.analytical.canonical_jcs import (
    CanonicalSerializationError,
    _serialize_jcs_number,
    compute_canonical_proposal_hash,
    compute_request_fingerprint,
    jcs_serialize,
    parse_json_strict_no_duplicates,
)

pytestmark = [pytest.mark.unit, pytest.mark.security]


def test_rfc8785_appendix_b_number_vectors() -> None:
    """Verify official RFC 8785 Appendix B ECMAScript Number::toString(10) vectors."""
    vectors = [
        (333333333.33333329, "333333333.3333333"),
        (1e30, "1e+30"),
        (4.50, "4.5"),
        (2e-3, "0.002"),
        (0.000000000000000000000000001, "1e-27"),
        (-0.0, "0"),
        (0.0, "0"),
        (1e-6, "0.000001"),
        (1e-7, "1e-7"),
        (1e20, "100000000000000000000"),
        (1e21, "1e+21"),
        (5e-324, "5e-324"),
        (1.7976931348623157e308, "1.7976931348623157e+308"),
        (-1e-7, "-1e-7"),
        (-1e21, "-1e+21"),
    ]
    for value, expected in vectors:
        assert _serialize_jcs_number(value) == expected, f"Failed for {value!r}"


def test_rfc8785_section_3_2_3_utf16_property_ordering() -> None:
    """Verify UTF-16 code-unit sorting matches RFC 8785 Section 3.2.3 (BMP vs supplementary)."""
    # U+1F600 (UTF-16 surrogates 0xD83D 0xDE00) sorts BEFORE U+FB33 and U+E000.
    obj = {
        "\u20ac": "Euro Sign",
        "\r": "Carriage Return",
        "\ufb33": "Hebrew Letter Dalet With Dagesh",
        "1": "One",
        "\U0001f600": "Emoji: Grinning Face",
        "\u0080": "Control",
        "\u00f6": "Latin Small Letter O With Diaeresis",
    }

    expected = (
        '{"\\r":"Carriage Return",'
        '"1":"One",'
        '"\u0080":"Control",'
        '"\u00f6":"Latin Small Letter O With Diaeresis",'
        '"\u20ac":"Euro Sign",'
        '"\U0001f600":"Emoji: Grinning Face",'
        '"\ufb33":"Hebrew Letter Dalet With Dagesh"}'
    )
    assert jcs_serialize(obj) == expected


def test_rfc8785_array_order_preservation_and_literal_utf8_escaping() -> None:
    """Verify array ordering is preserved and non-ASCII characters stay literal UTF-8."""
    payload = {
        "b": [3, 1, 2],
        "a": {"text": 'café\t"line"\n\\/\b\f\u0007', "nested": True, "empty": None},
    }
    out = jcs_serialize(payload)
    assert out == (
        '{"a":{"empty":null,"nested":true,'
        '"text":"café\\t\\"line\\"\\n\\\\/\\b\\f\\u0007"},"b":[3,1,2]}'
    )


def test_rfc8785_domain_nfc_and_utc_normalization() -> None:
    """Verify domain NFC normalization and UTC timestamp formatting produce identical digests."""
    decomposed = "cafe\u0301"  # NFD
    composed = "caf\u00e9"  # NFC
    dt_utc = datetime(2026, 12, 22, 10, 30, 0, tzinfo=UTC)
    jcs_a, hash_a = compute_canonical_proposal_hash(
        {"canonical_schema_version": "1.0", "name": decomposed, "ts": dt_utc}
    )
    jcs_b, hash_b = compute_canonical_proposal_hash(
        {"canonical_schema_version": "1.0", "name": composed, "ts": dt_utc}
    )
    assert jcs_a == jcs_b
    assert hash_a == hash_b
    assert hash_a == hashlib.sha256(jcs_a.encode("utf-8")).hexdigest()


def test_rfc8785_rejects_invalid_numbers_unicode_duplicates_and_naive_datetimes() -> None:
    """Fail closed on NaN, Inf, >2^53-1 ints, surrogates, dup/NFC collisions, and naive dates."""
    with pytest.raises(CanonicalSerializationError, match="Non-finite"):
        jcs_serialize({"x": math.nan})
    with pytest.raises(CanonicalSerializationError, match="Non-finite"):
        jcs_serialize({"x": math.inf})
    with pytest.raises(CanonicalSerializationError, match="Non-finite"):
        jcs_serialize({"x": -math.inf})
    with pytest.raises(CanonicalSerializationError, match="IEEE-754"):
        jcs_serialize({"x": 2**53})
    with pytest.raises(CanonicalSerializationError, match="IEEE-754"):
        jcs_serialize({"x": -(2**53)})
    with pytest.raises(CanonicalSerializationError, match="surrogate"):
        jcs_serialize({"x": "\ud800"})
    with pytest.raises(CanonicalSerializationError, match="Duplicate"):
        parse_json_strict_no_duplicates('{"a": 1, "a": 2}')
    with pytest.raises(CanonicalSerializationError, match="Non-finite"):
        parse_json_strict_no_duplicates('{"a": NaN}')
    with pytest.raises(CanonicalSerializationError, match="collision"):
        compute_canonical_proposal_hash(
            {"canonical_schema_version": "1.0", "cafe\u0301": 1, "caf\u00e9": 2}
        )
    with pytest.raises(CanonicalSerializationError, match="timezone"):
        compute_canonical_proposal_hash(
            {"canonical_schema_version": "1.0", "ts": datetime(2026, 12, 22, 10, 30, 0)}
        )


def test_rfc8785_negative_zero_and_fingerprint_determinism() -> None:
    """Verify -0.0 and 0 normalize identically and request fingerprints are deterministic."""
    fp1 = compute_request_fingerprint({"b": -0.0, "a": 1})
    fp2 = compute_request_fingerprint({"a": 1, "b": 0})
    fp3 = compute_request_fingerprint({"a": 1, "b": 2})
    assert fp1 == fp2
    assert fp1 != fp3
