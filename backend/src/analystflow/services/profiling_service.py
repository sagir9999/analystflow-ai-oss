"""Application service managing durable dataset profiling jobs, execution, and readback."""

from __future__ import annotations

import base64
import json
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta

import duckdb
from sqlalchemy.orm import Session, sessionmaker

from analystflow.analytical.numerical import dumps_json_strict
from analystflow.core.config import Settings
from analystflow.core.errors import (
    ArtifactIntegrityError,
    AuthorizationDeniedError,
    ResourceNotFoundError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.dataset_ingestion import ColumnSchemaRead
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.domain.profiling import (
    PREVIEW_DEFAULT_LIMIT,
    PREVIEW_MAX_LIMIT,
    ColumnProfileRead,
    DatasetProfileRead,
    DatasetQualityReportRead,
    DatasetVersionPreviewResponse,
    DatasetVersionSchemaResponse,
    JobAttemptRead,
    JobAttemptsResponse,
    JobRead,
    JobStatus,
    JobType,
    PreviewColumnRead,
    ProfileJobAcceptedResponse,
    QualityFlagRead,
    QualityStatus,
    SchemaColumnDetailRead,
)
from analystflow.infrastructure.database.session import immediate_write_session_scope, session_scope
from analystflow.repositories.profiling_models import (
    DatasetProfileModel,
    JobAttemptModel,
    JobModel,
)
from analystflow.repositories.profiling_repository import ProfilingRepository
from analystflow.repositories.storage_metadata_repository import StorageMetadataRepository
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.repositories.workspace_project_repository import WorkspaceRepository
from analystflow.services.authorization import require_authorized
from analystflow.services.tabular_preview import preview_parquet_file
from analystflow.services.tabular_profiler import (
    SENSITIVITY_DISCLAIMER,
    profile_parquet_file,
)
from analystflow.storage import LocalFilesystemStorageAdapter, StorageError, StorageScope

_PREVIEW_CURSOR_PREFIX = "p1:"
_MAX_PREVIEW_CURSOR_LEN = 128


def encode_preview_cursor(offset: int) -> str:
    """Encode a deterministic non-negative row offset as an opaque URL-safe cursor."""
    if offset < 0:
        raise ValidationAppError("Preview offset must be non-negative.")
    raw = f"{_PREVIEW_CURSOR_PREFIX}{offset}".encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_preview_cursor(cursor: str) -> int:
    """Decode and strictly validate an opaque preview pagination cursor."""
    if not cursor or len(cursor) > _MAX_PREVIEW_CURSOR_LEN:
        raise ValidationAppError("Invalid preview pagination cursor.")
    try:
        decoded = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("ascii")
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationAppError("Invalid preview pagination cursor.") from exc
    if not decoded.startswith(_PREVIEW_CURSOR_PREFIX):
        raise ValidationAppError("Invalid preview pagination cursor.")
    num_part = decoded[len(_PREVIEW_CURSOR_PREFIX) :]
    if not num_part.isdigit():
        raise ValidationAppError("Invalid preview pagination cursor.")
    offset = int(num_part)
    # Reject non-canonical leading zeros or values above 1,000,000,000 rows.
    if str(offset) != num_part or offset > 1_000_000_000:
        raise ValidationAppError("Invalid preview pagination cursor.")
    return offset


_logger = get_logger("analystflow.services.profiling")


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _validate_uuid(raw_id: str, label: str) -> str:
    try:
        parsed = uuid.UUID(raw_id)
    except ValueError as exc:
        raise ValidationAppError(f"Invalid {label} UUID identifier.") from exc
    if str(parsed) != raw_id:
        raise ValidationAppError(f"Invalid {label} UUID identifier.")
    return raw_id


def _resolve_active_owned_workspace(
    session: Session,
    current_user: AuthenticatedUser,
    permission: Permission,
) -> WorkspaceModel:
    workspace = WorkspaceRepository(session).get_personal_workspace_for_owner(current_user.user_id)
    if workspace is None or workspace.status != "active":
        require_authorized(
            current_user,
            permission,
            ownership=ResourceOwnershipContext(owner_user_id=None),
        )
        raise AuthorizationDeniedError("No active personal workspace is available.")

    require_authorized(
        current_user,
        permission,
        ownership=ResourceOwnershipContext(
            owner_user_id=workspace.owner_user_id,
            workspace_id=workspace.id,
            require_workspace_match=True,
        ),
    )
    return workspace


def _to_job_read(model: JobModel) -> JobRead:
    return JobRead(
        id=model.id,
        workspace_id=model.workspace_id,
        project_id=model.project_id,
        workflow_id=model.workflow_id,
        dataset_version_id=model.dataset_version_id,
        job_type=JobType(model.job_type),
        status=JobStatus(model.status),
        fencing_token=model.fencing_token,
        attempt_count=model.attempt_count,
        max_attempts=model.max_attempts,
        error_code=model.error_code,
        error_detail=model.error_detail,
        status_url=f"/api/v1/jobs/{model.id}",
        created_at=model.created_at,
        started_at=model.started_at,
        completed_at=model.completed_at,
        updated_at=model.updated_at,
    )


def _to_attempt_read(model: JobAttemptModel) -> JobAttemptRead:
    return JobAttemptRead(
        id=model.id,
        job_id=model.job_id,
        attempt_number=model.attempt_number,
        fencing_token=model.fencing_token,
        status=model.status,  # type: ignore[arg-type]
        error_code=model.error_code,
        error_detail=model.error_detail,
        started_at=model.started_at,
        completed_at=model.completed_at,
    )


def _to_profile_read(model: DatasetProfileModel) -> DatasetProfileRead:
    raw_profile = json.loads(model.profile_json)
    columns = [ColumnProfileRead.model_validate(item) for item in raw_profile["columns"]]
    return DatasetProfileRead(
        id=model.id,
        workspace_id=model.workspace_id,
        project_id=model.project_id,
        dataset_id=model.dataset_id,
        dataset_version_id=model.dataset_version_id,
        job_id=model.job_id,
        row_count=model.row_count,
        column_count=model.column_count,
        exact_duplicate_rows=model.exact_duplicate_rows,
        duplicate_row_rate=model.duplicate_row_rate,
        rows_with_missing_count=model.rows_with_missing_count,
        total_missing_cells=model.total_missing_cells,
        constant_column_count=model.constant_column_count,
        empty_column_count=model.empty_column_count,
        potential_pii_column_count=model.potential_pii_column_count,
        quality_status=QualityStatus(model.quality_status),
        columns=columns,
        sensitivity_disclaimer=str(
            raw_profile.get("sensitivity_disclaimer", SENSITIVITY_DISCLAIMER)
        ),
        computed_at=model.computed_at,
    )


def _to_quality_read(model: DatasetProfileModel) -> DatasetQualityReportRead:
    raw_q = json.loads(model.quality_json)
    flags = [QualityFlagRead.model_validate(item) for item in raw_q.get("flags", [])]
    return DatasetQualityReportRead(
        dataset_version_id=model.dataset_version_id,
        dataset_id=model.dataset_id,
        job_id=model.job_id,
        quality_status=QualityStatus(model.quality_status),
        row_count=model.row_count,
        column_count=model.column_count,
        exact_duplicate_rows=model.exact_duplicate_rows,
        duplicate_row_rate=model.duplicate_row_rate,
        rows_with_missing_count=model.rows_with_missing_count,
        total_missing_cells=model.total_missing_cells,
        empty_columns=list(raw_q["empty_columns"]),
        constant_columns=list(raw_q["constant_columns"]),
        high_missingness_columns=list(raw_q["high_missingness_columns"]),
        any_missingness_columns=list(raw_q["any_missingness_columns"]),
        outlier_iqr_columns=list(raw_q["outlier_iqr_columns"]),
        outlier_zscore_columns=list(raw_q["outlier_zscore_columns"]),
        type_ambiguity_columns=list(raw_q["type_ambiguity_columns"]),
        potential_pii_columns=list(raw_q["potential_pii_columns"]),
        flags=flags,
        sensitivity_disclaimer=str(raw_q.get("sensitivity_disclaimer", SENSITIVITY_DISCLAIMER)),
        computed_at=model.computed_at,
    )


class DatasetProfilingService:
    """Orchestrates durable pre-workflow profiling jobs and DuckDB quality reporting."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        adapter: LocalFilesystemStorageAdapter,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._adapter = adapter
        self._worker_semaphore = threading.Semaphore(settings.max_concurrent_analytical_jobs)

    def enqueue_profile_job(
        self, current_user: AuthenticatedUser, *, dataset_version_id: str
    ) -> ProfileJobAcceptedResponse:
        """Persist a queued durable profiling job (workflow_id=NULL) before execution."""
        vid = _validate_uuid(dataset_version_id, "version_id")
        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(session, current_user, Permission.JOB_WRITE)
            storage_repo = StorageMetadataRepository(session)
            version = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=vid, workspace_id=workspace.id
            )
            if version is None:
                raise ResourceNotFoundError("Dataset version was not found.")
            parent_ds = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=version.dataset_id, workspace_id=workspace.id
            )
            if parent_ds is None or parent_ds.status != "active":
                raise WorkflowStateConflictError(
                    "Dataset is not active and cannot accept new profiling jobs."
                )

            now = _utc_now()
            job = JobModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace.id,
                project_id=version.project_id,
                workflow_id=None,
                dataset_version_id=version.id,
                created_by_user_id=current_user.user_id,
                job_type=JobType.PROFILE_DATASET_VERSION.value,
                status=JobStatus.QUEUED.value,
                fencing_token=1,
                attempt_count=0,
                max_attempts=1 + self._settings.max_automatic_recoverable_retries,
                lease_owner=None,
                lease_expires_at=None,
                heartbeat_at=None,
                error_code=None,
                error_detail=None,
                row_version=1,
                created_at=now,
                started_at=None,
                completed_at=None,
                updated_at=now,
            )
            ProfilingRepository(session).add_job(job)
            job_read = _to_job_read(job)

        _logger.info(
            "profile_job_enqueued",
            job_id=job_read.id,
            workspace_id=job_read.workspace_id,
            project_id=job_read.project_id,
            dataset_version_id=vid,
        )
        return ProfileJobAcceptedResponse(
            job=job_read,
            profile_url=f"/api/v1/dataset-versions/{vid}/profile",
            quality_url=f"/api/v1/dataset-versions/{vid}/quality",
        )

    def execute_profile_job(self, *, job_id: str, workspace_id: str) -> None:
        """Execute a queued durable profile job under concurrency & fencing guarantees."""
        with self._worker_semaphore:
            now = _utc_now()
            lease_ttl = self._settings.standard_operation_timeout_seconds
            lease_owner = f"local-profiler-pid-{os.getpid()}"

            with immediate_write_session_scope(self._session_factory) as session:
                prof_repo = ProfilingRepository(session)
                claimed = prof_repo.claim_queued_job(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    lease_owner=lease_owner,
                    lease_expires_at=now + timedelta(seconds=lease_ttl),
                    now=now,
                )
                if claimed is None:
                    return

                attempt_id = str(uuid.uuid4())
                fencing_token = claimed.fencing_token
                version_id = claimed.dataset_version_id
                project_id = claimed.project_id
                prof_repo.add_job_attempt(
                    JobAttemptModel(
                        id=attempt_id,
                        job_id=claimed.id,
                        workspace_id=workspace_id,
                        project_id=project_id,
                        attempt_number=claimed.attempt_count,
                        fencing_token=fencing_token,
                        status="running",
                        started_at=now,
                    )
                )

                storage_repo = StorageMetadataRepository(session)
                if version_id is None:
                    prof_repo.mark_job_failed(
                        job_id=job_id,
                        workspace_id=workspace_id,
                        expected_fencing_token=fencing_token,
                        error_code="INVALID_JOB_TARGET",
                        error_detail="Profiling job is missing target dataset_version_id.",
                        now=_utc_now(),
                    )
                    attempt_row = prof_repo.get_attempt_by_id(
                        attempt_id=attempt_id, workspace_id=workspace_id
                    )
                    if attempt_row is not None:
                        attempt_row.status = "failed"
                        attempt_row.error_code = "INVALID_JOB_TARGET"
                        attempt_row.completed_at = _utc_now()
                    return

                version = storage_repo.get_dataset_version_by_id_and_scope(
                    version_id=version_id, workspace_id=workspace_id
                )
                artifact = (
                    storage_repo.get_artifact_by_id_and_scope(
                        artifact_id=version.artifact_id,
                        workspace_id=workspace_id,
                        project_id=version.project_id,
                    )
                    if version is not None
                    else None
                )
                if version is None or artifact is None:
                    prof_repo.mark_job_failed(
                        job_id=job_id,
                        workspace_id=workspace_id,
                        expected_fencing_token=fencing_token,
                        error_code="VERSION_ARTIFACT_NOT_FOUND",
                        error_detail="Target dataset version or artifact could not be resolved.",
                        now=_utc_now(),
                    )
                    attempt_row = prof_repo.get_attempt_by_id(
                        attempt_id=attempt_id, workspace_id=workspace_id
                    )
                    if attempt_row is not None:
                        attempt_row.status = "failed"
                        attempt_row.error_code = "VERSION_ARTIFACT_NOT_FOUND"
                        attempt_row.completed_at = _utc_now()
                    return

                dataset_id = version.dataset_id
                storage_key = artifact.storage_key
                scope = StorageScope(
                    workspace_id=workspace_id,
                    project_id=version.project_id,
                    dataset_id=dataset_id,
                )

            try:
                computed = self._adapter.inspect_finalized_file(
                    scope=scope,
                    storage_key=storage_key,
                    inspector=profile_parquet_file,
                )
                profile_payload = {
                    "columns": [c.model_dump() for c in computed.columns],
                    "sensitivity_disclaimer": computed.sensitivity_disclaimer,
                }
                quality_payload = {
                    "empty_columns": computed.empty_columns,
                    "constant_columns": computed.constant_columns,
                    "high_missingness_columns": computed.high_missingness_columns,
                    "any_missingness_columns": computed.any_missingness_columns,
                    "outlier_iqr_columns": computed.outlier_iqr_columns,
                    "outlier_zscore_columns": computed.outlier_zscore_columns,
                    "type_ambiguity_columns": computed.type_ambiguity_columns,
                    "potential_pii_columns": computed.potential_pii_columns,
                    "flags": [f.model_dump() for f in computed.flags],
                    "sensitivity_disclaimer": computed.sensitivity_disclaimer,
                }
                profile_json = dumps_json_strict(profile_payload)
                quality_json = dumps_json_strict(quality_payload)
            except (StorageError, ValueError, RuntimeError, OSError) as exc:
                err_code = exc.code if isinstance(exc, StorageError) else "PROFILING_FAILED"
                err_detail = (
                    exc.detail
                    if isinstance(exc, StorageError)
                    else f"Profiling failed safely ({type(exc).__name__})."
                )
                done_at = _utc_now()
                with immediate_write_session_scope(self._session_factory) as session:
                    prof_repo = ProfilingRepository(session)
                    failed_committed = prof_repo.mark_job_failed(
                        job_id=job_id,
                        workspace_id=workspace_id,
                        expected_fencing_token=fencing_token,
                        error_code=err_code,
                        error_detail=err_detail,
                        now=done_at,
                    )
                    attempt_row = prof_repo.get_attempt_by_id(
                        attempt_id=attempt_id, workspace_id=workspace_id
                    )
                    if attempt_row is not None:
                        attempt_row.status = "failed"
                        if failed_committed:
                            attempt_row.error_code = err_code[:64]
                            attempt_row.error_detail = err_detail[:500]
                        else:
                            attempt_row.error_code = "STALE_FENCING_TOKEN"
                            attempt_row.error_detail = (
                                "Worker lost fencing ownership before failure commit."
                            )
                        attempt_row.completed_at = done_at
                _logger.warning(
                    "profile_job_failed" if failed_committed else "profile_job_failure_fenced",
                    job_id=job_id,
                    workspace_id=workspace_id,
                    error_category=err_code if failed_committed else "STALE_FENCING_TOKEN",
                )
                return

            done_at = _utc_now()
            with immediate_write_session_scope(self._session_factory) as session:
                prof_repo = ProfilingRepository(session)
                committed = prof_repo.mark_job_succeeded(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    expected_fencing_token=fencing_token,
                    now=done_at,
                )
                attempt_row = prof_repo.get_attempt_by_id(
                    attempt_id=attempt_id, workspace_id=workspace_id
                )
                if not committed:
                    if attempt_row is not None:
                        attempt_row.status = "failed"
                        attempt_row.error_code = "STALE_FENCING_TOKEN"
                        attempt_row.error_detail = "Worker lost fencing ownership before commit."
                        attempt_row.completed_at = done_at
                    return

                if attempt_row is not None:
                    attempt_row.status = "succeeded"
                    attempt_row.completed_at = done_at

                prof_repo.upsert_profile(
                    DatasetProfileModel(
                        id=str(uuid.uuid4()),
                        workspace_id=workspace_id,
                        project_id=project_id,
                        dataset_id=dataset_id,
                        dataset_version_id=version_id,
                        job_id=job_id,
                        profile_artifact_id=None,
                        row_count=computed.row_count,
                        column_count=computed.column_count,
                        exact_duplicate_rows=computed.exact_duplicate_rows,
                        duplicate_row_rate=computed.duplicate_row_rate,
                        rows_with_missing_count=computed.rows_with_missing_count,
                        total_missing_cells=computed.total_missing_cells,
                        constant_column_count=computed.constant_column_count,
                        empty_column_count=computed.empty_column_count,
                        potential_pii_column_count=computed.potential_pii_column_count,
                        quality_status=computed.quality_status.value,
                        profile_json=profile_json,
                        quality_json=quality_json,
                        computed_at=done_at,
                        created_at=done_at,
                    )
                )
            _logger.info(
                "profile_job_succeeded",
                job_id=job_id,
                workspace_id=workspace_id,
                dataset_version_id=version_id,
                quality_status=computed.quality_status.value,
            )

    def get_job(self, current_user: AuthenticatedUser, *, job_id: str) -> JobRead:
        """Load a durable job strictly within the caller's owned active workspace."""
        jid = _validate_uuid(job_id, "job_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(session, current_user, Permission.JOB_READ)
            job = ProfilingRepository(session).get_job_by_id_and_workspace(
                job_id=jid, workspace_id=workspace.id
            )
            if job is None:
                raise ResourceNotFoundError("Job was not found.")
            return _to_job_read(job)

    def list_job_attempts(
        self, current_user: AuthenticatedUser, *, job_id: str
    ) -> JobAttemptsResponse:
        """List execution attempts for an owned durable job."""
        jid = _validate_uuid(job_id, "job_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(session, current_user, Permission.JOB_READ)
            repo = ProfilingRepository(session)
            job = repo.get_job_by_id_and_workspace(job_id=jid, workspace_id=workspace.id)
            if job is None:
                raise ResourceNotFoundError("Job was not found.")
            attempts = repo.list_attempts_for_job(job_id=jid, workspace_id=workspace.id)
            return JobAttemptsResponse(
                job_id=jid,
                items=[_to_attempt_read(a) for a in attempts],
            )

    def get_version_schema(
        self, current_user: AuthenticatedUser, *, version_id: str
    ) -> DatasetVersionSchemaResponse:
        """Return version schema enriched with ambiguity/PII flags when already profiled."""
        vid = _validate_uuid(version_id, "version_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            version = StorageMetadataRepository(session).get_dataset_version_by_id_and_scope(
                version_id=vid, workspace_id=workspace.id
            )
            if version is None:
                raise ResourceNotFoundError("Dataset version was not found.")

            raw_cols = [
                ColumnSchemaRead.model_validate(item) for item in json.loads(version.schema_json)
            ]
            profile_model = ProfilingRepository(session).get_profile_by_version_and_workspace(
                dataset_version_id=vid, workspace_id=workspace.id
            )
            prof_cols_by_name: dict[str, ColumnProfileRead] = {}
            if profile_model is not None:
                prof = _to_profile_read(profile_model)
                prof_cols_by_name = {c.name: c for c in prof.columns}

            schema_cols = [
                SchemaColumnDetailRead(
                    name=col.name,
                    dtype=col.dtype,
                    nullable=col.nullable,
                    logical_type=(
                        prof_cols_by_name[col.name].logical_type
                        if col.name in prof_cols_by_name
                        else None
                    ),
                    type_ambiguity_flag=(
                        prof_cols_by_name[col.name].type_ambiguity_flag
                        if col.name in prof_cols_by_name
                        else None
                    ),
                    potential_pii=(
                        prof_cols_by_name[col.name].potential_pii
                        if col.name in prof_cols_by_name
                        else None
                    ),
                )
                for col in raw_cols
            ]
            return DatasetVersionSchemaResponse(
                dataset_version_id=version.id,
                dataset_id=version.dataset_id,
                version_number=version.version_number,
                row_count=version.row_count,
                column_count=version.column_count,
                profiled=profile_model is not None,
                columns=schema_cols,
            )

    def get_dataset_profile(
        self, current_user: AuthenticatedUser, *, version_id: str
    ) -> DatasetProfileRead:
        """Retrieve committed profile results strictly within workspace ownership."""
        vid = _validate_uuid(version_id, "version_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            version = StorageMetadataRepository(session).get_dataset_version_by_id_and_scope(
                version_id=vid, workspace_id=workspace.id
            )
            if version is None:
                raise ResourceNotFoundError("Dataset version was not found.")
            profile = ProfilingRepository(session).get_profile_by_version_and_workspace(
                dataset_version_id=vid, workspace_id=workspace.id
            )
            if profile is None:
                raise ResourceNotFoundError(
                    "Dataset version has not been profiled yet; enqueue a profile job first."
                )
            return _to_profile_read(profile)

    def get_dataset_quality(
        self, current_user: AuthenticatedUser, *, version_id: str
    ) -> DatasetQualityReportRead:
        """Retrieve consolidated quality flags strictly within workspace ownership."""
        vid = _validate_uuid(version_id, "version_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            version = StorageMetadataRepository(session).get_dataset_version_by_id_and_scope(
                version_id=vid, workspace_id=workspace.id
            )
            if version is None:
                raise ResourceNotFoundError("Dataset version was not found.")
            profile = ProfilingRepository(session).get_profile_by_version_and_workspace(
                dataset_version_id=vid, workspace_id=workspace.id
            )
            if profile is None:
                raise ResourceNotFoundError(
                    "Dataset version has not been profiled yet; enqueue a profile job first."
                )
            return _to_quality_read(profile)

    def preview_dataset_version(
        self,
        current_user: AuthenticatedUser,
        *,
        version_id: str,
        cursor: str | None = None,
        limit: int = PREVIEW_DEFAULT_LIMIT,
    ) -> DatasetVersionPreviewResponse:
        """Return bounded, read-only row preview for an owned immutable dataset version."""
        vid = _validate_uuid(version_id, "version_id")
        if limit < 1 or limit > PREVIEW_MAX_LIMIT:
            raise ValidationAppError(f"Preview limit must be between 1 and {PREVIEW_MAX_LIMIT}.")
        offset = decode_preview_cursor(cursor) if cursor is not None else 0

        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            storage_repo = StorageMetadataRepository(session)
            version = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=vid, workspace_id=workspace.id
            )
            if version is None:
                raise ResourceNotFoundError("Dataset version was not found.")
            parent_ds = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=version.dataset_id, workspace_id=workspace.id
            )
            if parent_ds is None or parent_ds.status != "active":
                raise WorkflowStateConflictError("Dataset is not active and cannot be previewed.")

            artifact = storage_repo.get_artifact_by_id_and_scope(
                artifact_id=version.artifact_id,
                workspace_id=workspace.id,
                project_id=version.project_id,
            )
            if artifact is None or artifact.lifecycle_state != "available":
                raise ArtifactIntegrityError("Dataset version artifact is unavailable for preview.")

            schema_cols = [
                ColumnSchemaRead.model_validate(item) for item in json.loads(version.schema_json)
            ]
            nullable_by_name = {c.name: c.nullable for c in schema_cols}

            profile_model = ProfilingRepository(session).get_profile_by_version_and_workspace(
                dataset_version_id=vid, workspace_id=workspace.id
            )
            prof_cols_by_name: dict[str, ColumnProfileRead] = {}
            if profile_model is not None:
                prof = _to_profile_read(profile_model)
                prof_cols_by_name = {c.name: c for c in prof.columns}

            scope = StorageScope(
                workspace_id=workspace.id,
                project_id=version.project_id,
                dataset_id=version.dataset_id,
            )
            dataset_id = version.dataset_id
            version_number = version.version_number
            storage_key = artifact.storage_key
            expected_sha256 = artifact.sha256
            expected_size_bytes = artifact.size_bytes

        try:
            verification = self._adapter.verify_hash(
                scope=scope,
                storage_key=storage_key,
                expected_sha256=expected_sha256,
                expected_size_bytes=expected_size_bytes,
            )
        except (StorageError, OSError, ValueError) as exc:
            _logger.warning(
                "dataset_preview_artifact_unavailable",
                dataset_version_id=vid,
                workspace_id=scope.workspace_id,
                error_category=type(exc).__name__,
            )
            raise ArtifactIntegrityError(
                "Dataset version artifact could not be read or verified."
            ) from exc

        if not verification.verified:
            _logger.warning(
                "dataset_preview_integrity_mismatch",
                dataset_version_id=vid,
                workspace_id=scope.workspace_id,
            )
            raise ArtifactIntegrityError("Dataset version artifact failed integrity verification.")

        try:
            preview = self._adapter.inspect_finalized_file(
                scope=scope,
                storage_key=storage_key,
                inspector=lambda p: preview_parquet_file(p, offset=offset, limit=limit),
            )
        except ValidationAppError:
            raise
        except (StorageError, duckdb.Error, OSError, ValueError, RuntimeError) as exc:
            _logger.warning(
                "dataset_preview_read_failed",
                dataset_version_id=vid,
                workspace_id=scope.workspace_id,
                error_category=type(exc).__name__,
            )
            raise ArtifactIntegrityError(
                "Dataset version Parquet artifact is unreadable or corrupted."
            ) from exc

        preview_columns = [
            PreviewColumnRead(
                name=col.name,
                dtype=col.dtype,
                nullable=nullable_by_name.get(col.name, True),
                logical_type=(
                    prof_cols_by_name[col.name].logical_type
                    if col.name in prof_cols_by_name
                    else None
                ),
                potential_pii=(
                    prof_cols_by_name[col.name].potential_pii
                    if col.name in prof_cols_by_name
                    else None
                ),
            )
            for col in preview.columns
        ]

        next_cursor = (
            encode_preview_cursor(preview.offset + preview.returned_rows)
            if preview.has_more
            else None
        )
        previous_cursor = (
            encode_preview_cursor(max(0, preview.offset - preview.limit))
            if preview.offset > 0 and preview.total_rows > 0
            else None
        )

        # Never log raw cell values; log strictly bounded pagination telemetry.
        _logger.info(
            "dataset_preview_served",
            workspace_id=scope.workspace_id,
            dataset_version_id=vid,
            offset=preview.offset,
            limit=preview.limit,
            returned_rows=preview.returned_rows,
            total_rows=preview.total_rows,
            truncated_cells_count=preview.truncated_cells_count,
        )
        return DatasetVersionPreviewResponse(
            dataset_version_id=vid,
            dataset_id=dataset_id,
            version_number=version_number,
            columns=preview_columns,
            items=preview.items,
            offset=preview.offset,
            limit=preview.limit,
            returned_rows=preview.returned_rows,
            total_rows=preview.total_rows,
            cursor=next_cursor,
            previous_cursor=previous_cursor,
            has_more=preview.has_more,
            truncated_cells_count=preview.truncated_cells_count,
            sensitivity_disclaimer=SENSITIVITY_DISCLAIMER,
        )
