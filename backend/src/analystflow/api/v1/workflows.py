"""Approved Phase 5.3 workflow orchestration and job cancellation endpoints (10 operations)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Response, status

from analystflow.api.dependencies import (
    get_current_user,
    get_workflow_orchestration_service,
)
from analystflow.domain.identity import AuthenticatedUser
from analystflow.domain.workflow_control import (
    JobCancelRequest,
    JobCancelResponse,
    WorkflowCancelRequest,
    WorkflowControlResponse,
    WorkflowEventListResponse,
    WorkflowJobListResponse,
    WorkflowPauseRequest,
    WorkflowProgressResponse,
    WorkflowResumeRequest,
    WorkflowRetryRequest,
    WorkflowStartRequest,
    WorkflowStepListResponse,
)
from analystflow.services.workflow_orchestration_service import WorkflowOrchestrationService

workflows_router = APIRouter(tags=["workflows"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, max-age=0"


@workflows_router.post(
    "/workflows/{workflow_id}/start",
    response_model=WorkflowControlResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a draft workflow durably using LangGraph checkpointing",
)
def start_workflow_endpoint(
    workflow_id: str,
    payload: WorkflowStartRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowControlResponse:
    _no_store(response)
    result, _replayed = service.start_workflow(
        current_user, workflow_id=workflow_id, payload=payload, idempotency_key=idempotency_key
    )
    return result


@workflows_router.post(
    "/workflows/{workflow_id}/pause",
    response_model=WorkflowControlResponse,
    summary="Safely pause a queued or running workflow",
)
def pause_workflow_endpoint(
    workflow_id: str,
    payload: WorkflowPauseRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowControlResponse:
    _no_store(response)
    result, _replayed = service.pause_workflow(
        current_user, workflow_id=workflow_id, payload=payload, idempotency_key=idempotency_key
    )
    return result


@workflows_router.post(
    "/workflows/{workflow_id}/resume",
    response_model=WorkflowControlResponse,
    summary="Resume an interrupted or paused workflow after authoritative DB revalidation",
)
def resume_workflow_endpoint(
    workflow_id: str,
    payload: WorkflowResumeRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowControlResponse:
    _no_store(response)
    result, _replayed = service.resume_workflow(
        current_user, workflow_id=workflow_id, payload=payload, idempotency_key=idempotency_key
    )
    return result


@workflows_router.post(
    "/workflows/{workflow_id}/cancel",
    response_model=WorkflowControlResponse,
    summary="Cancel a non-terminal workflow and fence running jobs",
)
def cancel_workflow_endpoint(
    workflow_id: str,
    payload: WorkflowCancelRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowControlResponse:
    _no_store(response)
    result, _replayed = service.cancel_workflow(
        current_user, workflow_id=workflow_id, payload=payload, idempotency_key=idempotency_key
    )
    return result


@workflows_router.post(
    "/workflows/{workflow_id}/retry",
    response_model=WorkflowControlResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Retry a failed workflow within bounded recoverable retry limits",
)
def retry_workflow_endpoint(
    workflow_id: str,
    payload: WorkflowRetryRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowControlResponse:
    _no_store(response)
    result, _replayed = service.retry_workflow(
        current_user, workflow_id=workflow_id, payload=payload, idempotency_key=idempotency_key
    )
    return result


@workflows_router.get(
    "/workflows/{workflow_id}/steps",
    response_model=WorkflowStepListResponse,
    summary="List ordered durable workflow steps",
)
def list_workflow_steps_endpoint(
    workflow_id: str,
    response: Response,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowStepListResponse:
    _no_store(response)
    return service.list_workflow_steps(
        current_user, workflow_id=workflow_id, cursor=cursor, limit=limit
    )


@workflows_router.get(
    "/workflows/{workflow_id}/events",
    response_model=WorkflowEventListResponse,
    summary="List chronological audit events for an owned workflow",
)
def list_workflow_events_endpoint(
    workflow_id: str,
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowEventListResponse:
    _no_store(response)
    return service.list_workflow_events(current_user, workflow_id=workflow_id, limit=limit)


@workflows_router.get(
    "/workflows/{workflow_id}/progress",
    response_model=WorkflowProgressResponse,
    summary="Retrieve factual workflow step and job progress counts",
)
def get_workflow_progress_endpoint(
    workflow_id: str,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowProgressResponse:
    _no_store(response)
    return service.get_workflow_progress(current_user, workflow_id=workflow_id)


@workflows_router.get(
    "/workflows/{workflow_id}/jobs",
    response_model=WorkflowJobListResponse,
    summary="List durable jobs linked to an owned workflow",
)
def list_workflow_jobs_endpoint(
    workflow_id: str,
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> WorkflowJobListResponse:
    _no_store(response)
    return service.list_workflow_jobs(current_user, workflow_id=workflow_id, limit=limit)


@workflows_router.post(
    "/jobs/{job_id}/cancel",
    response_model=JobCancelResponse,
    summary="Cancel a queued job or fence a running job without fabricating termination",
)
def cancel_job_endpoint(
    job_id: str,
    payload: JobCancelRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: WorkflowOrchestrationService = Depends(get_workflow_orchestration_service),  # noqa: B008
) -> JobCancelResponse:
    _no_store(response)
    result, _replayed = service.cancel_job(
        current_user, job_id=job_id, payload=payload, idempotency_key=idempotency_key
    )
    return result
