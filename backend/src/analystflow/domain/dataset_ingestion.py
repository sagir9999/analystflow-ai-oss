"""Typed Pydantic contracts for Phase 4.4 dataset upload, worksheet selection, and V1 ingestion."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from analystflow.domain.storage_metadata import (
    DatasetSourceFormat,
    DatasetStatus,
    WorksheetSelectionRead,
)


class ColumnSchemaRead(BaseModel):
    """Typed column descriptor stored on a materialized V1 dataset version."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    dtype: str
    nullable: bool


class DatasetApiRead(BaseModel):
    """Sanitized dataset API response without exposing internal host storage paths."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    original_artifact_id: str
    source_format: DatasetSourceFormat
    original_filename: str
    status: DatasetStatus
    active_version_id: str | None = None
    row_version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class DatasetListResponse(BaseModel):
    """Paginated project dataset list matching API_SPECIFICATION.md."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[DatasetApiRead]
    cursor: str | None = None
    limit: int = Field(ge=1, le=100)
    has_more: bool


class WorksheetInfo(BaseModel):
    """Safe worksheet metadata extracted from immutable V0 XLSX bytes without formula evaluation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sheet_name: str
    sheet_index: int = Field(ge=0)
    estimated_rows: int | None = Field(default=None, ge=0)
    estimated_columns: int | None = Field(default=None, ge=0)


class WorksheetListResponse(BaseModel):
    """Response listing inspectable worksheets belonging to an uploaded XLSX dataset."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str
    source_format: DatasetSourceFormat
    items: list[WorksheetInfo]


class WorksheetSelectionRequest(BaseModel):
    """Validated user request selecting an XLSX worksheet and header row for V1 ingestion."""

    model_config = ConfigDict(extra="forbid")

    sheet_index: int | None = Field(default=None, ge=0)
    sheet_name: str | None = Field(default=None, min_length=1, max_length=255)
    header_row_index: int = Field(default=0, ge=0, le=500)

    @model_validator(mode="after")
    def _require_sheet_identifier(self) -> WorksheetSelectionRequest:
        if self.sheet_index is None and self.sheet_name is None:
            raise ValueError("Provide either sheet_index or sheet_name.")
        if self.sheet_name is not None and not self.sheet_name.strip():
            raise ValueError("sheet_name must not be blank.")
        return self


class DatasetVersionApiRead(BaseModel):
    """Immutable dataset version API response exposing parsed tabular schema and lineage."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    dataset_id: str
    workspace_id: str
    project_id: str
    version_number: int = Field(ge=1)
    parent_version_id: str | None = None
    worksheet_selection_id: str | None = None
    artifact_id: str
    columns: list[ColumnSchemaRead]
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    is_restoration: bool
    created_at: datetime


class DatasetVersionListResponse(BaseModel):
    """Ordered dataset version lineage response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str
    items: list[DatasetVersionApiRead]


class WorksheetSelectionResultRead(BaseModel):
    """Result returned after persisting XLSX worksheet selection and V1 Parquet materialization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    selection: WorksheetSelectionRead
    dataset: DatasetApiRead
    version: DatasetVersionApiRead


class DatasetUpdateRequest(BaseModel):
    """Allowlisted mutable display metadata for an owned dataset (FR-PRJ-003, FR-DAT-009)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    original_filename: str = Field(min_length=1, max_length=255)
    expected_row_version: int = Field(ge=1)


class DatasetRestorationRequest(BaseModel):
    """Request to restore an immutable prior V1+ dataset version (FR-DAT-012, FR-PRE-014)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    target_version_id: str = Field(min_length=1, max_length=36)
    expected_row_version: int = Field(ge=1)
    rationale: str | None = Field(default=None, max_length=1000)


class DatasetRestorationResponse(BaseModel):
    """Durable restoration outcome recording new active version and downstream invalidations."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset: DatasetApiRead
    restored_version: DatasetVersionApiRead
    source_version_id: str
    source_version_number: int = Field(ge=1)
    artifact_sha256: str
    invalidated_transformation_proposals: list[str]
    invalidated_plan_versions: list[str]
    invalidated_approval_requests: list[str]
    retained_historical_results_count: int = Field(ge=0)
    rationale: str | None = None


class DatasetDeleteResponse(BaseModel):
    """Controlled dataset deletion outcome with logical quota and shared-artifact accounting.

    Note: `released_quota_bytes` reflects **logical DB quota** released when unshared artifacts
    transition to `deleted`. Physical disk reclamation is complete only when
    `cleanup_status == "complete"`.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str
    status: DatasetStatus
    already_deleted: bool = False
    deleted_artifacts_count: int = Field(ge=0)
    preserved_shared_artifacts_count: int = Field(ge=0)
    released_quota_bytes: int = Field(ge=0)
    pending_cleanup_count: int = Field(ge=0)
    cleanup_status: str
