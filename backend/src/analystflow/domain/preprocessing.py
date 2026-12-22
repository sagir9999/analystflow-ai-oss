"""Typed Pydantic contracts for Phase 4.8 workflows, preprocessing, G2 approvals, and audit."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from analystflow.domain.dataset_ingestion import ColumnSchemaRead
from analystflow.domain.profiling import JobRead, PreviewCellValue


class WorkflowStatus(StrEnum):
    DRAFT = "draft"
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    REVISION_REQUIRED = "revision_required"
    REJECTED = "rejected"
    VALIDATION_FAILED = "validation_failed"
    PAUSED = "paused"
    FAILED = "failed"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    PUBLISHED = "published"


class WorkflowStage(StrEnum):
    INGESTION_PROFILING = "ingestion_profiling"
    PLANNING_G1 = "planning_g1"
    PREPARATION_G2 = "preparation_g2"
    EXECUTION_G3 = "execution_g3"
    REPORTING_G4 = "reporting_g4"
    PUBLICATION_PASSPORT = "publication_passport"


class MaterialityTier(StrEnum):
    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"


class ProposalStatus(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISION_REQUIRED = "revision_required"
    SUPERSEDED = "superseded"
    EXECUTED = "executed"
    FAILED = "failed"


class ApprovalRequestStatus(StrEnum):
    CREATED = "created"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISION_REQUIRED = "revision_required"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
    INVALIDATED = "invalidated"


class ApprovalDecisionOutcome(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    REVISION_REQUIRED = "revision_required"
    MODIFY_PROPOSAL = "modify_proposal"
    REQUEST_EXPLANATION = "request_explanation"
    DEFER = "defer"
    CANCEL = "cancel"


class PreprocessingToolId(StrEnum):
    """Exact 12 approved Core MVP preprocessing tools (scaling tools remain disabled)."""

    IMPUTE_MEAN = "preprocessing:impute_mean"
    IMPUTE_MEDIAN = "preprocessing:impute_median"
    IMPUTE_MODE = "preprocessing:impute_mode"
    DROP_MISSING = "preprocessing:drop_missing"
    DROP_DUPLICATES = "preprocessing:drop_duplicates"
    OUTLIER_IQR = "preprocessing:outlier_iqr"
    OUTLIER_ZSCORE = "preprocessing:outlier_zscore"
    OUTLIER_TREATMENT = "preprocessing:outlier_treatment"
    CAST_TYPE = "preprocessing:cast_type"
    NORMALIZE_DATES = "preprocessing:normalize_dates"
    NORMALIZE_CATEGORIES = "preprocessing:normalize_categories"
    ENCODE_CATEGORICAL = "preprocessing:encode_categorical"


class ImputeMeanStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:impute_mean"] = "preprocessing:impute_mean"
    column: str = Field(min_length=1, max_length=128)


class ImputeMedianStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:impute_median"] = "preprocessing:impute_median"
    column: str = Field(min_length=1, max_length=128)


class ImputeModeStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:impute_mode"] = "preprocessing:impute_mode"
    column: str = Field(min_length=1, max_length=128)


class DropMissingStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:drop_missing"] = "preprocessing:drop_missing"
    columns: list[str] = Field(min_length=1, max_length=100)


class DropDuplicatesStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:drop_duplicates"] = "preprocessing:drop_duplicates"
    subset: list[str] | None = Field(default=None, max_length=100)
    keep: Literal["first", "last"] = "first"


class OutlierIqrStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:outlier_iqr"] = "preprocessing:outlier_iqr"
    column: str = Field(min_length=1, max_length=128)
    multiplier: float = Field(default=1.5, gt=0.0, le=10.0)


class OutlierZscoreStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:outlier_zscore"] = "preprocessing:outlier_zscore"
    column: str = Field(min_length=1, max_length=128)
    threshold: float = Field(default=3.0, gt=0.0, le=10.0)


class OutlierTreatmentStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:outlier_treatment"] = "preprocessing:outlier_treatment"
    column: str = Field(min_length=1, max_length=128)
    method: Literal["clip_iqr", "drop_iqr"] = "clip_iqr"
    multiplier: float = Field(default=1.5, gt=0.0, le=10.0)


class CastTypeStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:cast_type"] = "preprocessing:cast_type"
    column: str = Field(min_length=1, max_length=128)
    target_type: Literal["integer", "float", "string", "boolean"]


class NormalizeDatesStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:normalize_dates"] = "preprocessing:normalize_dates"
    column: str = Field(min_length=1, max_length=128)
    output_format: Literal["iso_date", "iso_timestamp"] = "iso_date"


class NormalizeCategoriesStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:normalize_categories"] = "preprocessing:normalize_categories"
    column: str = Field(min_length=1, max_length=128)
    operation: Literal["trim_whitespace", "lowercase", "uppercase", "synonym_map"] = (
        "trim_whitespace"
    )
    synonym_map: dict[str, str] = Field(default_factory=dict)
    is_key_or_analytical_column: bool = False

    @model_validator(mode="after")
    def _validate_synonym_map(self) -> NormalizeCategoriesStep:
        if self.operation == "synonym_map" and not self.synonym_map:
            raise ValueError("synonym_map operation requires a non-empty synonym_map.")
        if self.operation != "synonym_map" and self.synonym_map:
            raise ValueError("synonym_map is allowed only when operation='synonym_map'.")
        if len(self.synonym_map) > 200:
            raise ValueError("synonym_map may contain at most 200 entries.")
        return self


class EncodeCategoricalStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: Literal["preprocessing:encode_categorical"] = "preprocessing:encode_categorical"
    column: str = Field(min_length=1, max_length=128)
    method: Literal["one_hot", "ordinal"] = "one_hot"
    max_categories: int = Field(default=20, ge=2, le=50)


TransformationStep = Annotated[
    ImputeMeanStep
    | ImputeMedianStep
    | ImputeModeStep
    | DropMissingStep
    | DropDuplicatesStep
    | OutlierIqrStep
    | OutlierZscoreStep
    | OutlierTreatmentStep
    | CastTypeStep
    | NormalizeDatesStep
    | NormalizeCategoriesStep
    | EncodeCategoricalStep,
    Field(discriminator="tool_id"),
]


class WorkflowCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: WorkflowStage = WorkflowStage.PREPARATION_G2


class WorkflowRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    workspace_id: str
    project_id: str
    status: WorkflowStatus
    stage: WorkflowStage
    row_version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class WorkflowListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    items: list[WorkflowRead]
    cursor: str | None = None
    limit: int = Field(ge=1, le=100)
    has_more: bool


class TransformationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_version_id: str
    steps: list[TransformationStep] = Field(min_length=1, max_length=25)
    supersedes_proposal_id: str | None = None
    rationale: str | None = Field(default=None, max_length=1000)


class TransformationImpactStepRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    step_index: int = Field(ge=0)
    tool_id: str
    rows_before: int = Field(ge=0)
    rows_after: int = Field(ge=0)
    rows_removed: int = Field(ge=0)
    cells_changed: int = Field(ge=0)
    nulls_before: int = Field(ge=0)
    nulls_after: int = Field(ge=0)
    materiality_tier: MaterialityTier
    requires_g2: bool
    warnings: list[str] = Field(default_factory=list)
    data_loss_detected: bool = False
    is_exact_full_dataset: Literal[True] = True


class TransformationPreviewRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    proposal_id: str
    source_dataset_version_id: str
    ordered_recipe: list[dict[str, Any]]
    schema_before: list[ColumnSchemaRead]
    schema_after: list[ColumnSchemaRead]
    rows_before: int = Field(ge=0)
    rows_after: int = Field(ge=0)
    rows_removed: int = Field(ge=0)
    total_cells_changed: int = Field(ge=0)
    total_nulls_before: int = Field(ge=0)
    total_nulls_after: int = Field(ge=0)
    is_exact_full_dataset: Literal[True] = True
    representative_before: list[list[PreviewCellValue]]
    representative_after: list[list[PreviewCellValue]]
    sample_row_count: int = Field(ge=0)
    is_sample_representative_only: Literal[True] = True
    step_impacts: list[TransformationImpactStepRead]
    warnings: list[str] = Field(default_factory=list)
    potential_data_loss: bool = False
    materiality_tier: MaterialityTier
    requires_g2: bool
    g2_skip_justification: str | None = None
    source_modified: Literal[False] = False


class TransformationProposalRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    dataset_id: str
    parent_dataset_version_id: str
    proposal_version: int = Field(ge=1)
    supersedes_proposal_id: str | None = None
    recipe: list[dict[str, Any]]
    materiality_tier: MaterialityTier
    requires_g2: bool
    g2_skip_justification: str | None = None
    canonical_schema_version: str
    canonical_hash: str
    policy_version_id: str
    status: ProposalStatus
    row_version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class TransformationProposalListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    workflow_id: str
    items: list[TransformationProposalRead]


class ReviewRequestCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rationale: str | None = Field(default=None, max_length=1000)


class ApprovalRequestRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    workspace_id: str
    project_id: str
    workflow_id: str | None = None
    gate: Literal["G1", "G2", "G3", "G4"]
    target_type: str
    target_id: str
    proposal_version: int = Field(ge=1)
    canonical_hash: str
    dependency_refs: dict[str, Any]
    policy_version_id: str
    status: ApprovalRequestStatus
    rationale: str | None = None
    row_version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class ApprovalRequestListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    items: list[ApprovalRequestRead]


class ApprovalDecisionSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: ApprovalDecisionOutcome
    proposal_version: int = Field(ge=1)
    canonical_hash: str = Field(min_length=64, max_length=64)
    expected_row_version: int = Field(ge=1)
    comments: str | None = Field(default=None, max_length=1000)


class ApprovalDecisionRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    approval_request_id: str
    workspace_id: str
    project_id: str
    actor_user_id: str
    decision: ApprovalDecisionOutcome
    comments: str | None = None
    canonical_hash: str
    policy_version_id: str
    created_at: datetime


class ApprovalDecisionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    approval_request_id: str
    items: list[ApprovalDecisionRead]


class ApprovalInvalidationRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    approval_request_id: str
    reason_code: str
    reason_detail: str
    triggered_by_user_id: str | None = None
    created_at: datetime


class ApprovalInvalidationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    approval_request_id: str
    items: list[ApprovalInvalidationRead]


class TransformationExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_canonical_hash: str = Field(min_length=64, max_length=64)
    expected_proposal_version: int = Field(ge=1)


class TransformationExecutionRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    proposal_id: str
    approval_request_id: str | None = None
    approval_decision_id: str | None = None
    job_id: str
    parent_dataset_version_id: str
    output_dataset_version_id: str | None = None
    output_artifact_id: str | None = None
    output_sha256: str | None = None
    materiality_tier: MaterialityTier
    g2_skipped: bool
    g2_skip_justification: str | None = None
    status: Literal["queued", "running", "succeeded", "failed"]
    error_code: str | None = None
    error_detail: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class TransformationExecutionAcceptedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    execution: TransformationExecutionRead
    job: JobRead
    result_url: str
