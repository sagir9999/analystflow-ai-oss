"""Typed Pydantic contracts for Phase 4.11 analytical plans, G1 reviews, executions, results."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AnalyticalPlanStatus(StrEnum):
    """Analytical plan header lifecycle status."""

    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISION_REQUIRED = "revision_required"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PlanVersionStatus(StrEnum):
    """Immutable analytical plan revision lifecycle status."""

    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISION_REQUIRED = "revision_required"
    SUPERSEDED = "superseded"
    INVALIDATED = "invalidated"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"


class ToolExecutionStatus(StrEnum):
    """Durable per-step analytical tool execution lifecycle status."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


# Phase 4.11 boundary: results are NEVER marked approved (Gate G3 deferred to insights/reports).
ResultGovernanceStatus = Literal["pending_gate", "blocked"]


class PlanStepInput(BaseModel):
    """Validated manual analytical plan step referencing a registered Core MVP tool."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_key: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    tool_id: str = Field(min_length=3, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)
    depends_on_step_keys: tuple[str, ...] = Field(default=(), max_length=25)
    rationale: str | None = Field(default=None, max_length=1000)


class AnalyticalPlanCreateRequest(BaseModel):
    """Create a manual governed analytical plan bound to workflow and immutable dataset version."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workflow_id: str = Field(min_length=1, max_length=36)
    dataset_version_id: str = Field(min_length=1, max_length=36)
    title: str = Field(min_length=1, max_length=200)
    objective: str | None = Field(default=None, max_length=2000)
    assumptions: tuple[str, ...] = Field(default=(), max_length=50)
    expected_outputs: tuple[str, ...] = Field(default=(), max_length=50)
    rationale: str | None = Field(default=None, max_length=2000)
    steps: tuple[PlanStepInput, ...] = Field(min_length=1, max_length=25)


class AnalyticalPlanRevisionRequest(BaseModel):
    """Create a new immutable numbered revision for an existing analytical plan (CAS-guarded)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    expected_row_version: int = Field(ge=1)
    dataset_version_id: str = Field(min_length=1, max_length=36)
    assumptions: tuple[str, ...] = Field(default=(), max_length=50)
    expected_outputs: tuple[str, ...] = Field(default=(), max_length=50)
    rationale: str | None = Field(default=None, max_length=2000)
    steps: tuple[PlanStepInput, ...] = Field(min_length=1, max_length=25)


class PlanStepRead(BaseModel):
    """Serialized immutable plan step record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    plan_version_id: str
    step_key: str
    step_order: int
    tool_id: str
    tool_version: str
    parameters: dict[str, Any]
    depends_on_step_keys: tuple[str, ...]
    rationale: str | None
    created_at: datetime


class PlanVersionRead(BaseModel):
    """Serialized immutable analytical plan revision bound to canonical hash and dataset."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    analytical_plan_id: str
    dataset_version_id: str
    dataset_sha256: str
    policy_version_id: str
    created_by_user_id: str
    version_number: int
    supersedes_plan_version_id: str | None
    assumptions: tuple[str, ...]
    expected_outputs: tuple[str, ...]
    rationale: str | None
    canonical_schema_version: str
    canonical_hash: str
    status: PlanVersionStatus
    row_version: int
    created_at: datetime
    updated_at: datetime


class AnalyticalPlanRead(BaseModel):
    """Serialized analytical plan header."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    created_by_user_id: str
    title: str
    objective: str | None
    active_plan_version_id: str | None
    status: AnalyticalPlanStatus
    row_version: int
    created_at: datetime
    updated_at: datetime


class AnalyticalPlanDetailRead(BaseModel):
    """Plan header plus active revision and steps."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    plan: AnalyticalPlanRead
    active_version: PlanVersionRead | None
    steps: tuple[PlanStepRead, ...]


class AnalyticalPlanListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[AnalyticalPlanRead, ...]
    cursor: str | None = None
    limit: int
    has_more: bool


class PlanVersionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[PlanVersionRead, ...]


class PlanStepListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[PlanStepRead, ...]


class AnalyticalToolRead(BaseModel):
    """Tool metadata exposed for manual governed plans (AI registry stays frozen at 0)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: str
    namespace: str
    version: str
    release_scope: str
    materiality_tier: str
    available_for_manual_plans: bool
    enabled_for_ai_agents: bool = False
    description: str


class AnalyticalToolSchemaRead(BaseModel):
    """JSON Schema for typed manual plan tool parameters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: str
    version: str
    available_for_manual_plans: bool
    enabled_for_ai_agents: bool = False
    parameters_schema: dict[str, Any] | None


class AnalyticalToolListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[AnalyticalToolRead, ...]
    core_mvp_manual_count: int
    conditional_v1_disabled_count: int
    ai_enabled_count: int = 0


class ToolExecutionRead(BaseModel):
    """Serialized per-step durable analytical execution record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str | None
    job_id: str
    plan_version_id: str
    plan_step_id: str
    dataset_version_id: str
    approval_request_id: str
    created_by_user_id: str
    tool_id: str
    tool_version: str
    parameters: dict[str, Any]
    status: ToolExecutionStatus
    fencing_token: int
    error_code: str | None
    error_detail: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class ToolExecutionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ToolExecutionRead, ...]


class AnalyticalResultRead(BaseModel):
    """Immutable analytical result record strictly bounded to `pending_gate` or `blocked`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str | None
    tool_execution_id: str
    plan_version_id: str
    dataset_version_id: str
    dataset_sha256: str
    tool_id: str
    tool_version: str
    method_name: str
    valid_sample_count: int
    values: dict[str, Any]
    units: dict[str, str]
    undefined_explanations: tuple[dict[str, Any], ...]
    warnings: tuple[dict[str, Any], ...]
    reproducibility: dict[str, Any]
    governance_status: ResultGovernanceStatus
    result_sha256: str
    interpretation_disclaimer: str
    created_at: datetime


class AnalyticalResultMethodologyRead(BaseModel):
    """Methodology, provenance, assumptions, warnings, and limitations for a result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    result_id: str
    tool_id: str
    tool_version: str
    method_name: str
    governance_status: ResultGovernanceStatus
    dataset_version_id: str
    dataset_sha256: str
    plan_version_id: str
    assumptions: tuple[str, ...]
    warnings: tuple[dict[str, Any], ...]
    undefined_explanations: tuple[dict[str, Any], ...]
    reproducibility: dict[str, Any]
    interpretation_disclaimer: str
    limitations: tuple[str, ...]


class AnalyticalResultListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[AnalyticalResultRead, ...]


class ValidationCheckRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    validation_report_id: str
    check_code: str
    level: str
    severity: str
    passed: bool
    message: str
    created_at: datetime


class ValidationReportRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str | None
    tool_execution_id: str
    analytical_result_id: str
    has_critical_failure: bool
    summary: dict[str, Any]
    created_at: datetime


class ValidationReportListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ValidationReportRead, ...]


class ValidationCheckListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ValidationCheckRead, ...]
