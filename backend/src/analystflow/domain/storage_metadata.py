"""Pure domain contracts for Phase 4.3 durable storage metadata, lineage, and reconciliation."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from analystflow.storage.contracts import ArtifactCategory


class ArtifactLifecycleState(StrEnum):
    """Database persistence lifecycle states for immutable physical storage objects."""

    FINALIZED = "finalized"
    AVAILABLE = "available"
    ORPHANED = "orphaned"
    DELETED = "deleted"


class CreationIntentPool(StrEnum):
    """Storage accounting pool allocated to a write-ahead creation intent."""

    STAGING = "staging"
    TEMP = "temp"
    PERMANENT = "permanent"


class CreationIntentState(StrEnum):
    """Write-ahead state transitions coordinating physical staging and durable DB commits."""

    RESERVED = "reserved"
    STAGING = "staging"
    VERIFIED = "verified"
    FINALIZED = "finalized"
    COMMITTED = "committed"
    RECONCILED = "reconciled"
    ABORTED = "aborted"
    ORPHANED = "orphaned"


class DatasetSourceFormat(StrEnum):
    """Supported Core MVP tabular upload source formats (`FR-DAT-004`)."""

    CSV = "csv"
    XLSX = "xlsx"


class DatasetStatus(StrEnum):
    """Logical dataset metadata status."""

    PENDING = "pending"
    ACTIVE = "active"
    ERROR = "error"
    DELETED = "deleted"


class ArtifactOwnerType(StrEnum):
    """Allowlisted logical owner types recorded in `artifact_references`."""

    DATASET_ORIGINAL = "dataset_original"
    DATASET_VERSION = "dataset_version"
    RESULT = "result"
    CHART = "chart"
    REPORT = "report"
    PASSPORT = "passport"
    RESTORATION = "restoration"


class CreationIntentRead(BaseModel):
    """Sanitized representation of a durable storage creation intent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    actor_user_id: str
    target_storage_key: str
    category: ArtifactCategory
    staging_id: str | None = None
    reserved_bytes: int = Field(ge=0)
    actual_bytes: int | None = Field(default=None, ge=0)
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    actual_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    pool: CreationIntentPool
    state: CreationIntentState
    lease_expires_at: datetime
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime


class ArtifactRead(BaseModel):
    """Durable artifact catalog record enforcing AVAILABLE integrity invariants."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    workspace_id: str
    project_id: str
    created_by_user_id: str
    storage_key: str
    category: ArtifactCategory
    display_filename: str | None = None
    content_type: str | None = None
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    lifecycle_state: ArtifactLifecycleState
    created_at: datetime
    available_at: datetime | None = None

    @model_validator(mode="after")
    def _ensure_available_invariants(self) -> ArtifactRead:
        if self.lifecycle_state == ArtifactLifecycleState.AVAILABLE and self.available_at is None:
            raise ValueError(
                "AVAILABLE artifact records require a committed available_at timestamp."
            )
        return self


class ArtifactReferenceRead(BaseModel):
    """Workspace-scoped logical reference keeping physical bytes protected."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    artifact_id: str
    workspace_id: str
    project_id: str
    owner_type: ArtifactOwnerType
    owner_entity_id: str
    created_at: datetime


class DatasetRead(BaseModel):
    """Persisted project dataset metadata referencing an immutable V0 original artifact."""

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


class WorksheetSelectionRead(BaseModel):
    """Persisted XLSX worksheet selection and header metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    dataset_id: str
    workspace_id: str
    project_id: str
    sheet_name: str
    sheet_index: int = Field(ge=0)
    header_row_index: int = Field(ge=0)
    parser_summary_json: str | None = None
    created_at: datetime


class DatasetVersionRead(BaseModel):
    """Immutable V1+ dataset lineage metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    dataset_id: str
    workspace_id: str
    project_id: str
    version_number: int = Field(ge=1)
    parent_version_id: str | None = None
    worksheet_selection_id: str | None = None
    artifact_id: str
    columns_schema_json: str
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    is_restoration: bool
    created_at: datetime


class CrossProcessQuotaSnapshot(BaseModel):
    """Database-serialized quota accounting totals across committed and active intent bytes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace_id: str
    project_id: str
    committed_project_bytes: int = Field(ge=0)
    reserved_project_bytes: int = Field(ge=0)
    committed_runtime_bytes: int = Field(ge=0)
    reserved_runtime_bytes: int = Field(ge=0)
    active_temp_reserved_bytes: int = Field(ge=0)
    soft_quota_warning: bool = False


class ReconciliationReport(BaseModel):
    """Structured summary of write-ahead crash recovery and orphan cleanup."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    inspected_intents: int = Field(ge=0)
    aborted_staging_intents: int = Field(ge=0)
    cleaned_orphaned_finalized_files: int = Field(ge=0)
    reconciled_already_committed_intents: int = Field(ge=0)
    preserved_referenced_artifacts: int = Field(ge=0)
    errors: tuple[str, ...] = ()
