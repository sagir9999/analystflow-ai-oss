"""SQLAlchemy ORM models for Phase 5.2 durable AI budgets, usage records, and conversations.

Strictly scoped to the four authorized tables:
- `budgets`
- `ai_usage_records`
- `conversations`
- `messages`

All monetary values use `BigInteger` integer micro-USD (`1 USD = 1_000_000 micro-USD`) for
exact cross-database integer arithmetic without SQLite floating-point drift.
No prompt, response, dataset row, or secret columns exist on `budgets` or `ai_usage_records`.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from analystflow.infrastructure.database.base import Base, UTCDateTime
from analystflow.repositories import identity_models as _identity_models  # noqa: F401
from analystflow.repositories import preprocessing_models as _preprocessing_models  # noqa: F401
from analystflow.repositories import (  # noqa: F401
    workspace_project_models as _workspace_project_models,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class BudgetModel(Base):
    """Durable workspace-monthly or project-lifetime AI expenditure budget (`budgets`).

    Intentionally omits `CHECK (spent_usd_micro + reserved_usd_micro <= limit_usd_micro)` so
    truthful provider overruns are always recorded and never rolled back; enforcement happens
    pre-call inside `BEGIN IMMEDIATE` transactions and flips status to `exhausted`/`suspended`.
    """

    __tablename__ = "budgets"
    __table_args__ = (
        CheckConstraint(
            "scope_type IN ('workspace_monthly', 'project')",
            name="valid_scope_type",
        ),
        CheckConstraint(
            "status IN ('active', 'exhausted', 'suspended')",
            name="valid_status",
        ),
        CheckConstraint("limit_usd_micro >= 0", name="non_negative_limit"),
        CheckConstraint("spent_usd_micro >= 0", name="non_negative_spent"),
        CheckConstraint("reserved_usd_micro >= 0", name="non_negative_reserved"),
        CheckConstraint("max_calls_per_workflow >= 0", name="non_negative_max_calls"),
        CheckConstraint("max_input_tokens_per_workflow >= 0", name="non_negative_max_in_tokens"),
        CheckConstraint("max_output_tokens_per_workflow >= 0", name="non_negative_max_out_tokens"),
        CheckConstraint("max_concurrent_calls >= 1", name="positive_max_concurrent"),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        CheckConstraint(
            "(scope_type = 'project' AND project_id IS NOT NULL AND period_key = 'lifetime') "
            "OR (scope_type = 'workspace_monthly' AND project_id IS NULL)",
            name="coherent_scope_period",
        ),
        Index(
            "uq_budgets_ws_monthly_period",
            "workspace_id",
            "period_key",
            unique=True,
            sqlite_where=text("project_id IS NULL"),
            postgresql_where=text("project_id IS NULL"),
        ),
        Index(
            "uq_budgets_project_lifetime",
            "workspace_id",
            "project_id",
            unique=True,
            sqlite_where=text("project_id IS NOT NULL"),
            postgresql_where=text("project_id IS NOT NULL"),
        ),
        Index("ix_budgets_ws_proj", "workspace_id", "project_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    scope_type: Mapped[str] = mapped_column(String(24), nullable=False)
    period_key: Mapped[str] = mapped_column(String(16), nullable=False)
    limit_usd_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    spent_usd_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reserved_usd_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    max_calls_per_workflow: Mapped[int] = mapped_column(Integer, nullable=False)
    max_input_tokens_per_workflow: Mapped[int] = mapped_column(Integer, nullable=False)
    max_output_tokens_per_workflow: Mapped[int] = mapped_column(Integer, nullable=False)
    max_concurrent_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class AIUsageRecordModel(Base):
    """Durable metadata-only AI reservation, reconciliation, and slot-tracking record."""

    __tablename__ = "ai_usage_records"
    __table_args__ = (
        CheckConstraint(
            "classification IN ('public', 'internal', 'confidential', 'highly_sensitive')",
            name="valid_classification",
        ),
        CheckConstraint(
            "policy_decision IN ('allowed', 'denied')",
            name="valid_policy_decision",
        ),
        CheckConstraint(
            "outcome IN ('reserved', 'succeeded', 'denied', 'budget_exceeded', "
            "'timeout', 'provider_error', 'invalid_output', "
            "'stale_reconciled_unknown', 'released')",
            name="valid_outcome",
        ),
        CheckConstraint("reserved_input_tokens >= 0", name="non_negative_res_in_tokens"),
        CheckConstraint("reserved_output_tokens >= 0", name="non_negative_res_out_tokens"),
        CheckConstraint("reserved_cost_usd_micro >= 0", name="non_negative_res_cost"),
        CheckConstraint(
            "actual_input_tokens IS NULL OR actual_input_tokens >= 0",
            name="non_negative_act_in_tokens",
        ),
        CheckConstraint(
            "actual_output_tokens IS NULL OR actual_output_tokens >= 0",
            name="non_negative_act_out_tokens",
        ),
        CheckConstraint(
            "actual_cost_usd_micro IS NULL OR actual_cost_usd_micro >= 0",
            name="non_negative_act_cost",
        ),
        CheckConstraint("overrun_usd_micro >= 0", name="non_negative_overrun"),
        CheckConstraint("duration_ms >= 0", name="non_negative_duration"),
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_ai_usage_records_ws_idem"),
        UniqueConstraint("workspace_id", "request_id", name="uq_ai_usage_records_ws_req"),
        Index("ix_ai_usage_records_ws_period", "workspace_id", "period_key", "created_at"),
        Index("ix_ai_usage_records_ws_proj", "workspace_id", "project_id", "created_at"),
        Index("ix_ai_usage_records_ws_wf", "workspace_id", "workflow_id", "created_at"),
        Index(
            "ix_ai_usage_records_unreleased_slots",
            "workspace_id",
            "slot_released",
            "lease_expires_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    workflow_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    actor_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    budget_workspace_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("budgets.id", ondelete="RESTRICT"),
        nullable=True,
    )
    budget_project_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("budgets.id", ondelete="RESTRICT"),
        nullable=True,
    )
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    period_key: Mapped[str] = mapped_column(String(16), nullable=False)
    purpose: Mapped[str] = mapped_column(String(48), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_decision: Mapped[str] = mapped_column(String(16), nullable=False)
    denial_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reserved_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved_cost_usd_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    actual_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual_cost_usd_micro: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    overrun_usd_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    usage_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    owner_instance_id: Mapped[str] = mapped_column(String(64), nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    slot_released: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    reconciled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class ConversationModel(Base):
    """Project-scoped conversation container (`conversations`, metadata only)."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'closed')", name="valid_status"),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        Index(
            "ix_conversations_ws_proj_created",
            "workspace_id",
            "project_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    workflow_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class MessageModel(Base):
    """Project-scoped untrusted communication history separated from usage/audit tables."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant', 'system')", name="valid_role"),
        CheckConstraint("sequence_number >= 1", name="positive_sequence_number"),
        CheckConstraint(
            "classification IN ('public', 'internal', 'confidential', 'highly_sensitive')",
            name="valid_classification",
        ),
        CheckConstraint(
            "trust_level IN ('untrusted', 'system_notice')",
            name="valid_trust_level",
        ),
        UniqueConstraint("conversation_id", "sequence_number", name="uq_messages_conv_seq"),
        Index(
            "ix_messages_ws_proj_conv",
            "workspace_id",
            "project_id",
            "conversation_id",
            "sequence_number",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("conversations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    actor_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    ai_usage_record_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("ai_usage_records.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    contains_pii_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    trust_level: Mapped[str] = mapped_column(String(16), nullable=False, default="untrusted")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
