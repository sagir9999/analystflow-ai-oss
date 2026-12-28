"""SQLAlchemy ORM models for Phase 4.8 workflows, preprocessing, G2 approvals, and audit."""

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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from analystflow.infrastructure.database.base import Base, UTCDateTime
from analystflow.repositories import identity_models as _identity_models  # noqa: F401
from analystflow.repositories import profiling_models as _profiling_models  # noqa: F401
from analystflow.repositories import storage_models as _storage_models  # noqa: F401
from analystflow.repositories import (  # noqa: F401
    workspace_project_models as _workspace_project_models,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class WorkflowModel(Base):
    """Minimal Phase 5-compatible workflow persistence record (draft lifecycle in Phase 4.8)."""

    __tablename__ = "workflows"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'queued', 'running', 'awaiting_approval', "
            "'awaiting_clarification', 'revision_required', 'rejected', "
            "'validation_failed', 'paused', 'failed', 'cancelling', 'cancelled', "
            "'completed', 'published')",
            name="valid_status",
        ),
        CheckConstraint(
            "stage IN ('ingestion_profiling', 'planning_g1', 'preparation_g2', "
            "'execution_g3', 'reporting_g4', 'publication_passport')",
            name="valid_stage",
        ),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        CheckConstraint("retry_count >= 0", name="non_negative_retry_count"),
        CheckConstraint("max_retries >= 0", name="non_negative_max_retries"),
        Index(
            "uq_workflows_thread_id",
            "thread_id",
            unique=True,
            sqlite_where=text("thread_id IS NOT NULL"),
            postgresql_where=text("thread_id IS NOT NULL"),
        ),
        Index("ix_workflows_ws_proj_created", "workspace_id", "project_id", "created_at"),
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
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="preparation_g2")
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lineage_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    graph_schema_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=2, server_default="2")
    pause_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class WorkflowStepModel(Base):
    """Durable workflow step record aligned with LangGraph node execution (`workflow_steps`)."""

    __tablename__ = "workflow_steps"
    __table_args__ = (
        CheckConstraint("sequence_number >= 1", name="positive_sequence_number"),
        CheckConstraint("attempt_count >= 0", name="non_negative_attempt_count"),
        CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'interrupted', "
            "'succeeded', 'failed', 'skipped', 'cancelled')",
            name="valid_status",
        ),
        UniqueConstraint("workflow_id", "step_key", name="uq_workflow_steps_wf_key"),
        UniqueConstraint("workflow_id", "sequence_number", name="uq_workflow_steps_wf_seq"),
        Index(
            "ix_workflow_steps_ws_proj_wf",
            "workspace_id",
            "project_id",
            "workflow_id",
            "sequence_number",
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
    workflow_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    step_key: Mapped[str] = mapped_column(String(64), nullable=False)
    node_name: Mapped[str] = mapped_column(String(64), nullable=False)
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    job_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("jobs.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    approval_request_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("approval_requests.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class ApprovalPolicyVersionModel(Base):
    """Versioned conservative materiality and risk rules referenced by governance records."""

    __tablename__ = "approval_policy_versions"
    __table_args__ = (
        CheckConstraint("version_number >= 1", name="positive_version_number"),
        UniqueConstraint(
            "policy_key", "version_number", name="uq_approval_policy_versions_key_version"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    policy_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    rules_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class TransformationProposalModel(Base):
    """Ordered, canonical-hashed preprocessing recipe bound to an exact source dataset version."""

    __tablename__ = "transformation_proposals"
    __table_args__ = (
        CheckConstraint("proposal_version >= 1", name="positive_proposal_version"),
        CheckConstraint("materiality_tier IN ('R0', 'R1', 'R2', 'R3', 'R4')", name="valid_tier"),
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'rejected', "
            "'revision_required', 'superseded', 'executed', 'failed')",
            name="valid_status",
        ),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        Index(
            "ix_transformation_proposals_wf_created",
            "workflow_id",
            "created_at",
        ),
        Index(
            "ix_transformation_proposals_ws_proj",
            "workspace_id",
            "project_id",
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
    workflow_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("datasets.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    parent_dataset_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    proposal_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    supersedes_proposal_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("transformation_proposals.id", ondelete="RESTRICT"),
        nullable=True,
    )
    recipe_json: Mapped[str] = mapped_column(Text, nullable=False)
    preview_json: Mapped[str] = mapped_column(Text, nullable=False)
    materiality_tier: Mapped[str] = mapped_column(String(8), nullable=False)
    requires_g2: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    g2_skip_justification: Mapped[str | None] = mapped_column(String(500), nullable=True)
    canonical_schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    canonical_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("approval_policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class ApprovalRequestModel(Base):
    """Durable Gate G1-G4 approval request bound to exact proposal version and canonical hash."""

    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint("gate IN ('G1', 'G2', 'G3', 'G4')", name="valid_gate"),
        CheckConstraint("proposal_version >= 1", name="positive_proposal_version"),
        CheckConstraint(
            "status IN ('created', 'pending', 'approved', 'rejected', "
            "'revision_required', 'cancelled', 'superseded', 'invalidated')",
            name="valid_status",
        ),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        Index(
            "ix_approval_requests_ws_proj_status",
            "workspace_id",
            "project_id",
            "status",
        ),
        Index(
            "ix_approval_requests_target",
            "target_type",
            "target_id",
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
    gate: Mapped[str] = mapped_column(String(8), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False)
    proposal_version: Mapped[int] = mapped_column(Integer, nullable=False)
    canonical_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    dependency_refs_json: Mapped[str] = mapped_column(Text, nullable=False)
    policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("approval_policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    requested_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    rationale: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class ApprovalDecisionModel(Base):
    """Immutable human reviewer decision bound to exact canonical hash and policy version."""

    __tablename__ = "approval_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('approve', 'reject', 'revision_required', "
            "'modify_proposal', 'request_explanation', 'defer', 'cancel')",
            name="valid_decision",
        ),
        Index(
            "ix_approval_decisions_request_created",
            "approval_request_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    approval_request_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("approval_requests.id", ondelete="RESTRICT"),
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
    actor_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    comments: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    canonical_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("approval_policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class ApprovalInvalidationModel(Base):
    """Append-only invalidation marker preserving immutable approval_decisions rows."""

    __tablename__ = "approval_invalidations"
    __table_args__ = (
        Index(
            "ix_approval_invalidations_request_created",
            "approval_request_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    approval_request_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("approval_requests.id", ondelete="RESTRICT"),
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
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    reason_detail: Mapped[str] = mapped_column(String(500), nullable=False)
    triggered_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class TransformationExecutionModel(Base):
    """Durable execution provenance linking parent dataset version to materialized output."""

    __tablename__ = "transformation_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="valid_status",
        ),
        CheckConstraint("materiality_tier IN ('R0', 'R1', 'R2', 'R3', 'R4')", name="valid_tier"),
        UniqueConstraint("proposal_id", name="uq_transformation_executions_proposal_id"),
        UniqueConstraint("job_id", name="uq_transformation_executions_job_id"),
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
    proposal_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("transformation_proposals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    approval_request_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("approval_requests.id", ondelete="RESTRICT"),
        nullable=True,
    )
    approval_decision_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("approval_decisions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("jobs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    parent_dataset_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    output_dataset_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    output_artifact_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("artifacts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    output_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recipe_json: Mapped[str] = mapped_column(Text, nullable=False)
    parameters_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    materiality_tier: Mapped[str] = mapped_column(String(8), nullable=False)
    g2_skipped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    g2_skip_justification: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class IdempotencyRecordModel(Base):
    """Persistent idempotency ledger preventing duplicate consequential mutations."""

    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint(
            "actor_user_id",
            "operation",
            "target_id",
            "idempotency_key",
            name="uq_idempotency_records_scope_key",
        ),
        Index("ix_idempotency_records_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    actor_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class AuditEventModel(Base):
    """Append-only structured audit ledger for governance, lineage, and G2 skip justifications."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_ws_proj_created", "workspace_id", "project_id", "created_at"),
        Index("ix_audit_events_entity", "entity_type", "entity_id"),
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
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
