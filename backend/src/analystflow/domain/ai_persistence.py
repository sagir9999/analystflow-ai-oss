"""Strict Pydantic request/response contracts for Phase 5.2 AI persistence APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from analystflow.ai.schemas.contracts import DataClassification

ConversationStatus = Literal["active", "closed"]
MessageRole = Literal["user", "assistant", "system"]
TrustLevel = Literal["untrusted", "system_notice"]
BudgetScopeType = Literal["workspace_monthly", "project"]
BudgetStatus = Literal["active", "exhausted", "suspended"]


class ConversationCreateRequest(BaseModel):
    """Create a project-scoped conversation (client cannot supply ownership or status)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    workflow_id: str | None = Field(default=None, min_length=1, max_length=36)


class ConversationResponse(BaseModel):
    """Authoritative persisted conversation metadata."""

    model_config = ConfigDict(extra="forbid")

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str | None
    created_by_user_id: str
    title: str
    status: ConversationStatus
    row_version: int
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """Bounded keyset-paginated list of conversations."""

    model_config = ConfigDict(extra="forbid")

    items: list[ConversationResponse]
    cursor: str | None
    limit: int
    has_more: bool


class MessageCreateRequest(BaseModel):
    """Submit a user message — role, trust_level, provider, and pricing are server-derived."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=16384)
    expected_row_version: int = Field(ge=1)
    classification: DataClassification = DataClassification.INTERNAL
    contains_pii_flag: bool = False


class MessageResponse(BaseModel):
    """Persisted message metadata & content with explicit mock/trust provenance."""

    model_config = ConfigDict(extra="forbid")

    id: str
    conversation_id: str
    workspace_id: str
    project_id: str
    actor_user_id: str | None
    ai_usage_record_id: str | None
    role: MessageRole
    sequence_number: int
    content: str
    classification: DataClassification
    contains_pii_flag: bool
    trust_level: TrustLevel
    is_mock: bool = False
    provider: str | None = None
    model: str | None = None
    governance_notice: str | None = None
    created_at: datetime


class MessageListResponse(BaseModel):
    """Bounded sequence-ordered message page."""

    model_config = ConfigDict(extra="forbid")

    items: list[MessageResponse]
    cursor: str | None
    limit: int
    has_more: bool


class MessageUsageRead(BaseModel):
    """Exact usage metadata returned for a message submission (zero prompt/content leakage)."""

    model_config = ConfigDict(extra="forbid")

    usage_record_id: str
    outcome: str
    provider: str
    model: str
    is_mock: bool
    input_tokens: int
    output_tokens: int
    reserved_usd: str
    actual_usd: str
    overrun_usd: str
    usage_estimated: bool
    slot_released: bool
    workspace_budget_status: str
    project_budget_status: str


class MessageSubmissionResponse(BaseModel):
    """Result of submitting a user message with governed mock-mode draft reply."""

    model_config = ConfigDict(extra="forbid")

    conversation: ConversationResponse
    user_message: MessageResponse
    assistant_message: MessageResponse | None
    usage: MessageUsageRead
    reply_persistence_error: str | None = None


class BudgetResponse(BaseModel):
    """Read-only durable budget status with exact 6-decimal USD strings."""

    model_config = ConfigDict(extra="forbid")

    id: str
    workspace_id: str
    project_id: str | None
    scope_type: BudgetScopeType
    period_key: str
    limit_usd: str
    spent_usd: str
    reserved_usd: str
    remaining_usd: str
    max_calls_per_workflow: int
    max_input_tokens_per_workflow: int
    max_output_tokens_per_workflow: int
    max_concurrent_calls: int
    status: BudgetStatus
    row_version: int
    created_at: datetime
    updated_at: datetime


class BudgetListResponse(BaseModel):
    """Read-only bounded list of persisted workspace/project budgets."""

    model_config = ConfigDict(extra="forbid")

    items: list[BudgetResponse]
    cursor: str | None
    limit: int
    has_more: bool


class UsageBreakdownItem(BaseModel):
    """Aggregated usage slice grouped by outcome, purpose, or model."""

    model_config = ConfigDict(extra="forbid")

    key: str
    calls: int
    input_tokens: int
    output_tokens: int
    actual_usd: str
    overrun_usd: str


class UsageSummaryResponse(BaseModel):
    """Read-only aggregated AI usage summary (metadata only, exact 6-decimal USD)."""

    model_config = ConfigDict(extra="forbid")

    scope_type: Literal["workspace", "project", "workflow"]
    scope_id: str
    period_key: str | None
    total_calls: int
    allowed_calls: int
    denied_calls: int
    unreleased_slots: int
    reserved_usd: str
    spent_usd: str
    overrun_usd: str
    total_input_tokens: int
    total_output_tokens: int
    by_outcome: list[UsageBreakdownItem]
    by_purpose: list[UsageBreakdownItem]
    by_model: list[UsageBreakdownItem]
