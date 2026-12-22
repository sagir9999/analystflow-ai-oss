"""Typed Pydantic contracts for Phase 4.5 dataset profiling, quality assessment, and jobs."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class JobStatus(StrEnum):
    """Durable pre-workflow / workflow execution job lifecycle states."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType(StrEnum):
    """Allowlisted background job types."""

    PROFILE_DATASET_VERSION = "profile_dataset_version"
    EXECUTE_TRANSFORMATION = "execute_transformation"
    EXECUTE_ANALYTICAL_PLAN = "execute_analytical_plan"


class QualityStatus(StrEnum):
    """Consolidated version-level data quality assessment tier."""

    GOOD = "good"
    WARNINGS = "warnings"
    ISSUES_DETECTED = "issues_detected"


class LogicalColumnType(StrEnum):
    """Normalized logical analytical column types inferred from immutable V1 Parquet."""

    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    TEMPORAL = "temporal"
    CATEGORICAL = "categorical"
    TEXT = "text"
    EMPTY = "empty"


class NumericHistogramBin(BaseModel):
    """Finite equal-width histogram bin for numeric columns."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lower: float
    upper: float
    count: int = Field(ge=0)


class CategoryFrequency(BaseModel):
    """Deterministic top-value frequency summary for categorical/text columns."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: str
    count: int = Field(ge=0)
    share: float = Field(ge=0.0, le=1.0)


class ColumnProfileRead(BaseModel):
    """Per-column deterministic statistics, missingness, cardinality, and sensitivity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    duckdb_dtype: str
    logical_type: LogicalColumnType
    nullable: bool
    non_null_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    missing_rate: float = Field(ge=0.0, le=1.0)
    distinct_count: int = Field(ge=0)
    distinct_ratio: float | None = None
    is_empty: bool
    is_constant: bool
    is_all_unique: bool
    is_high_cardinality: bool
    type_ambiguity_flag: bool = False
    potential_pii: bool = False
    pii_categories: list[str] = Field(default_factory=list)
    pii_detection_basis: Literal["none", "column_name", "value_pattern", "both"] = "none"

    count: int = Field(ge=0)
    sum: float | None = None
    mean: float | None = None
    median: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    range: float | None = None
    q25: float | None = None
    q75: float | None = None
    iqr: float | None = None
    population_variance: float | None = None
    sample_variance: float | None = None
    population_std_dev: float | None = None
    sample_std_dev: float | None = None
    skewness: float | None = None
    outlier_count_iqr: int | None = None
    outlier_count_zscore: int | None = None
    histogram: list[NumericHistogramBin] = Field(default_factory=list)

    top_values: list[CategoryFrequency] = Field(default_factory=list)
    top_values_redacted: bool = False
    min_timestamp: str | None = None
    max_timestamp: str | None = None
    undefined_explanations: dict[str, str] = Field(default_factory=dict)


class QualityFlagRead(BaseModel):
    """Structured dataset quality warning or issue indicator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    severity: Literal["info", "warning", "high"]
    column: str | None = None
    detail: str


class SchemaColumnDetailRead(BaseModel):
    """Schema column summary including optional ambiguity/PII flags when profiled."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    dtype: str
    nullable: bool
    logical_type: LogicalColumnType | None = None
    type_ambiguity_flag: bool | None = None
    potential_pii: bool | None = None


class DatasetVersionSchemaResponse(BaseModel):
    """Schema endpoint payload aligned with GET `/api/v1/dataset-versions/{id}/schema`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_version_id: str
    dataset_id: str
    version_number: int = Field(ge=1)
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    profiled: bool
    columns: list[SchemaColumnDetailRead]


class DatasetProfileRead(BaseModel):
    """Consolidated profile payload for GET `/api/v1/dataset-versions/{id}/profile`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    dataset_id: str
    dataset_version_id: str
    job_id: str
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    exact_duplicate_rows: int = Field(ge=0)
    duplicate_row_rate: float = Field(ge=0.0, le=1.0)
    rows_with_missing_count: int = Field(ge=0)
    total_missing_cells: int = Field(ge=0)
    constant_column_count: int = Field(ge=0)
    empty_column_count: int = Field(ge=0)
    potential_pii_column_count: int = Field(ge=0)
    quality_status: QualityStatus
    columns: list[ColumnProfileRead]
    sensitivity_disclaimer: str
    computed_at: datetime


class DatasetQualityReportRead(BaseModel):
    """Consolidated data quality payload for GET `/api/v1/dataset-versions/{id}/quality`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_version_id: str
    dataset_id: str
    job_id: str
    quality_status: QualityStatus
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    exact_duplicate_rows: int = Field(ge=0)
    duplicate_row_rate: float = Field(ge=0.0, le=1.0)
    rows_with_missing_count: int = Field(ge=0)
    total_missing_cells: int = Field(ge=0)
    empty_columns: list[str]
    constant_columns: list[str]
    high_missingness_columns: list[str]
    any_missingness_columns: list[str]
    outlier_iqr_columns: list[str]
    outlier_zscore_columns: list[str]
    type_ambiguity_columns: list[str]
    potential_pii_columns: list[str]
    flags: list[QualityFlagRead]
    sensitivity_disclaimer: str
    computed_at: datetime


class JobRead(BaseModel):
    """Sanitized durable job status payload."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    workflow_id: str | None = None
    dataset_version_id: str | None = None
    job_type: JobType
    status: JobStatus
    fencing_token: int = Field(ge=1)
    attempt_count: int = Field(ge=0)
    max_attempts: int = Field(ge=1)
    error_code: str | None = None
    error_detail: str | None = None
    status_url: str
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime


class JobAttemptRead(BaseModel):
    """Sanitized execution attempt record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    job_id: str
    attempt_number: int = Field(ge=1)
    fencing_token: int = Field(ge=1)
    status: Literal["running", "succeeded", "failed"]
    error_code: str | None = None
    error_detail: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class JobAttemptsResponse(BaseModel):
    """Ordered attempt ledger response for GET `/api/v1/jobs/{id}/attempts`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    job_id: str
    items: list[JobAttemptRead]


PREVIEW_DEFAULT_LIMIT = 50
PREVIEW_MAX_LIMIT = 200
PREVIEW_MAX_CELL_CHARS = 1024
PREVIEW_MAX_RESPONSE_BYTES = 3 * 1024 * 1024

PreviewCellValue = str | int | float | bool | None


class PreviewColumnRead(BaseModel):
    """Column metadata returned alongside bounded read-only dataset preview rows."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    dtype: str
    nullable: bool
    logical_type: LogicalColumnType | None = None
    potential_pii: bool | None = None


class PreviewRowRead(BaseModel):
    """Single deterministic row slice preserving exact column ordering."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    row_index: int = Field(ge=0)
    values: list[PreviewCellValue]


class DatasetVersionPreviewResponse(BaseModel):
    """Paginated read-only preview aligned with GET `/api/v1/dataset-versions/{id}/preview`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_version_id: str
    dataset_id: str
    version_number: int = Field(ge=1)
    columns: list[PreviewColumnRead]
    items: list[PreviewRowRead]
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=PREVIEW_MAX_LIMIT)
    returned_rows: int = Field(ge=0)
    total_rows: int = Field(ge=0)
    cursor: str | None = None
    previous_cursor: str | None = None
    has_more: bool
    truncated_cells_count: int = Field(ge=0)
    sensitivity_disclaimer: str


class ProfileJobAcceptedResponse(BaseModel):
    """202 Accepted response payload returned after durable profile job persistence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    job: JobRead
    profile_url: str
    quality_url: str
