"""Approved Core MVP dataset upload, worksheet selection, and V1 lineage endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile, status

from analystflow.api.dependencies import (
    get_current_user,
    get_dataset_ingestion_service,
    get_dataset_lifecycle_service,
)
from analystflow.domain.dataset_ingestion import (
    DatasetApiRead,
    DatasetDeleteResponse,
    DatasetListResponse,
    DatasetRestorationRequest,
    DatasetRestorationResponse,
    DatasetUpdateRequest,
    DatasetVersionApiRead,
    DatasetVersionListResponse,
    WorksheetListResponse,
    WorksheetSelectionRequest,
    WorksheetSelectionResultRead,
)
from analystflow.domain.identity import AuthenticatedUser
from analystflow.services.dataset_ingestion_service import DatasetIngestionService
from analystflow.services.dataset_lifecycle_service import DatasetLifecycleService

datasets_router = APIRouter(tags=["datasets"])


@datasets_router.post(
    "/projects/{project_id}/datasets",
    response_model=DatasetApiRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and validate a CSV/XLSX dataset into immutable V0 (and V1 Parquet for CSV)",
)
def upload_dataset_endpoint(
    project_id: str,
    file: UploadFile = File(...),  # noqa: B008
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetIngestionService = Depends(get_dataset_ingestion_service),  # noqa: B008
) -> DatasetApiRead:
    """Upload a bounded CSV/XLSX file into project-owned immutable storage."""
    try:
        return service.upload_dataset(
            current_user,
            project_id=project_id,
            filename=file.filename,
            content_type=file.content_type,
            stream=file.file,
            declared_size_bytes=file.size,
        )
    finally:
        file.file.close()


@datasets_router.get(
    "/projects/{project_id}/datasets",
    response_model=DatasetListResponse,
    summary="List datasets belonging to an owned project",
)
def list_project_datasets_endpoint(
    project_id: str,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetIngestionService = Depends(get_dataset_ingestion_service),  # noqa: B008
) -> DatasetListResponse:
    """List datasets within an owned project using deterministic keyset pagination."""
    return service.list_project_datasets(
        current_user,
        project_id=project_id,
        cursor=cursor,
        limit=limit,
    )


@datasets_router.get(
    "/datasets/{dataset_id}",
    response_model=DatasetApiRead,
    summary="Retrieve metadata for an owned dataset",
)
def get_dataset_endpoint(
    dataset_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetIngestionService = Depends(get_dataset_ingestion_service),  # noqa: B008
) -> DatasetApiRead:
    """Retrieve dataset metadata within workspace ownership bounds (404 across tenants)."""
    return service.get_dataset_detail(current_user, dataset_id=dataset_id)


@datasets_router.patch(
    "/datasets/{dataset_id}",
    response_model=DatasetApiRead,
    summary="Update allowlisted dataset display metadata without mutating bytes or lineage",
)
def update_dataset_endpoint(
    dataset_id: str,
    payload: DatasetUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetLifecycleService = Depends(get_dataset_lifecycle_service),  # noqa: B008
) -> DatasetApiRead:
    """Update display filename metadata under optimistic concurrency (FR-PRJ-003, FR-DAT-009)."""
    return service.update_dataset_metadata(current_user, dataset_id=dataset_id, payload=payload)


@datasets_router.delete(
    "/datasets/{dataset_id}",
    response_model=DatasetDeleteResponse,
    summary="Controlled reference-checked deletion of an owned dataset",
)
def delete_dataset_endpoint(
    dataset_id: str,
    expected_row_version: int | None = Query(default=None, ge=1),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetLifecycleService = Depends(get_dataset_lifecycle_service),  # noqa: B008
) -> DatasetDeleteResponse:
    """Soft-delete unreferenced dataset and unlink unshared artifacts safely (FR-PRJ-009)."""
    return service.delete_dataset(
        current_user,
        dataset_id=dataset_id,
        expected_row_version=expected_row_version,
        idempotency_key=idempotency_key,
    )


@datasets_router.post(
    "/datasets/{dataset_id}/restorations",
    response_model=DatasetRestorationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Restore a prior immutable V1+ dataset version and invalidate downstream state",
)
def restore_dataset_endpoint(
    dataset_id: str,
    payload: DatasetRestorationRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetLifecycleService = Depends(get_dataset_lifecycle_service),  # noqa: B008
) -> DatasetRestorationResponse:
    """Create new immutable restoration version without overwriting V0 or history (FR-DAT-012)."""
    code, body = service.restore_dataset_version(
        current_user,
        dataset_id=dataset_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    response.status_code = code
    return body


@datasets_router.get(
    "/datasets/{dataset_id}/worksheets",
    response_model=WorksheetListResponse,
    summary="Inspect worksheets of an uploaded XLSX dataset without modifying V0 bytes",
)
def list_dataset_worksheets_endpoint(
    dataset_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetIngestionService = Depends(get_dataset_ingestion_service),  # noqa: B008
) -> WorksheetListResponse:
    """List worksheets and header preview metrics safely from immutable V0 XLSX bytes."""
    return service.list_dataset_worksheets(current_user, dataset_id=dataset_id)


@datasets_router.post(
    "/datasets/{dataset_id}/worksheet-selections",
    response_model=WorksheetSelectionResultRead,
    status_code=status.HTTP_201_CREATED,
    summary="Select an XLSX worksheet and header row, materializing V1 dataset version",
)
def select_dataset_worksheet_endpoint(
    dataset_id: str,
    payload: WorksheetSelectionRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetIngestionService = Depends(get_dataset_ingestion_service),  # noqa: B008
) -> WorksheetSelectionResultRead:
    """Select an XLSX sheet and materialize immutable V1 Parquet without overwriting V0."""
    return service.select_worksheet_and_ingest(current_user, dataset_id=dataset_id, payload=payload)


@datasets_router.get(
    "/datasets/{dataset_id}/versions",
    response_model=DatasetVersionListResponse,
    summary="List immutable version lineage belonging to an owned dataset",
)
def list_dataset_versions_endpoint(
    dataset_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetIngestionService = Depends(get_dataset_ingestion_service),  # noqa: B008
) -> DatasetVersionListResponse:
    """List ordered immutable dataset versions for an owned dataset."""
    return service.list_dataset_versions(current_user, dataset_id=dataset_id)


@datasets_router.get(
    "/dataset-versions/{version_id}",
    response_model=DatasetVersionApiRead,
    summary="Retrieve a single dataset version and its tabular column schema",
)
def get_dataset_version_endpoint(
    version_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetIngestionService = Depends(get_dataset_ingestion_service),  # noqa: B008
) -> DatasetVersionApiRead:
    """Retrieve a single immutable dataset version within active workspace ownership."""
    return service.get_dataset_version(current_user, version_id=version_id)
