"""Application service orchestrating dataset uploads, validation, worksheets, and V1 ingestion."""

from __future__ import annotations

import base64
import io
import json
import uuid
from datetime import UTC, datetime
from typing import BinaryIO

from sqlalchemy.orm import Session, sessionmaker

from analystflow.core.config import Settings
from analystflow.core.errors import (
    AuthorizationDeniedError,
    DatasetValidationError,
    PayloadTooLargeError,
    ResourceNotFoundError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.dataset_ingestion import (
    ColumnSchemaRead,
    DatasetApiRead,
    DatasetListResponse,
    DatasetVersionApiRead,
    DatasetVersionListResponse,
    WorksheetInfo,
    WorksheetListResponse,
    WorksheetSelectionRequest,
    WorksheetSelectionResultRead,
)
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.domain.storage_metadata import (
    DatasetRead,
    DatasetSourceFormat,
    DatasetVersionRead,
)
from analystflow.infrastructure.database.session import session_scope
from analystflow.repositories.storage_metadata_repository import StorageMetadataRepository
from analystflow.repositories.storage_models import DatasetModel, DatasetVersionModel
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.repositories.workspace_project_repository import (
    ProjectRepository,
    WorkspaceRepository,
)
from analystflow.services.authorization import require_authorized
from analystflow.services.storage_lifecycle_service import StorageLifecycleService
from analystflow.services.tabular_ingestion import (
    parse_xlsx_worksheet_to_parquet,
    validate_and_parse_csv_to_parquet,
    validate_upload_filename_and_media_type,
    validate_xlsx_archive_security,
)
from analystflow.storage import (
    ArtifactCategory,
    EmptyObjectPolicy,
    LocalFilesystemStorageAdapter,
    StagingStreamError,
    StorageQuotaExceededError,
    StorageScope,
)

_logger = get_logger("analystflow.services.dataset_ingestion")


def _validate_uuid(raw_id: str, label: str) -> str:
    try:
        parsed = uuid.UUID(raw_id)
    except ValueError as exc:
        raise ValidationAppError(f"Invalid {label} UUID identifier.") from exc
    if str(parsed) != raw_id:
        raise ValidationAppError(f"Invalid {label} UUID identifier.")
    return raw_id


def _encode_cursor(created_at: datetime, entity_id: str) -> str:
    utc_dt = (
        created_at.astimezone(UTC)
        if created_at.tzinfo is not None
        else created_at.replace(tzinfo=UTC)
    )
    return base64.urlsafe_b64encode(f"{utc_dt.isoformat()}|{entity_id}".encode()).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        decoded = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        ts_part, id_part = decoded.split("|", 1)
        parsed_dt = datetime.fromisoformat(ts_part)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=UTC)
        normalized_id = str(uuid.UUID(id_part))
        return parsed_dt.astimezone(UTC), normalized_id
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationAppError("Invalid pagination cursor.") from exc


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


def _to_dataset_api_read(ds: DatasetRead | DatasetModel) -> DatasetApiRead:
    return DatasetApiRead(
        id=ds.id,
        workspace_id=ds.workspace_id,
        project_id=ds.project_id,
        original_artifact_id=ds.original_artifact_id,
        source_format=DatasetSourceFormat(ds.source_format),
        original_filename=ds.original_filename,
        status=ds.status if isinstance(ds.status, str) else ds.status.value,  # type: ignore[arg-type]
        active_version_id=ds.active_version_id,
        row_version=ds.row_version,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


def _to_version_api_read(ver: DatasetVersionRead | DatasetVersionModel) -> DatasetVersionApiRead:
    raw_cols = json.loads(
        ver.columns_schema_json if isinstance(ver, DatasetVersionRead) else ver.schema_json
    )
    cols = [ColumnSchemaRead.model_validate(c) for c in raw_cols]
    return DatasetVersionApiRead(
        id=ver.id,
        dataset_id=ver.dataset_id,
        workspace_id=ver.workspace_id,
        project_id=ver.project_id,
        version_number=ver.version_number,
        parent_version_id=ver.parent_version_id,
        worksheet_selection_id=ver.worksheet_selection_id,
        artifact_id=ver.artifact_id,
        columns=cols,
        row_count=ver.row_count,
        column_count=ver.column_count,
        is_restoration=ver.is_restoration,
        created_at=ver.created_at,
    )


class DatasetIngestionService:
    """High-level orchestrator for Phase 4.4 dataset upload, validation, and V1 ingestion."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        adapter: LocalFilesystemStorageAdapter,
        storage_lifecycle: StorageLifecycleService,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._adapter = adapter
        self._storage = storage_lifecycle

    def upload_dataset(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str,
        filename: str | None,
        content_type: str | None,
        stream: BinaryIO,
        declared_size_bytes: int | None = None,
    ) -> DatasetApiRead:
        """Validate, safely stage, persist immutable V0, and materialize V1 Parquet (CSV)."""
        pid = _validate_uuid(project_id, "project_id")
        clean_name, source_format = validate_upload_filename_and_media_type(
            filename=filename, content_type=content_type
        )
        max_upload_bytes = self._adapter.quota_config.max_upload_bytes
        if declared_size_bytes is not None and declared_size_bytes > max_upload_bytes:
            raise PayloadTooLargeError("Uploaded file exceeds configured maximum upload size.")

        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            project = ProjectRepository(session).get_by_id_and_workspace(
                project_id=pid, workspace_id=workspace.id
            )
            if project is None:
                raise ResourceNotFoundError("Project was not found.")
            workspace_id = workspace.id

        dataset_id = str(uuid.uuid4())
        scope = StorageScope(
            workspace_id=workspace_id,
            project_id=pid,
            dataset_id=dataset_id,
        )
        v0_intent = self._storage.reserve_creation_intent(
            current_user,
            project_id=pid,
            dataset_id=dataset_id,
            category=ArtifactCategory.ORIGINAL_DATASET,
            reserved_bytes=0,
        )

        staged_v0 = None
        v1_intent = None
        v1_staged = None
        try:
            try:
                staged_v0 = self._storage.stage_intent_stream(
                    current_user,
                    intent_id=v0_intent.id,
                    stream=stream,
                    display_filename=clean_name,
                    content_type=content_type,
                    max_object_bytes=max_upload_bytes,
                    empty_policy=EmptyObjectPolicy.REJECT,
                )
            except StorageQuotaExceededError as exc:
                raise PayloadTooLargeError(
                    "Uploaded file exceeds configured maximum upload size or quota."
                ) from exc
            except StagingStreamError as exc:
                if "Zero-byte" in str(exc):
                    raise DatasetValidationError(
                        "Uploaded dataset file is empty.", code="DATASET_EMPTY"
                    ) from exc
                raise

            max_rows = self._settings.max_dataset_rows
            max_cols = self._settings.max_dataset_columns

            if source_format == DatasetSourceFormat.CSV:
                parquet_bytes, columns, row_count, col_count = self._adapter.inspect_staged_file(
                    scope=scope,
                    staging_ref=staged_v0,
                    inspector=lambda p: validate_and_parse_csv_to_parquet(
                        p, max_rows=max_rows, max_columns=max_cols
                    ),
                )
                v1_intent = self._storage.reserve_creation_intent(
                    current_user,
                    project_id=pid,
                    dataset_id=dataset_id,
                    category=ArtifactCategory.DATASET_VERSION,
                    reserved_bytes=len(parquet_bytes),
                )
                v1_staged = self._storage.stage_intent_stream(
                    current_user,
                    intent_id=v1_intent.id,
                    stream=io.BytesIO(parquet_bytes),
                    display_filename="v1.parquet",
                    content_type="application/vnd.apache.parquet",
                    max_object_bytes=self._adapter.quota_config.project_storage_quota_bytes,
                )
                self._storage.verify_intent_staging(
                    current_user, intent_id=v1_intent.id, staging_ref=v1_staged
                )
                self._storage.finalize_intent_physical(
                    current_user, intent_id=v1_intent.id, staging_ref=v1_staged
                )
                v1_staged = None
            else:
                self._adapter.inspect_staged_file(
                    scope=scope,
                    staging_ref=staged_v0,
                    inspector=validate_xlsx_archive_security,
                )
                columns, row_count, col_count = [], 0, 0

            self._storage.verify_intent_staging(
                current_user, intent_id=v0_intent.id, staging_ref=staged_v0
            )
            self._storage.finalize_intent_physical(
                current_user, intent_id=v0_intent.id, staging_ref=staged_v0
            )
            staged_v0 = None

            if source_format == DatasetSourceFormat.CSV:
                if v1_intent is None:
                    raise RuntimeError("Missing V1 creation intent for CSV upload.")
                schema_json = json.dumps([c.model_dump() for c in columns], sort_keys=True)
                _v0_art, dataset, _v1_art, _v1_ver = self._storage.commit_csv_v0_and_v1(
                    current_user,
                    v0_intent_id=v0_intent.id,
                    v1_intent_id=v1_intent.id,
                    dataset_id=dataset_id,
                    original_filename=clean_name,
                    content_type=content_type,
                    schema_json=schema_json,
                    row_count=row_count,
                    column_count=col_count,
                )
            else:
                _v0_artifact, dataset = self._storage.persist_original_dataset_metadata(
                    current_user,
                    intent_id=v0_intent.id,
                    dataset_id=dataset_id,
                    source_format=source_format,
                    original_filename=clean_name,
                    content_type=content_type,
                )
        except Exception:
            if staged_v0 is not None:
                self._adapter.cleanup_staging(scope=scope, staging_ref=staged_v0)
            if v1_staged is not None:
                self._adapter.cleanup_staging(scope=scope, staging_ref=v1_staged)
            self._storage.reconcile_incomplete_intents(
                current_user, project_id=pid, include_unexpired=True
            )
            raise

        _logger.info(
            "dataset_uploaded",
            workspace_id=workspace_id,
            project_id=pid,
            dataset_id=dataset.id,
            source_format=source_format.value,
            status=dataset.status.value,
        )
        return _to_dataset_api_read(dataset)

    def list_project_datasets(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str,
        cursor: str | None = None,
        limit: int = 20,
    ) -> DatasetListResponse:
        """List project datasets newest-first using deterministic keyset pagination."""
        pid = _validate_uuid(project_id, "project_id")
        if limit < 1 or limit > 100:
            raise ValidationAppError("Pagination limit must be between 1 and 100.")
        after_created_at: datetime | None = None
        after_id: str | None = None
        if cursor is not None:
            after_created_at, after_id = _decode_cursor(cursor)

        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            if (
                ProjectRepository(session).get_by_id_and_workspace(
                    project_id=pid, workspace_id=workspace.id
                )
                is None
            ):
                raise ResourceNotFoundError("Project was not found.")

            rows = StorageMetadataRepository(session).list_datasets_for_project(
                workspace_id=workspace.id,
                project_id=pid,
                limit=limit + 1,
                after_created_at=after_created_at,
                after_id=after_id,
            )
            has_more = len(rows) > limit
            visible = rows[:limit]
            next_cursor = (
                _encode_cursor(visible[-1].created_at, visible[-1].id)
                if has_more and visible
                else None
            )
            return DatasetListResponse(
                items=[_to_dataset_api_read(row) for row in visible],
                cursor=next_cursor,
                limit=limit,
                has_more=has_more,
            )

    def get_dataset_detail(
        self, current_user: AuthenticatedUser, *, dataset_id: str
    ) -> DatasetApiRead:
        """Load dataset metadata strictly inside the caller's owned active workspace."""
        ds = self._storage.get_dataset(current_user, dataset_id=dataset_id)
        return _to_dataset_api_read(ds)

    def list_dataset_worksheets(
        self, current_user: AuthenticatedUser, *, dataset_id: str
    ) -> WorksheetListResponse:
        """Inspect worksheets from immutable V0 XLSX storage bytes without modifying V0."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            repo = StorageMetadataRepository(session)
            dataset = repo.get_dataset_by_id_and_scope(dataset_id=ds_id, workspace_id=workspace.id)
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            if dataset.status == "deleted":
                raise WorkflowStateConflictError("Deleted datasets cannot access worksheets.")
            if dataset.source_format != DatasetSourceFormat.XLSX.value:
                raise ValidationAppError("Worksheet inspection applies only to XLSX datasets.")
            artifact = repo.get_artifact_by_id_and_scope(
                artifact_id=dataset.original_artifact_id,
                workspace_id=workspace.id,
                project_id=dataset.project_id,
            )
            if artifact is None:
                raise ResourceNotFoundError("Original dataset artifact was not found.")
            scope = StorageScope(
                workspace_id=workspace.id,
                project_id=dataset.project_id,
                dataset_id=dataset.id,
            )
            storage_key = artifact.storage_key

        items: list[WorksheetInfo] = self._adapter.inspect_finalized_file(
            scope=scope,
            storage_key=storage_key,
            inspector=validate_xlsx_archive_security,
        )
        return WorksheetListResponse(
            dataset_id=ds_id,
            source_format=DatasetSourceFormat.XLSX,
            items=items,
        )

    def select_worksheet_and_ingest(
        self,
        current_user: AuthenticatedUser,
        *,
        dataset_id: str,
        payload: WorksheetSelectionRequest,
    ) -> WorksheetSelectionResultRead:
        """Persist worksheet selection and materialize V1 Parquet without mutating V0."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = StorageMetadataRepository(session)
            dataset = repo.get_dataset_by_id_and_scope(dataset_id=ds_id, workspace_id=workspace.id)
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            if dataset.status == "deleted":
                raise WorkflowStateConflictError("Deleted datasets cannot access worksheets.")
            if dataset.source_format != DatasetSourceFormat.XLSX.value:
                raise ValidationAppError("Worksheet selection applies only to XLSX datasets.")
            artifact = repo.get_artifact_by_id_and_scope(
                artifact_id=dataset.original_artifact_id,
                workspace_id=workspace.id,
                project_id=dataset.project_id,
            )
            if artifact is None:
                raise ResourceNotFoundError("Original dataset artifact was not found.")
            workspace_id = workspace.id
            project_id = dataset.project_id
            storage_key = artifact.storage_key

        scope = StorageScope(workspace_id=workspace_id, project_id=project_id, dataset_id=ds_id)
        max_rows = self._settings.max_dataset_rows
        max_cols = self._settings.max_dataset_columns

        sheet_info, parquet_bytes, columns, row_count, col_count, summary_json = (
            self._adapter.inspect_finalized_file(
                scope=scope,
                storage_key=storage_key,
                inspector=lambda p: parse_xlsx_worksheet_to_parquet(
                    p,
                    sheet_index=payload.sheet_index,
                    sheet_name=(
                        payload.sheet_name.strip() if payload.sheet_name is not None else None
                    ),
                    header_row_index=payload.header_row_index,
                    max_rows=max_rows,
                    max_columns=max_cols,
                ),
            )
        )

        v1_intent = self._storage.reserve_creation_intent(
            current_user,
            project_id=project_id,
            dataset_id=ds_id,
            category=ArtifactCategory.DATASET_VERSION,
            reserved_bytes=len(parquet_bytes),
        )
        v1_staged = None
        try:
            v1_staged = self._storage.stage_intent_stream(
                current_user,
                intent_id=v1_intent.id,
                stream=io.BytesIO(parquet_bytes),
                display_filename="v1.parquet",
                content_type="application/vnd.apache.parquet",
                max_object_bytes=self._adapter.quota_config.project_storage_quota_bytes,
            )
            self._storage.verify_intent_staging(
                current_user, intent_id=v1_intent.id, staging_ref=v1_staged
            )
            self._storage.finalize_intent_physical(
                current_user, intent_id=v1_intent.id, staging_ref=v1_staged
            )
            v1_staged = None

            schema_json = json.dumps([c.model_dump() for c in columns], sort_keys=True)
            ws_selection, _art, updated_ds, version = (
                self._storage.commit_xlsx_worksheet_selection_and_version(
                    current_user,
                    intent_id=v1_intent.id,
                    dataset_id=ds_id,
                    sheet_name=sheet_info.sheet_name,
                    sheet_index=sheet_info.sheet_index,
                    header_row_index=payload.header_row_index,
                    parser_summary_json=summary_json,
                    schema_json=schema_json,
                    row_count=row_count,
                    column_count=col_count,
                )
            )
        except Exception:
            if v1_staged is not None:
                self._adapter.cleanup_staging(scope=scope, staging_ref=v1_staged)
            self._storage.reconcile_incomplete_intents(
                current_user, project_id=project_id, include_unexpired=True
            )
            raise

        return WorksheetSelectionResultRead(
            selection=ws_selection,
            dataset=_to_dataset_api_read(updated_ds),
            version=_to_version_api_read(version),
        )

    def list_dataset_versions(
        self, current_user: AuthenticatedUser, *, dataset_id: str
    ) -> DatasetVersionListResponse:
        """List immutable version lineage belonging to an owned dataset."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            repo = StorageMetadataRepository(session)
            dataset = repo.get_dataset_by_id_and_scope(dataset_id=ds_id, workspace_id=workspace.id)
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            versions = repo.list_versions_for_dataset(dataset_id=ds_id, workspace_id=workspace.id)
            return DatasetVersionListResponse(
                dataset_id=ds_id,
                items=[_to_version_api_read(v) for v in versions],
            )

    def get_dataset_version(
        self, current_user: AuthenticatedUser, *, version_id: str
    ) -> DatasetVersionApiRead:
        """Retrieve a single dataset version strictly within active workspace ownership."""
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
            return _to_version_api_read(version)
