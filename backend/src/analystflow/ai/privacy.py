"""Deny-by-default privacy classification and outbound AI data-policy enforcement.

Satisfies:
- `NFR-PRV-001` (minimize outbound transfers; raw rows denied by default)
- `NFR-PRV-004` (redacted logs and errors)
- `NFR-PRV-008` (deny-by-default active even if `FR-DAT-014` misses sensitive fields)
- `SECURITY_ARCHITECTURE.md` (classification tiers, secret/path blocking, small-group leakage)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from analystflow.ai.schemas.contracts import (
    AIContextItem,
    AIGatewayRequest,
    DataClassification,
    PayloadKind,
)

PRIVACY_POLICY_VERSION = "privacy-gateway-v1"

_BLOCKED_PAYLOAD_KINDS: frozenset[PayloadKind] = frozenset(
    {
        PayloadKind.RAW_DATASET_ROWS,
        PayloadKind.CREDENTIALS_OR_SECRETS,
        PayloadKind.UNCLASSIFIED,
    }
)

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
    ("github_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{16,}=*")),
    (
        "secret_assignment",
        re.compile(
            r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)"
            r"\s*[:=]\s*(?!\[REDACTED\]|<redacted>|none|null)[\"']?[^\s\"',;]{6,}"
        ),
    ),
    ("dotenv_reference", re.compile(r"(?i)(?:^|[\s/\\])\.env(?:\.[a-z0-9_-]+)?\b")),
)

_HOST_OR_STORAGE_PATH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("windows_drive_path", re.compile(r"\b[A-Za-z]:\\(?:[^\\\s]+\\)+[^\\\s]*")),
    ("windows_unc_path", re.compile(r"\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9._$-]+")),
    (
        "unix_host_path",
        re.compile(r"(?:^|[\s\"'])/(?:home|Users|var|etc|root|opt|tmp)/[^\s\"']+"),
    ),
    ("env_path_placeholder", re.compile(r"(?i)%LOCALAPPDATA%|\$\{LOCALAPPDATA\}")),
    ("storage_uri", re.compile(r"(?i)\b(?:s3|gs|az|file)://[^\s\"']+")),
    (
        "internal_storage_key",
        re.compile(r"(?i)\bworkspaces/[0-9a-f-]{8,}/datasets/[^\s\"']+"),
    ),
)

# Simple heuristics catching CSV-style or JSON-array row dumps masquerading as metadata.
_RAW_ROW_CSV_LINE_RE = re.compile(r"(?:^|\n)[^\n,]{1,64}(?:,[^\n,]{1,64}){4,}")
_RAW_ROW_JSON_ARRAY_RE = re.compile(r"\[\s*\{[^{}]{4,}\}\s*(?:,\s*\{[^{}]{4,}\}\s*)+\]")
_UNFLAGGED_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("ssn_like", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
)


@dataclass(frozen=True, slots=True)
class PrivacyPolicy:
    """Immutable deny-by-default outbound transmission policy configuration."""

    policy_version: str = PRIVACY_POLICY_VERSION
    allow_confidential_metadata: bool = False
    allow_redacted_pii_metadata: bool = False
    min_small_group_count: int = 5
    max_csv_like_lines: int = 3
    block_host_paths: bool = True


@dataclass(frozen=True, slots=True)
class PrivacyDecision:
    """Structured privacy-gateway decision without leaking matched sensitive text."""

    allowed: bool
    policy_version: str
    reason: str
    rule_code: str | None = None
    offending_label: str | None = None


def _scan_text_for_secrets(text: str) -> str | None:
    for rule_name, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return rule_name
    return None


def _scan_text_for_paths(text: str) -> str | None:
    for rule_name, pattern in _HOST_OR_STORAGE_PATH_PATTERNS:
        if pattern.search(text):
            return rule_name
    return None


def _looks_like_raw_row_dump(text: str, *, max_csv_like_lines: int) -> bool:
    if _RAW_ROW_JSON_ARRAY_RE.search(text):
        return True
    matches = _RAW_ROW_CSV_LINE_RE.findall(text)
    return len(matches) >= max_csv_like_lines


def _scan_text_for_unflagged_pii(text: str) -> str | None:
    for rule_name, pattern in _UNFLAGGED_PII_PATTERNS:
        if pattern.search(text):
            return rule_name
    return None


def _evaluate_context_item(item: AIContextItem, policy: PrivacyPolicy) -> PrivacyDecision | None:
    if item.kind in _BLOCKED_PAYLOAD_KINDS:
        return PrivacyDecision(
            allowed=False,
            policy_version=policy.policy_version,
            reason=f"Payload kind '{item.kind.value}' is denied by outbound privacy policy.",
            rule_code="blocked_payload_kind",
            offending_label=item.label,
        )

    if item.classification == DataClassification.HIGHLY_SENSITIVE:
        return PrivacyDecision(
            allowed=False,
            policy_version=policy.policy_version,
            reason="Data classified as 'highly_sensitive' is denied unconditionally.",
            rule_code="classification_highly_sensitive_blocked",
            offending_label=item.label,
        )

    if (
        item.classification == DataClassification.CONFIDENTIAL
        and not policy.allow_confidential_metadata
    ):
        return PrivacyDecision(
            allowed=False,
            policy_version=policy.policy_version,
            reason="Data classified as 'confidential' is denied by default.",
            rule_code="classification_confidential_blocked",
            offending_label=item.label,
        )

    if item.contains_pii_flag and not policy.allow_redacted_pii_metadata:
        return PrivacyDecision(
            allowed=False,
            policy_version=policy.policy_version,
            reason="Context item flagged as containing potential PII is denied by default.",
            rule_code="pii_flagged_blocked",
            offending_label=item.label,
        )

    if (
        item.small_group_cell_count is not None
        and 0 < item.small_group_cell_count < policy.min_small_group_count
    ):
        return PrivacyDecision(
            allowed=False,
            policy_version=policy.policy_version,
            reason=(
                "Aggregate with small group cell count below minimum privacy threshold "
                "is denied due to re-identification risk."
            ),
            rule_code="small_group_reidentification_risk",
            offending_label=item.label,
        )

    secret_rule = _scan_text_for_secrets(item.content) or _scan_text_for_secrets(item.label)
    if secret_rule is not None:
        return PrivacyDecision(
            allowed=False,
            policy_version=policy.policy_version,
            reason="Potential credential or secret detected in outbound context payload.",
            rule_code=f"secret_detected:{secret_rule}",
            offending_label=item.label,
        )

    if policy.block_host_paths:
        path_rule = _scan_text_for_paths(item.content) or _scan_text_for_paths(item.label)
        if path_rule is not None:
            return PrivacyDecision(
                allowed=False,
                policy_version=policy.policy_version,
                reason="Host or internal storage path detected in outbound context payload.",
                rule_code=f"path_detected:{path_rule}",
                offending_label=item.label,
            )

    if item.kind in (
        PayloadKind.DATASET_SCHEMA_SUMMARY,
        PayloadKind.PROFILE_AGGREGATE,
        PayloadKind.OBJECTIVE_METADATA,
        PayloadKind.REVIEWER_FEEDBACK,
    ) and _looks_like_raw_row_dump(item.content, max_csv_like_lines=policy.max_csv_like_lines):
        return PrivacyDecision(
            allowed=False,
            policy_version=policy.policy_version,
            reason="Potential raw tabular row dump detected in outbound context payload.",
            rule_code="raw_row_dump_detected",
            offending_label=item.label,
        )

    pii_rule = _scan_text_for_unflagged_pii(item.content) or _scan_text_for_unflagged_pii(
        item.label
    )
    if pii_rule is not None:
        return PrivacyDecision(
            allowed=False,
            policy_version=policy.policy_version,
            reason="Potential unflagged PII detected regardless of caller classification.",
            rule_code=f"unflagged_pii_detected:{pii_rule}",
            offending_label=item.label,
        )

    return None


def evaluate_privacy_policy(
    request: AIGatewayRequest,
    *,
    policy: PrivacyPolicy | None = None,
) -> PrivacyDecision:
    """Evaluate deny-by-default privacy rules across system instructions and all context items."""
    active_policy = policy or PrivacyPolicy()

    system_secret = _scan_text_for_secrets(request.system_instruction)
    if system_secret is not None:
        return PrivacyDecision(
            allowed=False,
            policy_version=active_policy.policy_version,
            reason="Potential credential or secret detected in system instruction.",
            rule_code=f"secret_detected:{system_secret}",
            offending_label="system_instruction",
        )

    if active_policy.block_host_paths:
        system_path = _scan_text_for_paths(request.system_instruction)
        if system_path is not None:
            return PrivacyDecision(
                allowed=False,
                policy_version=active_policy.policy_version,
                reason="Host or internal storage path detected in system instruction.",
                rule_code=f"path_detected:{system_path}",
                offending_label="system_instruction",
            )

    for item in request.context_items:
        denial = _evaluate_context_item(item, active_policy)
        if denial is not None:
            return denial

    return PrivacyDecision(
        allowed=True,
        policy_version=active_policy.policy_version,
        reason="authorized_minimized_payload",
    )


def sanitize_error_detail(
    message: str,
    *,
    known_secrets: tuple[str, ...] = (),
    max_length: int = 240,
) -> str:
    """Scrub secret values, credential patterns, and host paths from error/log strings."""
    cleaned = message
    for secret in known_secrets:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    for _name, pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    for _name, pattern in _HOST_OR_STORAGE_PATH_PATTERNS:
        cleaned = pattern.sub("[REDACTED_PATH]", cleaned)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 3] + "..."
    return cleaned
