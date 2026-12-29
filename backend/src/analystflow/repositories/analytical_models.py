"""SQLAlchemy ORM models for Phase 4.11 analytical plans, executions, results, and validation."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from analystflow.infrastructure.database.base import Base, UTCDateTime
from analystflow.repositories import ai_models as _ai_models  # noqa: F401
from analystflow.repositories import identity_models as _identity_models  # noqa: F401
from analystflow.repositories import preprocessing_models as _preprocessing_models  # noqa: F401
from analystflow.repositories import profiling_models as _profiling_models  # noqa: F401
from analystflow.repositories import storage_models as _storage_models  # noqa: F401
from analystflow.repositories import (  # noqa: F401
    workspace_project_models as _workspace_project_models,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ObjectiveVersionModel(Base):
    """Immutable numbered revision of a project's business objective (`DATABASE_DESIGN.md`)."""

    __tablename__ = "objective_versions"
    __table_args__ = (
        CheckConstraint("version_number >= 1", name="positive_version_number"),
        CheckConstraint(
            "status IN ('confirmed', 'needs_clarification')",
            name="valid_status",
        ),
        CheckConstraint(
            "source_mode IN ('manual', 'ai_assisted')",
            name="valid_source_mode",
        ),
        UniqueConstraint(
            "project_id",
            "version_number",
            name="uq_objective_versions_proj_ver",
        ),
        Index(
            "ix_objective_versions_ws_proj_created",
            "workspace_id",
            "project_id",
            "created_at",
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
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    objective_text: Mapped[str] = mapped_column(String(2000), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="confirmed")
    missing_information_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    source_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    ai_usage_record_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("ai_usage_records.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    canonical_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class AnalyticalPlanModel(Base):
    """Project- and workflow-scoped analytical plan header with optimistic concurrency."""

    __tablename__ = "analytical_plans"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'rejected', "
            "'revision_required', 'executing', 'completed', 'failed', 'cancelled')",
            name="valid_status",
        ),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        Index(
            "ix_analytical_plans_ws_proj_created",
            "workspace_id",
            "project_id",
            "created_at",
        ),
        Index("ix_analytical_plans_wf_created", "workflow_id", "created_at"),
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
    workflow_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    objective: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    # Pointer validated strictly within the same plan (matches `datasets.active_version_id`).
    active_plan_version_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class PlanVersionModel(Base):
    """Immutable numbered revision of an analytical plan bound to exact dataset version & hash."""

    __tablename__ = "plan_versions"
    __table_args__ = (
        CheckConstraint("version_number >= 1", name="positive_version_number"),
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'rejected', "
            "'revision_required', 'superseded', 'invalidated', 'executing', 'completed', 'failed')",
            name="valid_status",
        ),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        CheckConstraint(
            "source_mode IN ('manual', 'ai_assisted')",
            name="valid_source_mode",
        ),
        UniqueConstraint(
            "analytical_plan_id",
            "version_number",
            name="uq_plan_versions_plan_version_number",
        ),
        Index("ix_plan_versions_ws_proj_created", "workspace_id", "project_id", "created_at"),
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
    workflow_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    analytical_plan_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("analytical_plans.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("approval_policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    supersedes_plan_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("plan_versions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    assumptions_json: Mapped[str] = mapped_column(Text, nullable=False)
    expected_outputs_json: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    canonical_schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    canonical_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_mode: Mapped[str] = mapped_column(
        String(24), nullable=False, default="manual", server_default="manual"
    )
    objective_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("objective_versions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    ai_usage_record_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("ai_usage_records.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class PlanStepModel(Base):
    """Immutable ordered step within a plan version with validated tool & DAG dependencies."""

    __tablename__ = "plan_steps"
    __table_args__ = (
        CheckConstraint("step_order >= 1", name="positive_step_order"),
        UniqueConstraint("plan_version_id", "step_key", name="uq_plan_steps_version_key"),
        UniqueConstraint("plan_version_id", "step_order", name="uq_plan_steps_version_order"),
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
    plan_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plan_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    step_key: Mapped[str] = mapped_column(String(64), nullable=False)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_version: Mapped[str] = mapped_column(String(32), nullable=False)
    parameters_json: Mapped[str] = mapped_column(Text, nullable=False)
    depends_on_step_keys_json: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class ToolExecutionModel(Base):
    """Durable per-step analytical tool execution record fenced by job token."""

    __tablename__ = "tool_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="valid_status",
        ),
        CheckConstraint("fencing_token >= 1", name="positive_fencing_token"),
        UniqueConstraint("plan_version_id", "plan_step_id", name="uq_tool_exec_plan_step"),
        Index("ix_tool_executions_wf_created", "workflow_id", "created_at"),
        Index("ix_tool_executions_ws_proj_status", "workspace_id", "project_id", "status"),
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
    # Nullable per DATABASE_DESIGN.md pre-workflow ownership rule.
    workflow_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("jobs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    plan_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plan_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    plan_step_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plan_steps.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    approval_request_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("approval_requests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    tool_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_version: Mapped[str] = mapped_column(String(32), nullable=False)
    parameters_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class AnalyticalResultModel(Base):
    """Immutable persisted numerical result record (`pending_gate` or `blocked` only)."""

    __tablename__ = "analytical_results"
    __table_args__ = (
        CheckConstraint(
            "governance_status IN ('pending_gate', 'blocked')",
            name="valid_governance_status",
        ),
        CheckConstraint("valid_sample_count >= 0", name="non_negative_sample_count"),
        UniqueConstraint("tool_execution_id", name="uq_analytical_results_tool_execution_id"),
        Index("ix_analytical_results_wf_created", "workflow_id", "created_at"),
        Index("ix_analytical_results_ws_proj", "workspace_id", "project_id"),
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
    tool_execution_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tool_executions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    plan_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plan_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_version: Mapped[str] = mapped_column(String(32), nullable=False)
    method_name: Mapped[str] = mapped_column(String(200), nullable=False)
    valid_sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    values_json: Mapped[str] = mapped_column(Text, nullable=False)
    units_json: Mapped[str] = mapped_column(Text, nullable=False)
    undefined_explanations_json: Mapped[str] = mapped_column(Text, nullable=False)
    warnings_json: Mapped[str] = mapped_column(Text, nullable=False)
    reproducibility_json: Mapped[str] = mapped_column(Text, nullable=False)
    governance_status: Mapped[str] = mapped_column(String(32), nullable=False)
    result_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class ValidationReportModel(Base):
    """Structured per-execution validation report linked to tool execution and result."""

    __tablename__ = "validation_reports"
    __table_args__ = (
        UniqueConstraint("tool_execution_id", name="uq_validation_reports_tool_execution_id"),
        Index("ix_validation_reports_wf_created", "workflow_id", "created_at"),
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
    tool_execution_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tool_executions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    analytical_result_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("analytical_results.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    has_critical_failure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class ValidationCheckModel(Base):
    """Individual structured validation check row belonging to a validation report."""

    __tablename__ = "validation_checks"
    __table_args__ = (
        CheckConstraint(
            "level IN ('input', 'methodology', 'numerical', 'cross_result', "
            "'interpretation', 'governance')",
            name="valid_level",
        ),
        CheckConstraint(
            "severity IN ('info', 'warning', 'critical')",
            name="valid_severity",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    validation_report_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("validation_reports.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    check_code: Mapped[str] = mapped_column(String(64), nullable=False)
    level: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
