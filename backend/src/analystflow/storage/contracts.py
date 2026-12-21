"""Typed Phase 4.2 contracts for storage keys, lifecycle states, quotas, and adapters.

Metadata contracts intentionally exclude raw local filesystem paths and reserve `AVAILABLE`
status transitions for Phase 4.3 durable database metadata (`artifacts`, `creation_intents`,
and `artifact_references`).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, BinaryIO, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

if TYPE_CHECKING:
    from analystflow.core.config import Settings

_MIB = 1024 * 1024
_GIB = 1024 * 1024 * 1024


def utc_now_iso() -> str:
    """Return canonical microsecond UTC ISO timestamp."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class ArtifactCategory(StrEnum):
    """Allowlisted physical storage categories aligned with STORAGE_ARCHITECTURE.md."""

    ORIGINAL_DATASET = "original_dataset"
    DATASET_VERSION = "dataset_version"
    RESULT_ARTIFACT = "result_artifact"
    CHART_ARTIFACT = "chart_artifact"
    REPORT_ARTIFACT = "report_artifact"
    PASSPORT_ARTIFACT = "passport_artifact"


class StorageState(StrEnum):
    """Physical vs durable availability lifecycle states (`STORAGE_ARCHITECTURE.md`).

    Note: Phase 4.2 transitions physical objects up to `FINALIZED`. Transitioning to
    `AVAILABLE` requires committed Phase 4.3 database metadata (`artifacts` and
    `artifact_references`) reconciling `creation_intents`.
    """

    RESERVED = "reserved"
    STAGED = "staged"
    VERIFIED = "verified"
    FINALIZED = "finalized"
    AVAILABLE = "available"


class EmptyObjectPolicy(StrEnum):
    """Explicit policy controlling zero-byte staged inputs."""

    REJECT = "reject"
    ALLOW = "allow"


class StorageScope(BaseModel):
    """Server-resolved ownership scope enclosing every project-level storage key."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace_id: str
    project_id: str
    dataset_id: str | None = None

    @field_validator("workspace_id", "project_id")
    @classmethod
    def _validate_required_uuid(cls, value: str) -> str:
        from analystflow.storage.keys import validate_uuid_segment

        return validate_uuid_segment(value, "scope_id")

    @field_validator("dataset_id")
    @classmethod
    def _validate_optional_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from analystflow.storage.keys import validate_uuid_segment

        return validate_uuid_segment(value, "dataset_id")


class StorageKey(BaseModel):
    """Validated relative storage key generated from server UUIDs and allowlisted categories."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    raw_key: str
    category: ArtifactCategory
    workspace_id: str
    project_id: str
    dataset_id: str | None = None
    artifact_id: str

    @model_validator(mode="after")
    def _validate_canonical_roundtrip(self) -> StorageKey:
        from analystflow.storage.keys import build_storage_key_string

        expected = build_storage_key_string(
            category=self.category,
            workspace_id=self.workspace_id,
            project_id=self.project_id,
            dataset_id=self.dataset_id,
            artifact_id=self.artifact_id,
        )
        if self.raw_key != expected:
            raise ValueError("StorageKey raw_key does not match canonical structure.")
        return self


class StagingReference(BaseModel):
    """Metadata handle for an owned staged write inside the staging namespace."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    staging_id: str
    scope: StorageScope
    target_key: StorageKey
    reserved_bytes: int = Field(ge=0)
    actual_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    state: StorageState = StorageState.STAGED
    display_filename: str | None = Field(default=None, max_length=255)
    content_type: str | None = Field(default=None, max_length=120)
    created_at_utc: str = Field(default_factory=utc_now_iso)


class IntegrityVerificationResult(BaseModel):
    """Outcome of byte-length and SHA-256 verification for staged or finalized objects."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    verified: bool
    storage_key: str | None = None
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    actual_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_size_bytes: int | None = Field(default=None, ge=0)
    actual_size_bytes: int = Field(ge=0)
    verified_at_utc: str = Field(default_factory=utc_now_iso)
    failure_reason: str | None = None


class FinalizedStorageReference(BaseModel):
    """Immutable physical storage result (no raw host paths; DB link pending Phase 4.3)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    storage_key: StorageKey
    category: ArtifactCategory
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    state: StorageState = StorageState.FINALIZED
    display_filename: str | None = Field(default=None, max_length=255)
    content_type: str | None = Field(default=None, max_length=120)
    finalized_at_utc: str = Field(default_factory=utc_now_iso)

    @model_validator(mode="after")
    def _ensure_finalized_only(self) -> FinalizedStorageReference:
        if self.state != StorageState.FINALIZED:
            raise ValueError(
                "Phase 4.2 finalized storage objects remain in FINALIZED state until "
                "Phase 4.3 commits durable artifact metadata."
            )
        if self.category != self.storage_key.category:
            raise ValueError("Category mismatch between FinalizedStorageReference and StorageKey.")
        return self


class TemporaryFileHandle(BaseModel):
    """Opaque handle referencing an owned temporary file inside `temporary/`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    temp_id: str
    scope: StorageScope
    size_bytes: int = Field(ge=0)
    created_at_utc: str = Field(default_factory=utc_now_iso)


class StorageQuotaConfig(BaseModel):
    """Byte-denominated storage limits derived from authoritative `Settings`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_upload_bytes: int = Field(default=25 * _MIB, gt=0)
    project_storage_quota_bytes: int = Field(default=500 * _MIB, gt=0)
    temporary_storage_budget_bytes: int = Field(default=500 * _MIB, gt=0)
    runtime_soft_quota_bytes: int = Field(default=4 * _GIB, gt=0)
    runtime_hard_quota_bytes: int = Field(default=5 * _GIB, gt=0)
    min_free_disk_bytes: int = Field(default=10 * _GIB, gt=0)

    @model_validator(mode="after")
    def _validate_relationships(self) -> StorageQuotaConfig:
        if self.runtime_soft_quota_bytes > self.runtime_hard_quota_bytes:
            raise ValueError("runtime_soft_quota_bytes must be <= runtime_hard_quota_bytes.")
        if self.temporary_storage_budget_bytes > self.runtime_soft_quota_bytes:
            raise ValueError("temporary_storage_budget_bytes must fit within soft quota.")
        if self.project_storage_quota_bytes > self.runtime_hard_quota_bytes:
            raise ValueError("project_storage_quota_bytes must not exceed runtime hard quota.")
        return self

    @classmethod
    def from_settings(cls, settings: Settings) -> StorageQuotaConfig:
        """Construct binary-unit storage quotas matching `core.config.Settings`."""
        return cls(
            max_upload_bytes=settings.max_upload_size_mb * _MIB,
            project_storage_quota_bytes=settings.project_storage_quota_mb * _MIB,
            temporary_storage_budget_bytes=settings.temp_storage_budget_mb * _MIB,
            runtime_soft_quota_bytes=settings.runtime_storage_soft_quota_gb * _GIB,
            runtime_hard_quota_bytes=settings.runtime_storage_hard_quota_gb * _GIB,
            min_free_disk_bytes=settings.min_free_disk_guard_gb * _GIB,
        )


class StorageUsageSnapshot(BaseModel):
    """Current namespace storage accounting breakdown across categories and staging/temp."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    originals_bytes: int = Field(ge=0)
    versions_bytes: int = Field(ge=0)
    artifacts_bytes: int = Field(ge=0)
    staging_bytes: int = Field(ge=0)
    temporary_bytes: int = Field(ge=0)
    active_reserved_bytes: int = Field(ge=0)
    project_total_bytes: int = Field(ge=0)
    runtime_total_bytes: int = Field(ge=0)
    free_disk_bytes: int = Field(ge=0)
    soft_quota_warning: bool = False


class StoragePort(Protocol):
    """Common storage abstraction between local filesystem and hosted object storage."""

    def initialize(self) -> None: ...

    def put_if_absent(
        self,
        *,
        scope: StorageScope,
        category: ArtifactCategory,
        stream: BinaryIO,
        display_filename: str | None = None,
        content_type: str | None = None,
        declared_size_bytes: int | None = None,
        max_object_bytes: int | None = None,
        empty_policy: EmptyObjectPolicy = EmptyObjectPolicy.REJECT,
        artifact_id: str | None = None,
    ) -> FinalizedStorageReference: ...

    def exists(self, *, scope: StorageScope, storage_key: StorageKey | str) -> bool: ...

    def metadata(
        self, *, scope: StorageScope, storage_key: StorageKey | str
    ) -> FinalizedStorageReference: ...

    def verify_hash(
        self,
        *,
        scope: StorageScope,
        storage_key: StorageKey | str,
        expected_sha256: str,
        expected_size_bytes: int | None = None,
    ) -> IntegrityVerificationResult: ...

    def open_read_stream(
        self,
        *,
        scope: StorageScope,
        storage_key: StorageKey | str,
        chunk_size: int = 65536,
    ) -> AbstractContextManager[Iterator[bytes]]: ...

    def controlled_delete(
        self, *, scope: StorageScope, target: StagingReference | TemporaryFileHandle | StorageKey
    ) -> bool: ...
