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
