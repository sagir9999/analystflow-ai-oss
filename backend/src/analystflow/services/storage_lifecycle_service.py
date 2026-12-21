"""Durable storage metadata, cross-process quota, and crash-recovery lifecycle service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import BinaryIO

from sqlalchemy.orm import Session, sessionmaker

from analystflow.core.errors import (
    AuthorizationDeniedError,
    ResourceNotFoundError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.domain.storage_metadata import (
    ArtifactLifecycleState,
    ArtifactOwnerType,
    ArtifactRead,
    ArtifactReferenceRead,
    CreationIntentPool,
    CreationIntentRead,
    CreationIntentState,
    CrossProcessQuotaSnapshot,
    DatasetRead,
    DatasetSourceFormat,
    DatasetStatus,
    DatasetVersionRead,
    ReconciliationReport,
    WorksheetSelectionRead,
)
from analystflow.infrastructure.database.session import immediate_write_session_scope, session_scope
from analystflow.repositories.storage_metadata_repository import StorageMetadataRepository
from analystflow.repositories.storage_models import (
    ArtifactModel,
    ArtifactReferenceModel,
    CreationIntentModel,
    DatasetModel,
    DatasetVersionModel,
    WorksheetSelectionModel,
)
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.repositories.workspace_project_repository import (
    ProjectRepository,
    WorkspaceRepository,
)
from analystflow.services.authorization import require_authorized
from analystflow.storage.contracts import (
    ArtifactCategory,
    EmptyObjectPolicy,
    FinalizedStorageReference,
    IntegrityVerificationResult,
    StagingReference,
    StorageQuotaConfig,
    StorageScope,
)
from analystflow.storage.errors import (
    StorageCleanupError,
    StorageError,
    StorageQuotaExceededError,
)
from analystflow.storage.keys import (
    parse_and_validate_storage_key,
    sanitize_display_filename,
)
from analystflow.storage.local_adapter import LocalFilesystemStorageAdapter

_logger = get_logger("analystflow.services.storage_lifecycle")
_DEFAULT_LEASE_TTL_SECONDS = 300


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _validate_uuid(raw_id: str, label: str) -> str:
    try:
        parsed = uuid.UUID(raw_id)
    except ValueError as exc:
        raise ValidationAppError(f"Invalid {label} UUID identifier.") from exc
    normalized = str(parsed)
    if normalized != raw_id:
        raise ValidationAppError(f"Invalid {label} UUID identifier.")
    return normalized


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


def _to_intent_read(model: CreationIntentModel) -> CreationIntentRead:
    return CreationIntentRead(
        id=model.id,
        workspace_id=model.workspace_id,
        project_id=model.project_id,
        actor_user_id=model.actor_user_id,
        target_storage_key=model.target_storage_key,
        category=ArtifactCategory(model.category),
        staging_id=model.staging_id,
        reserved_bytes=model.reserved_bytes,
        actual_bytes=model.actual_bytes,
        expected_sha256=model.expected_sha256,
        actual_sha256=model.actual_sha256,
        pool=CreationIntentPool(model.pool),
        state=CreationIntentState(model.state),
        lease_expires_at=model.lease_expires_at,
        error_code=model.error_code,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_artifact_read(model: ArtifactModel) -> ArtifactRead:
    return ArtifactRead(
        id=model.id,
        workspace_id=model.workspace_id,
        project_id=model.project_id,
        created_by_user_id=model.created_by_user_id,
        storage_key=model.storage_key,
        category=ArtifactCategory(model.category),
        display_filename=model.display_filename,
        content_type=model.content_type,
        size_bytes=model.size_bytes,
        sha256=model.sha256,
        lifecycle_state=ArtifactLifecycleState(model.lifecycle_state),
        created_at=model.created_at,
        available_at=model.available_at,
    )


def _to_dataset_read(model: DatasetModel) -> DatasetRead:
    return DatasetRead(
        id=model.id,
        workspace_id=model.workspace_id,
        project_id=model.project_id,
        original_artifact_id=model.original_artifact_id,
        source_format=DatasetSourceFormat(model.source_format),
        original_filename=model.original_filename,
        status=DatasetStatus(model.status),
        active_version_id=model.active_version_id,
        row_version=model.row_version,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_worksheet_read(model: WorksheetSelectionModel) -> WorksheetSelectionRead:
    return WorksheetSelectionRead(
        id=model.id,
        dataset_id=model.dataset_id,
        workspace_id=model.workspace_id,
        project_id=model.project_id,
        sheet_name=model.sheet_name,
        sheet_index=model.sheet_index,
        header_row_index=model.header_row_index,
        parser_summary_json=model.parser_summary_json,
        created_at=model.created_at,
    )


def _to_version_read(model: DatasetVersionModel) -> DatasetVersionRead:
    return DatasetVersionRead(
        id=model.id,
        dataset_id=model.dataset_id,
        workspace_id=model.workspace_id,
        project_id=model.project_id,
        version_number=model.version_number,
        parent_version_id=model.parent_version_id,
        worksheet_selection_id=model.worksheet_selection_id,
        artifact_id=model.artifact_id,
        columns_schema_json=model.schema_json,
        row_count=model.row_count,
        column_count=model.column_count,
        is_restoration=model.is_restoration,
        created_at=model.created_at,
    )


def _scope_for_intent(intent: CreationIntentModel) -> StorageScope:
    parsed = parse_and_validate_storage_key(intent.target_storage_key)
    return StorageScope(
        workspace_id=intent.workspace_id,
        project_id=intent.project_id,
        dataset_id=parsed.dataset_id,
    )


def _assert_db_quota_headroom(
    *,
    repo: StorageMetadataRepository,
    quota: StorageQuotaConfig,
    workspace_id: str,
    project_id: str,
    pool: CreationIntentPool,
    additional_bytes: int,
    category: ArtifactCategory | None = None,
) -> CrossProcessQuotaSnapshot:
    if additional_bytes < 0:
        raise ValidationAppError("Reserved byte count cannot be negative.")
    if category == ArtifactCategory.ORIGINAL_DATASET and additional_bytes > quota.max_upload_bytes:
        raise StorageQuotaExceededError("Requested object exceeds max upload size limit.")

    committed_proj = repo.sum_committed_project_bytes(
        workspace_id=workspace_id, project_id=project_id
    )
    reserved_proj = repo.sum_reserved_project_bytes(
        workspace_id=workspace_id, project_id=project_id
    )
    committed_rt = repo.sum_committed_runtime_bytes()
    reserved_rt = repo.sum_reserved_runtime_bytes()
    active_temp = repo.sum_active_temp_reserved_bytes()

    if pool == CreationIntentPool.TEMP:
        if active_temp + additional_bytes > quota.temporary_storage_budget_bytes:
            raise StorageQuotaExceededError(
                "Cross-process temporary storage budget would be exceeded."
            )
    elif committed_proj + reserved_proj + additional_bytes > quota.project_storage_quota_bytes:
        raise StorageQuotaExceededError("Cross-process project storage quota would be exceeded.")

    projected_rt = committed_rt + reserved_rt + additional_bytes
    if projected_rt > quota.runtime_hard_quota_bytes:
        raise StorageQuotaExceededError(
            "Cross-process runtime hard storage quota would be exceeded."
        )

    soft_warn = projected_rt >= quota.runtime_soft_quota_bytes
    if soft_warn:
        _logger.warning(
            "storage_soft_quota_reached",
            workspace_id=workspace_id,
            project_id=project_id,
            projected_runtime_bytes=projected_rt,
        )

    return CrossProcessQuotaSnapshot(
        workspace_id=workspace_id,
        project_id=project_id,
        committed_project_bytes=committed_proj,
        reserved_project_bytes=reserved_proj,
        committed_runtime_bytes=committed_rt,
        reserved_runtime_bytes=reserved_rt,
        active_temp_reserved_bytes=active_temp,
        soft_quota_warning=soft_warn,
    )


class StorageLifecycleService:
    """Coordinates write-ahead DB intents, immutable physical storage, and crash recovery."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        adapter: LocalFilesystemStorageAdapter,
        lease_ttl_seconds: int = _DEFAULT_LEASE_TTL_SECONDS,
    ) -> None:
        if lease_ttl_seconds <= 0:
            raise ValueError("lease_ttl_seconds must be positive.")
        self._session_factory = session_factory
        self._adapter = adapter
        self._lease_ttl_seconds = lease_ttl_seconds

    def get_cross_process_quota_snapshot(
        self, current_user: AuthenticatedUser, *, project_id: str
    ) -> CrossProcessQuotaSnapshot:
        """Read durable committed and reserved byte totals for an owned project."""
        pid = _validate_uuid(project_id, "project_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_READ
            )
            project = ProjectRepository(session).get_by_id_and_workspace(
                project_id=pid, workspace_id=workspace.id
            )
            if project is None:
                raise ResourceNotFoundError("Project was not found.")
            repo = StorageMetadataRepository(session)
            quota = self._adapter.quota_config
            return _assert_db_quota_headroom(
                repo=repo,
                quota=quota,
                workspace_id=workspace.id,
                project_id=project.id,
                pool=CreationIntentPool.PERMANENT,
                additional_bytes=0,
            )

    def reserve_creation_intent(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str,
        category: ArtifactCategory,
        reserved_bytes: int,
        pool: CreationIntentPool = CreationIntentPool.PERMANENT,
        dataset_id: str | None = None,
        artifact_id: str | None = None,
        expected_sha256: str | None = None,
        lease_ttl_seconds: int | None = None,
    ) -> CreationIntentRead:
        """Atomically verify cross-process DB quotas and persist a RESERVED creation intent."""
        pid = _validate_uuid(project_id, "project_id")
        ds_id = _validate_uuid(dataset_id, "dataset_id") if dataset_id is not None else None
        art_id = _validate_uuid(artifact_id, "artifact_id") if artifact_id is not None else None
        ttl = lease_ttl_seconds if lease_ttl_seconds is not None else self._lease_ttl_seconds
        if ttl <= 0:
            raise ValidationAppError("lease_ttl_seconds must be positive.")

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_WRITE
            )
            repo = StorageMetadataRepository(session)
            project = repo.lock_project_row(project_id=pid, workspace_id=workspace.id)
            if project is None:
                raise ResourceNotFoundError("Project was not found.")

            scope = StorageScope(
                workspace_id=workspace.id,
                project_id=project.id,
                dataset_id=ds_id,
            )
            # Check physical disk headroom + host quota view before committing a lease.
            self._adapter.get_usage_snapshot(scope=scope)
            _assert_db_quota_headroom(
                repo=repo,
                quota=self._adapter.quota_config,
                workspace_id=workspace.id,
                project_id=project.id,
                pool=pool,
                additional_bytes=reserved_bytes,
                category=category,
            )

            from analystflow.storage.keys import generate_storage_key

            target_key = generate_storage_key(
                scope=scope,
                category=category,
                artifact_id=art_id,
            )
            now = _utc_now()
            model = CreationIntentModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace.id,
                project_id=project.id,
                actor_user_id=current_user.user_id,
                target_storage_key=target_key.raw_key,
                category=category.value,
                staging_id=None,
                reserved_bytes=reserved_bytes,
                actual_bytes=None,
                expected_sha256=expected_sha256,
                actual_sha256=None,
                pool=pool.value,
                state=CreationIntentState.RESERVED.value,
                lease_expires_at=now + timedelta(seconds=ttl),
                error_code=None,
                created_at=now,
                updated_at=now,
            )
            repo.add_creation_intent(model)
            return _to_intent_read(model)

    def stage_intent_stream(
        self,
        current_user: AuthenticatedUser,
        *,
        intent_id: str,
        stream: BinaryIO,
        display_filename: str | None = None,
        content_type: str | None = None,
        max_object_bytes: int | None = None,
        empty_policy: EmptyObjectPolicy = EmptyObjectPolicy.REJECT,
    ) -> StagingReference:
        """Stream bytes to physical staging under an active RESERVED intent."""
        iid = _validate_uuid(intent_id, "intent_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_WRITE
            )
            repo = StorageMetadataRepository(session)
            intent = repo.get_intent_by_id_and_scope(intent_id=iid, workspace_id=workspace.id)
            if intent is None:
                raise ResourceNotFoundError("Creation intent was not found.")
            if intent.state != CreationIntentState.RESERVED.value:
                raise WorkflowStateConflictError(
                    "Creation intent must be in reserved state before staging."
                )
            scope = _scope_for_intent(intent)
            parsed_key = parse_and_validate_storage_key(intent.target_storage_key)
            category = ArtifactCategory(intent.category)
            reserved_bytes = intent.reserved_bytes
            pool = CreationIntentPool(intent.pool)

        try:
            staging_ref = self._adapter.stage_stream(
                scope=scope,
                category=category,
                stream=stream,
                display_filename=display_filename,
                content_type=content_type,
                declared_size_bytes=None,
                max_object_bytes=max_object_bytes,
                empty_policy=empty_policy,
                artifact_id=parsed_key.artifact_id,
            )
        except StorageError as exc:
            self._mark_intent_aborted(iid, workspace.id, exc.code)
            raise

        # If streamed bytes exceeded initial reservation, verify DB quota delta atomically.
        try:
            with immediate_write_session_scope(self._session_factory) as session:
                repo = StorageMetadataRepository(session)
                intent = repo.get_intent_by_id_and_scope(intent_id=iid, workspace_id=workspace.id)
                if intent is None or intent.state != CreationIntentState.RESERVED.value:
                    raise WorkflowStateConflictError(
                        "Creation intent state changed concurrently while staging."
                    )
                if staging_ref.actual_bytes > reserved_bytes:
                    delta = staging_ref.actual_bytes - reserved_bytes
                    _assert_db_quota_headroom(
                        repo=repo,
                        quota=self._adapter.quota_config,
                        workspace_id=intent.workspace_id,
                        project_id=intent.project_id,
                        pool=pool,
                        additional_bytes=delta,
                        category=category,
                    )
                    intent.reserved_bytes = staging_ref.actual_bytes
                intent.staging_id = staging_ref.staging_id
                intent.actual_bytes = staging_ref.actual_bytes
                intent.actual_sha256 = staging_ref.sha256
                intent.state = CreationIntentState.STAGING.value
                intent.updated_at = _utc_now()
        except Exception as exc:
            self._adapter.cleanup_staging(scope=scope, staging_ref=staging_ref)
            error_code = exc.code if isinstance(exc, StorageError) else "STAGING_UPDATE_FAILED"
            self._mark_intent_aborted(iid, workspace.id, error_code)
            raise

        return staging_ref

    def verify_intent_staging(
        self,
        current_user: AuthenticatedUser,
        *,
        intent_id: str,
        staging_ref: StagingReference,
    ) -> IntegrityVerificationResult:
        """Verify staged object size and SHA-256 digest and record VERIFIED intent state."""
        iid = _validate_uuid(intent_id, "intent_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_WRITE
            )
            intent = StorageMetadataRepository(session).get_intent_by_id_and_scope(
                intent_id=iid, workspace_id=workspace.id
            )
            if intent is None:
                raise ResourceNotFoundError("Creation intent was not found.")
            if intent.state != CreationIntentState.STAGING.value:
                raise WorkflowStateConflictError(
                    "Creation intent must be in staging state before verification."
                )
            scope = _scope_for_intent(intent)
            expected_sha = intent.expected_sha256
            expected_size = intent.actual_bytes

        try:
            verification = self._adapter.verify_staged(
                scope=scope,
                staging_ref=staging_ref,
                expected_sha256=expected_sha,
                expected_size_bytes=expected_size,
            )
        except StorageError as exc:
            self._adapter.cleanup_staging(scope=scope, staging_ref=staging_ref)
            self._mark_intent_aborted(iid, workspace.id, exc.code)
            raise

        with immediate_write_session_scope(self._session_factory) as session:
            intent = StorageMetadataRepository(session).get_intent_by_id_and_scope(
                intent_id=iid, workspace_id=workspace.id
            )
            if intent is None or intent.state != CreationIntentState.STAGING.value:
                raise WorkflowStateConflictError(
                    "Creation intent changed concurrently during verification."
                )
            intent.state = CreationIntentState.VERIFIED.value
            intent.actual_sha256 = verification.actual_sha256
            intent.actual_bytes = verification.actual_size_bytes
            intent.updated_at = _utc_now()
        return verification

    def finalize_intent_physical(
        self,
        current_user: AuthenticatedUser,
        *,
        intent_id: str,
        staging_ref: StagingReference,
    ) -> FinalizedStorageReference:
        """Publish verified staging file to FINALIZED physical path (not yet AVAILABLE)."""
        iid = _validate_uuid(intent_id, "intent_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_WRITE
            )
            intent = StorageMetadataRepository(session).get_intent_by_id_and_scope(
                intent_id=iid, workspace_id=workspace.id
            )
            if intent is None:
                raise ResourceNotFoundError("Creation intent was not found.")
            if intent.state not in (
                CreationIntentState.STAGING.value,
                CreationIntentState.VERIFIED.value,
            ):
                raise WorkflowStateConflictError(
                    "Creation intent must be staging or verified prior to finalization."
                )
            scope = _scope_for_intent(intent)
            expected_sha = intent.expected_sha256
            expected_size = intent.actual_bytes

        try:
            finalized = self._adapter.finalize_staged(
                scope=scope,
                staging_ref=staging_ref,
                expected_sha256=expected_sha,
                expected_size_bytes=expected_size,
            )
        except StorageError as exc:
            self._adapter.cleanup_staging(scope=scope, staging_ref=staging_ref)
            self._mark_intent_aborted(iid, workspace.id, exc.code)
            raise

        with immediate_write_session_scope(self._session_factory) as session:
            intent = StorageMetadataRepository(session).get_intent_by_id_and_scope(
                intent_id=iid, workspace_id=workspace.id
            )
            if intent is None or intent.state not in (
                CreationIntentState.STAGING.value,
                CreationIntentState.VERIFIED.value,
            ):
                raise WorkflowStateConflictError(
                    "Creation intent changed concurrently during finalization."
                )
            intent.state = CreationIntentState.FINALIZED.value
            intent.actual_bytes = finalized.size_bytes
            intent.actual_sha256 = finalized.sha256
            intent.updated_at = _utc_now()
        return finalized

    def commit_intent_available(
        self,
        current_user: AuthenticatedUser,
        *,
        intent_id: str,
        owner_type: ArtifactOwnerType,
        owner_entity_id: str,
        display_filename: str | None = None,
        content_type: str | None = None,
    ) -> ArtifactRead:
        """Commit durable artifact metadata and references, transitioning state to AVAILABLE."""
        iid = _validate_uuid(intent_id, "intent_id")
        oid = _validate_uuid(owner_entity_id, "owner_entity_id")
        clean_name = sanitize_display_filename(display_filename)

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_WRITE
            )
            repo = StorageMetadataRepository(session)
            intent = repo.get_intent_by_id_and_scope(intent_id=iid, workspace_id=workspace.id)
            if intent is None:
                raise ResourceNotFoundError("Creation intent was not found.")
            if intent.state != CreationIntentState.FINALIZED.value:
                raise WorkflowStateConflictError(
                    "Artifact cannot become AVAILABLE until physical storage is FINALIZED."
                )
            if intent.actual_bytes is None or intent.actual_sha256 is None:
                raise WorkflowStateConflictError(
                    "Finalized intent lacks size or SHA-256 verification metadata."
                )

            parsed_key = parse_and_validate_storage_key(intent.target_storage_key)
            now = _utc_now()
            artifact = ArtifactModel(
                id=parsed_key.artifact_id,
                workspace_id=intent.workspace_id,
                project_id=intent.project_id,
                created_by_user_id=current_user.user_id,
                storage_key=intent.target_storage_key,
                category=intent.category,
                display_filename=clean_name,
                content_type=content_type,
                size_bytes=intent.actual_bytes,
                sha256=intent.actual_sha256,
                lifecycle_state=ArtifactLifecycleState.AVAILABLE.value,
                created_at=now,
                available_at=now,
            )
            repo.add_artifact(artifact)
            repo.add_artifact_reference(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    artifact_id=artifact.id,
                    workspace_id=intent.workspace_id,
                    project_id=intent.project_id,
                    owner_type=owner_type.value,
                    owner_entity_id=oid,
                    created_at=now,
                )
            )
            intent.state = CreationIntentState.RECONCILED.value
            intent.reserved_bytes = 0
            intent.updated_at = now
            return _to_artifact_read(artifact)

    def persist_original_dataset_metadata(
        self,
        current_user: AuthenticatedUser,
        *,
        intent_id: str,
        dataset_id: str,
        source_format: DatasetSourceFormat,
        original_filename: str,
        content_type: str | None = None,
    ) -> tuple[ArtifactRead, DatasetRead]:
        """Atomically commit immutable V0 original artifact, reference, and dataset metadata."""
        iid = _validate_uuid(intent_id, "intent_id")
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        clean_name = sanitize_display_filename(original_filename)
        if clean_name is None:
            raise ValidationAppError("Original dataset filename cannot be empty.")

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = StorageMetadataRepository(session)
            intent = repo.get_intent_by_id_and_scope(intent_id=iid, workspace_id=workspace.id)
            if intent is None:
                raise ResourceNotFoundError("Creation intent was not found.")
            if intent.state != CreationIntentState.FINALIZED.value:
                raise WorkflowStateConflictError(
                    "Dataset V0 intent must be finalized before metadata commit."
                )
            if intent.category != ArtifactCategory.ORIGINAL_DATASET.value:
                raise ValidationAppError("Original dataset metadata requires ORIGINAL_DATASET key.")
            if intent.actual_bytes is None or intent.actual_sha256 is None:
                raise WorkflowStateConflictError(
                    "Finalized intent lacks size or SHA-256 verification metadata."
                )

            parsed_key = parse_and_validate_storage_key(intent.target_storage_key)
            if parsed_key.dataset_id != ds_id:
                raise ValidationAppError("Storage key dataset scope does not match dataset_id.")

            now = _utc_now()
            artifact = ArtifactModel(
                id=parsed_key.artifact_id,
                workspace_id=intent.workspace_id,
                project_id=intent.project_id,
                created_by_user_id=current_user.user_id,
                storage_key=intent.target_storage_key,
                category=intent.category,
                display_filename=clean_name,
                content_type=content_type,
                size_bytes=intent.actual_bytes,
                sha256=intent.actual_sha256,
                lifecycle_state=ArtifactLifecycleState.AVAILABLE.value,
                created_at=now,
                available_at=now,
            )
            repo.add_artifact(artifact)
            dataset = DatasetModel(
                id=ds_id,
                workspace_id=intent.workspace_id,
                project_id=intent.project_id,
                original_artifact_id=artifact.id,
                source_format=source_format.value,
                original_filename=clean_name,
                status=DatasetStatus.PENDING.value,
                active_version_id=None,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            repo.add_dataset(dataset)
            repo.add_artifact_reference(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    artifact_id=artifact.id,
                    workspace_id=intent.workspace_id,
                    project_id=intent.project_id,
                    owner_type=ArtifactOwnerType.DATASET_ORIGINAL.value,
                    owner_entity_id=dataset.id,
                    created_at=now,
                )
            )
            intent.state = CreationIntentState.RECONCILED.value
            intent.reserved_bytes = 0
            intent.updated_at = now
            return _to_artifact_read(artifact), _to_dataset_read(dataset)

    def record_worksheet_selection(
        self,
        current_user: AuthenticatedUser,
        *,
        dataset_id: str,
        sheet_name: str,
        sheet_index: int,
        header_row_index: int = 0,
        parser_summary_json: str | None = None,
    ) -> WorksheetSelectionRead:
        """Persist selected XLSX worksheet metadata linking V0 workbook to V1 version."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        clean_sheet = sheet_name.strip()
        if not clean_sheet or len(clean_sheet) > 255:
            raise ValidationAppError("sheet_name must be 1..255 characters.")
        if sheet_index < 0 or header_row_index < 0:
            raise ValidationAppError("Worksheet indices must be non-negative.")

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = StorageMetadataRepository(session)
            dataset = repo.get_dataset_by_id_and_scope(dataset_id=ds_id, workspace_id=workspace.id)
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            if dataset.source_format != DatasetSourceFormat.XLSX.value:
                raise ValidationAppError("Worksheet selection applies only to XLSX datasets.")

            model = WorksheetSelectionModel(
                id=str(uuid.uuid4()),
                dataset_id=dataset.id,
                workspace_id=dataset.workspace_id,
                project_id=dataset.project_id,
                sheet_name=clean_sheet,
                sheet_index=sheet_index,
                header_row_index=header_row_index,
                parser_summary_json=parser_summary_json,
                created_at=_utc_now(),
            )
            repo.add_worksheet_selection(model)
            return _to_worksheet_read(model)

    def commit_dataset_version_metadata(
        self,
        current_user: AuthenticatedUser,
        *,
        intent_id: str,
        dataset_id: str,
        schema_json: str,
        row_count: int,
        column_count: int,
        parent_version_id: str | None = None,
        worksheet_selection_id: str | None = None,
        display_filename: str | None = None,
        content_type: str | None = None,
    ) -> tuple[ArtifactRead, DatasetVersionRead]:
        """Commit an immutable V1+ dataset version artifact while preserving V0 untouched."""
        iid = _validate_uuid(intent_id, "intent_id")
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        parent_id = (
            _validate_uuid(parent_version_id, "parent_version_id")
            if parent_version_id is not None
            else None
        )
        ws_sel_id = (
            _validate_uuid(worksheet_selection_id, "worksheet_selection_id")
            if worksheet_selection_id is not None
            else None
        )
        if row_count < 0 or column_count < 0:
            raise ValidationAppError("Dataset version dimensions must be non-negative.")

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = StorageMetadataRepository(session)
            dataset = repo.get_dataset_by_id_and_scope(dataset_id=ds_id, workspace_id=workspace.id)
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            intent = repo.get_intent_by_id_and_scope(
                intent_id=iid, workspace_id=workspace.id, project_id=dataset.project_id
            )
            if intent is None:
                raise ResourceNotFoundError("Creation intent was not found.")
            if intent.state != CreationIntentState.FINALIZED.value:
                raise WorkflowStateConflictError(
                    "Version intent must be finalized before DB version commit."
                )
            if intent.category != ArtifactCategory.DATASET_VERSION.value:
                raise ValidationAppError(
                    "Dataset version requires DATASET_VERSION storage category."
                )
            if intent.actual_bytes is None or intent.actual_sha256 is None:
                raise WorkflowStateConflictError("Finalized intent lacks verification metadata.")
            parsed_key = parse_and_validate_storage_key(intent.target_storage_key)
            if parsed_key.dataset_id != dataset.id:
                raise ValidationAppError("Storage key dataset scope does not match dataset.")
            if parent_id is not None and (
                repo.get_dataset_version_by_id_and_scope(
                    version_id=parent_id, workspace_id=workspace.id, dataset_id=dataset.id
                )
                is None
            ):
                raise ResourceNotFoundError("Parent dataset version was not found.")
            if ws_sel_id is not None and (
                repo.get_worksheet_selection_by_id_and_scope(
                    selection_id=ws_sel_id, workspace_id=workspace.id, dataset_id=dataset.id
                )
                is None
            ):
                raise ResourceNotFoundError("Worksheet selection was not found.")

            next_num = repo.get_max_dataset_version_number(dataset_id=dataset.id) + 1
            now = _utc_now()
            artifact = ArtifactModel(
                id=parsed_key.artifact_id,
                workspace_id=dataset.workspace_id,
                project_id=dataset.project_id,
                created_by_user_id=current_user.user_id,
                storage_key=intent.target_storage_key,
                category=intent.category,
                display_filename=sanitize_display_filename(display_filename),
                content_type=content_type,
                size_bytes=intent.actual_bytes,
                sha256=intent.actual_sha256,
                lifecycle_state=ArtifactLifecycleState.AVAILABLE.value,
                created_at=now,
                available_at=now,
            )
            repo.add_artifact(artifact)
            version_id = str(uuid.uuid4())
            version = DatasetVersionModel(
                id=version_id,
                dataset_id=dataset.id,
                workspace_id=dataset.workspace_id,
                project_id=dataset.project_id,
                version_number=next_num,
                parent_version_id=parent_id,
                worksheet_selection_id=ws_sel_id,
                artifact_id=artifact.id,
                schema_json=schema_json,
                row_count=row_count,
                column_count=column_count,
                is_restoration=False,
                created_at=now,
            )
            repo.add_dataset_version(version)
            repo.add_artifact_reference(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    artifact_id=artifact.id,
                    workspace_id=dataset.workspace_id,
                    project_id=dataset.project_id,
                    owner_type=ArtifactOwnerType.DATASET_VERSION.value,
                    owner_entity_id=version.id,
                    created_at=now,
                )
            )
            dataset.active_version_id = version.id
            dataset.status = DatasetStatus.ACTIVE.value
            dataset.row_version += 1
            dataset.updated_at = now
            intent.state = CreationIntentState.RECONCILED.value
            intent.reserved_bytes = 0
            intent.updated_at = now
            return _to_artifact_read(artifact), _to_version_read(version)

    def commit_csv_v0_and_v1(
        self,
        current_user: AuthenticatedUser,
        *,
        v0_intent_id: str,
        v1_intent_id: str,
        dataset_id: str,
        original_filename: str,
        content_type: str | None,
        schema_json: str,
        row_count: int,
        column_count: int,
    ) -> tuple[ArtifactRead, DatasetRead, ArtifactRead, DatasetVersionRead]:
        """Atomically commit CSV V0 original, dataset, V1 Parquet artifact, and version."""
        i0 = _validate_uuid(v0_intent_id, "v0_intent_id")
        i1 = _validate_uuid(v1_intent_id, "v1_intent_id")
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        clean_name = sanitize_display_filename(original_filename)
        if clean_name is None:
            raise ValidationAppError("Original dataset filename cannot be empty.")
        if row_count < 0 or column_count < 0:
            raise ValidationAppError("Dataset version dimensions must be non-negative.")

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = StorageMetadataRepository(session)
            intent0 = repo.get_intent_by_id_and_scope(intent_id=i0, workspace_id=workspace.id)
            intent1 = repo.get_intent_by_id_and_scope(intent_id=i1, workspace_id=workspace.id)
            if intent0 is None or intent1 is None:
                raise ResourceNotFoundError("Creation intent was not found.")
            if (
                intent0.state != CreationIntentState.FINALIZED.value
                or intent1.state != CreationIntentState.FINALIZED.value
            ):
                raise WorkflowStateConflictError(
                    "Both V0 and V1 intents must be finalized before atomic CSV commit."
                )
            if (
                intent0.actual_bytes is None
                or intent0.actual_sha256 is None
                or intent1.actual_bytes is None
                or intent1.actual_sha256 is None
            ):
                raise WorkflowStateConflictError("Finalized intents lack verification metadata.")

            key0 = parse_and_validate_storage_key(intent0.target_storage_key)
            key1 = parse_and_validate_storage_key(intent1.target_storage_key)
            if key0.dataset_id != ds_id or key1.dataset_id != ds_id:
                raise ValidationAppError("Storage key dataset scope does not match dataset_id.")

            now = _utc_now()
            v0_art = ArtifactModel(
                id=key0.artifact_id,
                workspace_id=intent0.workspace_id,
                project_id=intent0.project_id,
                created_by_user_id=current_user.user_id,
                storage_key=intent0.target_storage_key,
                category=intent0.category,
                display_filename=clean_name,
                content_type=content_type,
                size_bytes=intent0.actual_bytes,
                sha256=intent0.actual_sha256,
                lifecycle_state=ArtifactLifecycleState.AVAILABLE.value,
                created_at=now,
                available_at=now,
            )
            repo.add_artifact(v0_art)

            v1_art = ArtifactModel(
                id=key1.artifact_id,
                workspace_id=intent1.workspace_id,
                project_id=intent1.project_id,
                created_by_user_id=current_user.user_id,
                storage_key=intent1.target_storage_key,
                category=intent1.category,
                display_filename="v1.parquet",
                content_type="application/vnd.apache.parquet",
                size_bytes=intent1.actual_bytes,
                sha256=intent1.actual_sha256,
                lifecycle_state=ArtifactLifecycleState.AVAILABLE.value,
                created_at=now,
                available_at=now,
            )
            repo.add_artifact(v1_art)

            version_id = str(uuid.uuid4())
            dataset = DatasetModel(
                id=ds_id,
                workspace_id=intent0.workspace_id,
                project_id=intent0.project_id,
                original_artifact_id=v0_art.id,
                source_format=DatasetSourceFormat.CSV.value,
                original_filename=clean_name,
                status=DatasetStatus.ACTIVE.value,
                active_version_id=version_id,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            repo.add_dataset(dataset)

            version = DatasetVersionModel(
                id=version_id,
                dataset_id=dataset.id,
                workspace_id=dataset.workspace_id,
                project_id=dataset.project_id,
                version_number=1,
                parent_version_id=None,
                worksheet_selection_id=None,
                artifact_id=v1_art.id,
                schema_json=schema_json,
                row_count=row_count,
                column_count=column_count,
                is_restoration=False,
                created_at=now,
            )
            repo.add_dataset_version(version)

            repo.add_artifact_reference(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    artifact_id=v0_art.id,
                    workspace_id=dataset.workspace_id,
                    project_id=dataset.project_id,
                    owner_type=ArtifactOwnerType.DATASET_ORIGINAL.value,
                    owner_entity_id=dataset.id,
                    created_at=now,
                )
            )
            repo.add_artifact_reference(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    artifact_id=v1_art.id,
                    workspace_id=dataset.workspace_id,
                    project_id=dataset.project_id,
                    owner_type=ArtifactOwnerType.DATASET_VERSION.value,
                    owner_entity_id=version.id,
                    created_at=now,
                )
            )

            intent0.state = CreationIntentState.RECONCILED.value
            intent0.reserved_bytes = 0
            intent0.updated_at = now
            intent1.state = CreationIntentState.RECONCILED.value
            intent1.reserved_bytes = 0
            intent1.updated_at = now
            return (
                _to_artifact_read(v0_art),
                _to_dataset_read(dataset),
                _to_artifact_read(v1_art),
                _to_version_read(version),
            )

    def commit_xlsx_worksheet_selection_and_version(
        self,
        current_user: AuthenticatedUser,
        *,
        intent_id: str,
        dataset_id: str,
        sheet_name: str,
        sheet_index: int,
        header_row_index: int,
        parser_summary_json: str | None,
        schema_json: str,
        row_count: int,
        column_count: int,
    ) -> tuple[WorksheetSelectionRead, ArtifactRead, DatasetRead, DatasetVersionRead]:
        """Atomically record worksheet selection, V1 Parquet artifact, version, and dataset."""
        iid = _validate_uuid(intent_id, "intent_id")
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        clean_sheet = sheet_name.strip()
        if not clean_sheet or len(clean_sheet) > 255:
            raise ValidationAppError("sheet_name must be 1..255 characters.")
        if sheet_index < 0 or header_row_index < 0:
            raise ValidationAppError("Worksheet indices must be non-negative.")
        if row_count < 0 or column_count < 0:
            raise ValidationAppError("Dataset version dimensions must be non-negative.")

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = StorageMetadataRepository(session)
            dataset = repo.get_dataset_by_id_and_scope(dataset_id=ds_id, workspace_id=workspace.id)
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            if dataset.source_format != DatasetSourceFormat.XLSX.value:
                raise ValidationAppError("Worksheet selection applies only to XLSX datasets.")
            intent = repo.get_intent_by_id_and_scope(
                intent_id=iid, workspace_id=workspace.id, project_id=dataset.project_id
            )
            if intent is None:
                raise ResourceNotFoundError("Creation intent was not found.")
            if intent.state != CreationIntentState.FINALIZED.value:
                raise WorkflowStateConflictError(
                    "Version intent must be finalized before DB version commit."
                )
            if intent.actual_bytes is None or intent.actual_sha256 is None:
                raise WorkflowStateConflictError("Finalized intent lacks verification metadata.")
            parsed_key = parse_and_validate_storage_key(intent.target_storage_key)
            if parsed_key.dataset_id != dataset.id:
                raise ValidationAppError("Storage key dataset scope does not match dataset.")

            now = _utc_now()
            selection = WorksheetSelectionModel(
                id=str(uuid.uuid4()),
                dataset_id=dataset.id,
                workspace_id=dataset.workspace_id,
                project_id=dataset.project_id,
                sheet_name=clean_sheet,
                sheet_index=sheet_index,
                header_row_index=header_row_index,
                parser_summary_json=parser_summary_json,
                created_at=now,
            )
            repo.add_worksheet_selection(selection)

            artifact = ArtifactModel(
                id=parsed_key.artifact_id,
                workspace_id=dataset.workspace_id,
                project_id=dataset.project_id,
                created_by_user_id=current_user.user_id,
                storage_key=intent.target_storage_key,
                category=intent.category,
                display_filename="v1.parquet",
                content_type="application/vnd.apache.parquet",
                size_bytes=intent.actual_bytes,
                sha256=intent.actual_sha256,
                lifecycle_state=ArtifactLifecycleState.AVAILABLE.value,
                created_at=now,
                available_at=now,
            )
            repo.add_artifact(artifact)

            next_num = repo.get_max_dataset_version_number(dataset_id=dataset.id) + 1
            version = DatasetVersionModel(
                id=str(uuid.uuid4()),
                dataset_id=dataset.id,
                workspace_id=dataset.workspace_id,
                project_id=dataset.project_id,
                version_number=next_num,
                parent_version_id=dataset.active_version_id,
                worksheet_selection_id=selection.id,
                artifact_id=artifact.id,
                schema_json=schema_json,
                row_count=row_count,
                column_count=column_count,
                is_restoration=False,
                created_at=now,
            )
            repo.add_dataset_version(version)

            repo.add_artifact_reference(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    artifact_id=artifact.id,
                    workspace_id=dataset.workspace_id,
                    project_id=dataset.project_id,
                    owner_type=ArtifactOwnerType.DATASET_VERSION.value,
                    owner_entity_id=version.id,
                    created_at=now,
                )
            )
            dataset.active_version_id = version.id
            dataset.status = DatasetStatus.ACTIVE.value
            dataset.row_version += 1
            dataset.updated_at = now
            intent.state = CreationIntentState.RECONCILED.value
            intent.reserved_bytes = 0
            intent.updated_at = now
            return (
                _to_worksheet_read(selection),
                _to_artifact_read(artifact),
                _to_dataset_read(dataset),
                _to_version_read(version),
            )

    def restore_dataset_version(
        self,
        current_user: AuthenticatedUser,
        *,
        dataset_id: str,
        target_version_id: str,
    ) -> DatasetVersionRead:
        """Create restoration version pointing to existing immutable bytes without overwrite."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        tv_id = _validate_uuid(target_version_id, "target_version_id")

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = StorageMetadataRepository(session)
            dataset = repo.get_dataset_by_id_and_scope(dataset_id=ds_id, workspace_id=workspace.id)
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            target = repo.get_dataset_version_by_id_and_scope(
                version_id=tv_id, workspace_id=workspace.id, dataset_id=dataset.id
            )
            if target is None:
                raise ResourceNotFoundError("Target dataset version was not found.")

            next_num = repo.get_max_dataset_version_number(dataset_id=dataset.id) + 1
            now = _utc_now()
            restoration = DatasetVersionModel(
                id=str(uuid.uuid4()),
                dataset_id=dataset.id,
                workspace_id=dataset.workspace_id,
                project_id=dataset.project_id,
                version_number=next_num,
                parent_version_id=dataset.active_version_id,
                worksheet_selection_id=target.worksheet_selection_id,
                artifact_id=target.artifact_id,
                schema_json=target.schema_json,
                row_count=target.row_count,
                column_count=target.column_count,
                is_restoration=True,
                created_at=now,
            )
            repo.add_dataset_version(restoration)
            repo.add_artifact_reference(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    artifact_id=target.artifact_id,
                    workspace_id=dataset.workspace_id,
                    project_id=dataset.project_id,
                    owner_type=ArtifactOwnerType.RESTORATION.value,
                    owner_entity_id=restoration.id,
                    created_at=now,
                )
            )
            dataset.active_version_id = restoration.id
            dataset.row_version += 1
            dataset.updated_at = now
            return _to_version_read(restoration)

    def get_dataset(self, current_user: AuthenticatedUser, *, dataset_id: str) -> DatasetRead:
        """Load dataset metadata strictly within the caller's owned active workspace."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            dataset = StorageMetadataRepository(session).get_dataset_by_id_and_scope(
                dataset_id=ds_id, workspace_id=workspace.id
            )
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            return _to_dataset_read(dataset)

    def list_available_artifacts(
        self, current_user: AuthenticatedUser, *, project_id: str
    ) -> list[ArtifactRead]:
        """List committed AVAILABLE artifacts strictly within an owned project."""
        pid = _validate_uuid(project_id, "project_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_READ
            )
            project = ProjectRepository(session).get_by_id_and_workspace(
                project_id=pid, workspace_id=workspace.id
            )
            if project is None:
                raise ResourceNotFoundError("Project was not found.")
            rows = StorageMetadataRepository(session).list_available_artifacts_for_project(
                workspace_id=workspace.id, project_id=project.id
            )
            return [_to_artifact_read(row) for row in rows]

    def list_artifact_references(
        self, current_user: AuthenticatedUser, *, artifact_id: str
    ) -> list[ArtifactReferenceRead]:
        """List active logical owner references for a workspace-owned artifact."""
        aid = _validate_uuid(artifact_id, "artifact_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_READ
            )
            repo = StorageMetadataRepository(session)
            artifact = repo.get_artifact_by_id_and_scope(artifact_id=aid, workspace_id=workspace.id)
            if artifact is None:
                raise ResourceNotFoundError("Artifact was not found.")
            refs = repo.list_artifact_references(artifact_id=aid, workspace_id=workspace.id)
            return [
                ArtifactReferenceRead(
                    id=ref.id,
                    artifact_id=ref.artifact_id,
                    workspace_id=ref.workspace_id,
                    project_id=ref.project_id,
                    owner_type=ArtifactOwnerType(ref.owner_type),
                    owner_entity_id=ref.owner_entity_id,
                    created_at=ref.created_at,
                )
                for ref in refs
            ]

    def reconcile_incomplete_intents(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str | None = None,
        include_unexpired: bool = False,
    ) -> ReconciliationReport:
        """Recover stale or crashed intents cleanly without harming committed artifacts."""
        pid = _validate_uuid(project_id, "project_id") if project_id is not None else None
        cutoff = None if include_unexpired else _utc_now()

        inspected = 0
        aborted_staging = 0
        cleaned_orphans = 0
        reconciled_committed = 0
        preserved_refs = 0
        errors: list[str] = []

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_WRITE
            )
            if pid is not None and (
                ProjectRepository(session).get_by_id_and_workspace(
                    project_id=pid, workspace_id=workspace.id
                )
                is None
            ):
                raise ResourceNotFoundError("Project was not found.")

            repo = StorageMetadataRepository(session)
            intents = repo.list_incomplete_intents_for_workspace(
                workspace_id=workspace.id,
                project_id=pid,
                cutoff_utc=cutoff,
            )

            now = _utc_now()
            for intent in intents:
                inspected += 1
                scope = _scope_for_intent(intent)
                existing_artifact = repo.get_artifact_by_storage_key(
                    storage_key=intent.target_storage_key
                )
                if existing_artifact is not None:
                    # DB commit already succeeded earlier; reconcile intent without touching bytes.
                    intent.state = CreationIntentState.RECONCILED.value
                    intent.reserved_bytes = 0
                    intent.updated_at = now
                    reconciled_committed += 1
                    preserved_refs += max(
                        1,
                        repo.count_artifact_references_any_scope(artifact_id=existing_artifact.id),
                    )
                    continue

                if intent.staging_id is not None:
                    try:
                        self._adapter.cleanup_staging_by_id(
                            scope=scope, staging_id=intent.staging_id
                        )
                    except StorageError as exc:
                        errors.append(exc.code)

                if intent.state == CreationIntentState.FINALIZED.value:
                    # Finalized physical file with zero DB artifact rows: safe orphan removal.
                    try:
                        removed = self._adapter.unlink_verified_unreferenced_finalized(
                            scope=scope, storage_key=intent.target_storage_key
                        )
                        if removed:
                            cleaned_orphans += 1
                    except StorageError as exc:
                        errors.append(exc.code)
                    intent.state = CreationIntentState.ORPHANED.value
                    intent.reserved_bytes = 0
                    intent.error_code = intent.error_code or "ORPHANED_AFTER_INTERRUPTION"
                    intent.updated_at = now
                else:
                    intent.state = CreationIntentState.ABORTED.value
                    intent.reserved_bytes = 0
                    intent.error_code = intent.error_code or "INTERRUPTED_BEFORE_FINALIZATION"
                    intent.updated_at = now
                    aborted_staging += 1

        return ReconciliationReport(
            inspected_intents=inspected,
            aborted_staging_intents=aborted_staging,
            cleaned_orphaned_finalized_files=cleaned_orphans,
            reconciled_already_committed_intents=reconciled_committed,
            preserved_referenced_artifacts=preserved_refs,
            errors=tuple(errors),
        )

    def delete_artifact_if_unreferenced(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str,
        artifact_id: str,
    ) -> bool:
        """Delete an artifact and physical file ONLY when zero references exist."""
        pid = _validate_uuid(project_id, "project_id")
        aid = _validate_uuid(artifact_id, "artifact_id")

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_DELETE
            )
            repo = StorageMetadataRepository(session)
            artifact = repo.get_artifact_by_id_and_scope(
                artifact_id=aid, workspace_id=workspace.id, project_id=pid
            )
            if artifact is None:
                raise ResourceNotFoundError("Artifact was not found.")
            if artifact.lifecycle_state == ArtifactLifecycleState.DELETED.value:
                return False

            ref_count = repo.count_artifact_references_any_scope(artifact_id=artifact.id)
            ds_ref_count = repo.count_dataset_references_to_artifact(artifact_id=artifact.id)
            if ref_count > 0 or ds_ref_count > 0:
                raise StorageCleanupError(
                    "Cannot delete artifact while active artifact_references remain."
                )

            parsed_key = parse_and_validate_storage_key(artifact.storage_key)
            scope = StorageScope(
                workspace_id=artifact.workspace_id,
                project_id=artifact.project_id,
                dataset_id=parsed_key.dataset_id,
            )
            storage_key_str = artifact.storage_key
            artifact.lifecycle_state = ArtifactLifecycleState.DELETED.value

        return self._adapter.unlink_verified_unreferenced_finalized(
            scope=scope, storage_key=storage_key_str
        )

    def _mark_intent_aborted(self, intent_id: str, workspace_id: str, error_code: str) -> None:
        with immediate_write_session_scope(self._session_factory) as session:
            intent = StorageMetadataRepository(session).get_intent_by_id_and_scope(
                intent_id=intent_id, workspace_id=workspace_id
            )
            if intent is not None and intent.state in (
                CreationIntentState.RESERVED.value,
                CreationIntentState.STAGING.value,
                CreationIntentState.VERIFIED.value,
            ):
                intent.state = CreationIntentState.ABORTED.value
                intent.reserved_bytes = 0
                intent.error_code = error_code[:64]
                intent.updated_at = _utc_now()
