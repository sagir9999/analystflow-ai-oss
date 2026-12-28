"""Strict Pydantic contracts for the 10 approved Phase 5.3 workflow & job control APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

WorkflowStatus = Literal[
    "draft",
    "queued",
    "running",
    "awaiting_approval",
    "awaiting_clarification",
    "revision_required",
    "rejected",
    "validation_failed",
    "paused",
    "failed",
    "cancelling",
    "cancelled",
    "completed",
    "published",
]
WorkflowStage = Literal[
    "ingestion_profiling",
    "planning_g1",
    "preparation_g2",
    "execution_g3",
    "reporting_g4",
    "publication_passport",
]
WorkflowStepStatus = Literal[
    "pending",
    "queued",
    "running",
    "interrupted",
    "succeeded",
    "failed",
    "skipped",
    "cancelled",
]


class WorkflowStartRequest(BaseModel):
    """Start a draft workflow (server derives thread_id, lineage_id, and graph_schema_version)."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    dataset_version_id: str | None = Field(default=None, min_length=1, max_length=36)
    plan_version_id: str | None = Field(default=None, min_length=1, max_length=36)
    transformation_proposal_id: str | None = Field(default=None, min_length=1, max_length=36)


class WorkflowPauseRequest(BaseModel):
    """Safely pause a queued or running workflow preserving checkpoint state."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str = Field(default="owner_requested", min_length=1, max_length=64)


class WorkflowResumeRequest(BaseModel):
    """Resume a paused or interrupted workflow using authoritative DB references."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    approval_decision_id: str | None = Field(default=None, min_length=1, max_length=36)
    expected_canonical_hash: str | None = Field(default=None, min_length=64, max_length=64)


class WorkflowCancelRequest(BaseModel):
    """Cancel a non-terminal workflow without fabricating termination of running workers."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str = Field(default="owner_cancelled", min_length=1, max_length=64)


class WorkflowRetryRequest(BaseModel):
    """Retry a failed workflow strictly within configured recoverable retry bounds."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class JobCancelRequest(BaseModel):
    """Cancel a queued job or fence/mark cancel-requested on a running job."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str = Field(default="owner_cancelled", min_length=1, max_length=64)


class WorkflowControlResponse(BaseModel):
    """Authoritative persisted workflow control snapshot returned by mutations."""

    model_config = ConfigDict(extra="forbid")

    id: str
    workspace_id: str
    project_id: str
    created_by_user_id: str
    status: WorkflowStatus
    stage: WorkflowStage
    thread_id: str | None
    lineage_id: str | None
    graph_schema_version: str | None
    retry_count: int
    max_retries: int
    pause_reason: str | None
    last_error_code: str | None
    cancel_requested_at: datetime | None
    row_version: int
    active_job_id: str | None = None
    running_jobs_remaining: int = 0
    note: str | None = None
    created_at: datetime
    updated_at: datetime


class WorkflowStepResponse(BaseModel):
    """Read-only persisted workflow step record."""

    model_config = ConfigDict(extra="forbid")

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    step_key: str
    node_name: str
    sequence_number: int
    status: WorkflowStepStatus
    job_id: str | None
    approval_request_id: str | None
    attempt_count: int
    error_code: str | None
    error_detail: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowStepListResponse(BaseModel):
    """Bounded ordered list of workflow steps."""

    model_config = ConfigDict(extra="forbid")

    items: list[WorkflowStepResponse]
    cursor: str | None
    limit: int
    has_more: bool


class WorkflowEventResponse(BaseModel):
    """Read-only chronological audit event filtered by workflow_id."""

    model_config = ConfigDict(extra="forbid")

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str | None
    actor_user_id: str
    event_type: str
    entity_type: str
    entity_id: str
    summary: str
    details: dict[str, Any]
    created_at: datetime


class WorkflowEventListResponse(BaseModel):
    """Bounded chronological list of workflow audit events."""

    model_config = ConfigDict(extra="forbid")

    items: list[WorkflowEventResponse]
    cursor: str | None
    limit: int
    has_more: bool


class WorkflowProgressResponse(BaseModel):
    """Factual workflow progress counts — never fabricates completion percentages."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str
    status: WorkflowStatus
    stage: WorkflowStage
    graph_schema_version: str | None
    total_steps: int
    pending_steps: int
    interrupted_steps: int
    running_steps: int
    succeeded_steps: int
    failed_steps: int
    cancelled_steps: int
    queued_jobs: int
    running_jobs: int
    succeeded_jobs: int
    failed_jobs: int
    cancelled_jobs: int
    retry_count: int
    max_retries: int
    updated_at: datetime


class WorkflowJobItemResponse(BaseModel):
    """Read-only workflow-scoped job summary."""

    model_config = ConfigDict(extra="forbid")

    id: str
    job_type: str
    status: str
    fencing_token: int
    attempt_count: int
    max_attempts: int
    dataset_version_id: str | None
    error_code: str | None
    error_detail: str | None
    row_version: int
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime


class WorkflowJobListResponse(BaseModel):
    """Bounded list of jobs associated with a workflow."""

    model_config = ConfigDict(extra="forbid")

    items: list[WorkflowJobItemResponse]
    cursor: str | None
    limit: int
    has_more: bool


class JobCancelResponse(BaseModel):
    """Result of canceling a queued job or fencing a running job."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    workflow_id: str | None
    status: str
    fencing_token: int
    row_version: int
    termination_confirmed: bool
    detail: str
