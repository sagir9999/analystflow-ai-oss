"""Approved Core MVP dataset profiling, quality report, and pre-workflow job APIs."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status

from analystflow.api.dependencies import get_current_user, get_profiling_service
from analystflow.domain.identity import AuthenticatedUser
from analystflow.domain.profiling import (
    PREVIEW_DEFAULT_LIMIT,
    PREVIEW_MAX_LIMIT,
    DatasetProfileRead,
    DatasetQualityReportRead,
    DatasetVersionPreviewResponse,
    DatasetVersionSchemaResponse,
    JobAttemptsResponse,
    JobRead,
    ProfileJobAcceptedResponse,
)
from analystflow.services.profiling_service import DatasetProfilingService

profiling_router = APIRouter(tags=["profiling"])


@profiling_router.get(
    "/dataset-versions/{version_id}/preview",
    response_model=DatasetVersionPreviewResponse,
    summary="Retrieve bounded paginated read-only row preview for a dataset version",
)
def get_dataset_version_preview_endpoint(
    version_id: str,
    response: Response,
    cursor: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=PREVIEW_DEFAULT_LIMIT, ge=1, le=PREVIEW_MAX_LIMIT),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetProfilingService = Depends(get_profiling_service),  # noqa: B008
) -> DatasetVersionPreviewResponse:
    """Return bounded read-only rows directly from immutable Parquet storage (FR-DAT-006)."""
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return service.preview_dataset_version(
        current_user,
        version_id=version_id,
        cursor=cursor,
        limit=limit,
    )


@profiling_router.get(
    "/dataset-versions/{version_id}/schema",
    response_model=DatasetVersionSchemaResponse,
    summary="Retrieve column schema and profiling type-ambiguity/PII indicators for a version",
)
def get_dataset_version_schema_endpoint(
    version_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetProfilingService = Depends(get_profiling_service),  # noqa: B008
) -> DatasetVersionSchemaResponse:
    """Return stored version column schema enriched with profiled indicators when available."""
    return service.get_version_schema(current_user, version_id=version_id)


@profiling_router.post(
    "/dataset-versions/{version_id}/profile-jobs",
    response_model=ProfileJobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Enqueue a durable dataset profiling job for an immutable dataset version",
)
def create_profile_job_endpoint(
    version_id: str,
    background_tasks: BackgroundTasks,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetProfilingService = Depends(get_profiling_service),  # noqa: B008
) -> ProfileJobAcceptedResponse:
    """Persist durable pre-workflow profiling job and schedule bounded DuckDB execution."""
    accepted = service.enqueue_profile_job(current_user, dataset_version_id=version_id)
    background_tasks.add_task(
        service.execute_profile_job,
        job_id=accepted.job.id,
        workspace_id=accepted.job.workspace_id,
    )
    return accepted


@profiling_router.get(
    "/dataset-versions/{version_id}/profile",
    response_model=DatasetProfileRead,
    summary="Retrieve persisted deterministic statistical profile for a dataset version",
)
def get_dataset_profile_endpoint(
    version_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetProfilingService = Depends(get_profiling_service),  # noqa: B008
) -> DatasetProfileRead:
    """Retrieve completed column distributions, missingness, duplicates, and cardinality."""
    return service.get_dataset_profile(current_user, version_id=version_id)


@profiling_router.get(
    "/dataset-versions/{version_id}/quality",
    response_model=DatasetQualityReportRead,
    summary="Retrieve consolidated data quality indicators and PII warnings for a version",
)
def get_dataset_quality_endpoint(
    version_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetProfilingService = Depends(get_profiling_service),  # noqa: B008
) -> DatasetQualityReportRead:
    """Retrieve consolidated missingness, duplicate, outlier, ambiguity, and PII flags."""
    return service.get_dataset_quality(current_user, version_id=version_id)


@profiling_router.get(
    "/jobs/{job_id}",
    response_model=JobRead,
    summary="Inspect status of an owned durable background job",
)
def get_job_endpoint(
    job_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetProfilingService = Depends(get_profiling_service),  # noqa: B008
) -> JobRead:
    """Retrieve status and fencing metadata for a workspace-owned job (404 across tenants)."""
    return service.get_job(current_user, job_id=job_id)


@profiling_router.get(
    "/jobs/{job_id}/attempts",
    response_model=JobAttemptsResponse,
    summary="Inspect recorded execution attempts for an owned durable job",
)
def list_job_attempts_endpoint(
    job_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: DatasetProfilingService = Depends(get_profiling_service),  # noqa: B008
) -> JobAttemptsResponse:
    """List execution attempt history for an owned job strictly within tenant boundaries."""
    return service.list_job_attempts(current_user, job_id=job_id)
