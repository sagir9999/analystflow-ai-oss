"""Typed contracts for the Phase 5.1 provider-neutral governed AI gateway."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from analystflow.core.config import Settings


class DataClassification(StrEnum):
    """Approved security classification tiers from SECURITY_ARCHITECTURE.md."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    HIGHLY_SENSITIVE = "highly_sensitive"


_CLASSIFICATION_RANK: dict[DataClassification, int] = {
    DataClassification.PUBLIC: 0,
    DataClassification.INTERNAL: 1,
    DataClassification.CONFIDENTIAL: 2,
    DataClassification.HIGHLY_SENSITIVE: 3,
}


def highest_classification(items: tuple[AIContextItem, ...]) -> DataClassification:
    """Return the strictest classification tier across context items (defaults to INTERNAL)."""
    if not items:
        return DataClassification.INTERNAL
    return max(items, key=lambda item: _CLASSIFICATION_RANK[item.classification]).classification


class AIPurpose(StrEnum):
    """Authorized non-authoritative AI reasoning purposes."""

    OBJECTIVE_INTERPRETATION = "objective_interpretation"
    CLARIFICATION_CHECK = "clarification_check"
    ANALYTICAL_PLAN_DRAFT = "analytical_plan_draft"
    TRANSFORMATION_PROPOSAL_DRAFT = "transformation_proposal_draft"
    RESULT_INTERPRETATION_DRAFT = "result_interpretation_draft"
    REPORT_DRAFT = "report_draft"


class PayloadKind(StrEnum):
    """Explicit classification of context payloads submitted to the AI gateway."""

    OBJECTIVE_METADATA = "objective_metadata"
    DATASET_SCHEMA_SUMMARY = "dataset_schema_summary"
    PROFILE_AGGREGATE = "profile_aggregate"
    TOOL_CATALOG_METADATA = "tool_catalog_metadata"
    REVIEWED_EVIDENCE_SUMMARY = "reviewed_evidence_summary"
    REVIEWER_FEEDBACK = "reviewer_feedback"
    RAW_DATASET_ROWS = "raw_dataset_rows"
    CREDENTIALS_OR_SECRETS = "credentials_or_secrets"
    UNCLASSIFIED = "unclassified"


class AIContextItem(BaseModel):
    """Single bounded context item fenced as untrusted data unless explicitly marked trusted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: str = Field(min_length=1, max_length=120)
    kind: PayloadKind
    classification: DataClassification
    content: str = Field(max_length=65536)
    trusted: bool = False
    contains_pii_flag: bool = False
    small_group_cell_count: int | None = Field(default=None, ge=0)


class AIModelConfig(BaseModel):
    """Explicit provider/model configuration without embedding secret API keys in payloads."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Literal["mock", "openai"] = "mock"
    model: str = Field(default="mock-deterministic-v1", min_length=1, max_length=128)
    timeout_seconds: float = Field(default=15.0, gt=0.0, le=120.0)
    max_output_tokens: int = Field(default=2048, gt=0, le=30000)
    input_cost_per_1k_tokens_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    output_cost_per_1k_tokens_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    allow_live_external_calls: bool = False

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        allow_live_external_calls: bool = False,
        timeout_seconds: float = 15.0,
        max_output_tokens: int = 2048,
        input_cost_per_1k_tokens_usd: Decimal = Decimal("0"),
        output_cost_per_1k_tokens_usd: Decimal = Decimal("0"),
    ) -> AIModelConfig:
        """Build typed provider config from centralized Settings without exposing `ai_api_key`."""
        model_name = settings.ai_model.strip() or (
            "mock-deterministic-v1" if settings.ai_provider == "mock" else "unconfigured-model"
        )
        effective_max_out = min(
            max_output_tokens, max(1, settings.ai_max_output_tokens_per_workflow)
        )
        return cls(
            provider=settings.ai_provider,
            model=model_name,
            timeout_seconds=min(
                timeout_seconds, float(settings.standard_operation_timeout_seconds)
            ),
            max_output_tokens=effective_max_out,
            input_cost_per_1k_tokens_usd=input_cost_per_1k_tokens_usd,
            output_cost_per_1k_tokens_usd=output_cost_per_1k_tokens_usd,
            allow_live_external_calls=allow_live_external_calls,
        )


class AIBudgetLimits(BaseModel):
    """Enforceable request, token, call, cost, and concurrency budget boundaries."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    monthly_budget_usd: Decimal = Field(default=Decimal("10.00"), ge=Decimal("0"))
    per_project_budget_usd: Decimal = Field(default=Decimal("0.25"), ge=Decimal("0"))
    max_calls_per_workflow: int = Field(default=30, ge=0)
    max_input_tokens_per_workflow: int = Field(default=150000, ge=0)
    max_output_tokens_per_workflow: int = Field(default=30000, ge=0)
    max_request_bytes: int = Field(default=65536, gt=0)
    max_output_bytes: int = Field(default=65536, gt=0)
    max_concurrent_calls: int = Field(default=1, ge=1)

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        max_request_bytes: int = 65536,
        max_output_bytes: int = 65536,
        max_concurrent_calls: int = 1,
    ) -> AIBudgetLimits:
        """Derive AI budget limits directly from centralized Settings defaults."""
        return cls(
            monthly_budget_usd=settings.ai_monthly_dev_budget_usd,
            per_project_budget_usd=settings.ai_per_project_budget_usd,
            max_calls_per_workflow=settings.ai_max_calls_per_workflow,
            max_input_tokens_per_workflow=settings.ai_max_input_tokens_per_workflow,
            max_output_tokens_per_workflow=settings.ai_max_output_tokens_per_workflow,
            max_request_bytes=max_request_bytes,
            max_output_bytes=max_output_bytes,
            max_concurrent_calls=max_concurrent_calls,
        )


class TokenUsage(BaseModel):
    """Measured or conservatively estimated token and USD cost accounting."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    estimated_cost_usd: Decimal = Field(ge=Decimal("0"))
    usage_estimated: bool = False


class AIGatewayRequest(BaseModel):
    """Typed request envelope accepted by `GovernedAIGateway`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=128)
    workspace_id: str = Field(min_length=1, max_length=128)
    project_id: str = Field(min_length=1, max_length=128)
    workflow_id: str = Field(min_length=1, max_length=128)
    purpose: AIPurpose
    prompt_version: str = Field(min_length=1, max_length=64)
    system_instruction: str = Field(min_length=1, max_length=16384)
    context_items: tuple[AIContextItem, ...] = ()
    requested_max_output_tokens: int = Field(default=1024, gt=0, le=30000)
    expected_input_tokens: int | None = Field(default=None, ge=0)
    owner_user_id: str = Field(min_length=1, max_length=128)
    required_permission: str = Field(default="project:write", min_length=1, max_length=64)

    @field_validator("prompt_version")
    @classmethod
    def _validate_prompt_version(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(ch.isspace() for ch in cleaned):
            raise ValueError("prompt_version must be a non-empty token without whitespace.")
        return cleaned


class FramedPromptEnvelope(BaseModel):
    """Instruction/data-separated prompt payload passed to an `AIProviderPort`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    envelope_version: str
    purpose: AIPurpose
    prompt_version: str
    system_instruction: str
    untrusted_data_blocks: tuple[dict[str, str], ...]
    serialized_bytes: int = Field(ge=0)


class ProviderInvocationResult(BaseModel):
    """Raw untrusted provider response prior to strict JSON and schema validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    raw_text: str
    provider: str
    model: str
    provider_request_id: str | None = None
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    duration_ms: float = Field(ge=0.0)


class StructuredToolProposal(BaseModel):
    """Typed proposed analytical tool step — strictly validated against registered catalog."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_id: str = Field(min_length=1, max_length=64)
    tool_id: str = Field(min_length=1, max_length=128)
    tool_version: str = Field(min_length=1, max_length=32)
    parameters: dict[str, Any] = Field(default_factory=dict)
    depends_on: tuple[str, ...] = ()
    rationale: str = Field(min_length=1, max_length=2000)


class StructuredPlanDraft(BaseModel):
    """Strict non-executable analytical plan draft output schema (`FR-PLN-005`, `AI-005`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary: str = Field(min_length=1, max_length=4000)
    assumptions: tuple[str, ...] = ()
    missing_information: tuple[str, ...] = ()
    steps: tuple[StructuredToolProposal, ...] = ()
    expected_outputs: tuple[str, ...] = ()


class AIAuditRecord(BaseModel):
    """Metadata-only audit record — NEVER contains raw prompts, outputs, rows, or secrets."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    audit_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    request_id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    actor_user_id: str | None
    purpose: AIPurpose
    prompt_version: str
    provider: str
    model: str
    policy_version: str
    highest_classification: DataClassification
    decision: Literal["allowed", "denied"]
    denial_reason: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    duration_ms: float = Field(default=0.0, ge=0.0)
    outcome: Literal[
        "succeeded",
        "denied",
        "budget_exceeded",
        "timeout",
        "provider_error",
        "invalid_output",
    ]
    error_code: str | None = None
    redacted_fields: tuple[str, ...] = ("system_instruction", "context_items", "raw_response")


class AIGatewayResponse[OutputT: BaseModel](BaseModel):
    """Validated, non-authoritative response emitted by `GovernedAIGateway`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str
    purpose: AIPurpose
    provider: str
    model: str
    prompt_version: str
    policy_version: str
    output: OutputT
    usage: TokenUsage
    duration_ms: float = Field(ge=0.0)
    audit_id: str
    is_mock: bool
    governance_notice: str = (
        "AI output is advisory only and cannot execute tools, modify datasets, "
        "or bypass Gates G1-G4."
    )
