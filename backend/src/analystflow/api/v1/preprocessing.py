"""Approved Core MVP workflow, preprocessing, Gate G2 approval, and execution APIs."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Response, status
from fastapi.responses import JSONResponse

from analystflow.api.dependencies import (
    get_analytical_execution_service,
    get_current_user,
    get_preprocessing_service,
)
from analystflow.domain.identity import AuthenticatedUser
from analystflow.domain.preprocessing import (
    ApprovalDecisionListResponse,
    ApprovalDecisionOutcome,
    ApprovalDecisionRead,
    ApprovalDecisionSubmitRequest,
    ApprovalInvalidationListResponse,
    ApprovalRequestListResponse,
    ApprovalRequestRead,
    ReviewRequestCreatePayload,
    TransformationCreateRequest,
    TransformationExecutionAcceptedResponse,
    TransformationExecutionRead,
    TransformationExecutionRequest,
    TransformationPreviewRead,
    TransformationProposalListResponse,
    TransformationProposalRead,
    WorkflowCreateRequest,
    WorkflowListResponse,
    WorkflowRead,
)
from analystflow.domain.profiling import JobStatus
from analystflow.services.analytical_execution_service import AnalyticalExecutionService
from analystflow.services.preprocessing_service import GovernedPreprocessingService

preprocessing_router = APIRouter(tags=["preprocessing"])


@preprocessing_router.post(
    "/projects/{project_id}/workflows",
    response_model=WorkflowRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a minimal draft workflow for governed preprocessing (Option A sequencing)",
)
def create_workflow_endpoint(
    project_id: str,
    payload: WorkflowCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> JSONResponse:
    """Persist a draft workflow record with workspace/project ownership and idempotency."""
    code, result = service.create_workflow(
        current_user,
        project_id=project_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=code, content=result.model_dump(mode="json"))


@preprocessing_router.get(
    "/projects/{project_id}/workflows",
    response_model=WorkflowListResponse,
    summary="List workflows owned within a project",
)
def list_project_workflows_endpoint(
    project_id: str,
    cursor: str | None = Query(default=None, max_length=256),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> WorkflowListResponse:
    """List persisted workflows for an owned project with deterministic cursor pagination."""
    return service.list_project_workflows(
        current_user,
        project_id=project_id,
        cursor=cursor,
        limit=limit,
    )


@preprocessing_router.get(
    "/workflows/{workflow_id}",
    response_model=WorkflowRead,
    summary="Retrieve an owned workflow by ID",
)
def get_workflow_endpoint(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> WorkflowRead:
    """Retrieve draft or active workflow metadata strictly within tenant scope."""
    return service.get_workflow(current_user, workflow_id=workflow_id)


@preprocessing_router.post(
    "/workflows/{workflow_id}/transformations",
    response_model=TransformationProposalRead,
    status_code=status.HTTP_201_CREATED,
    summary="Propose a deterministic ordered preprocessing recipe with exact impact preview",
)
def create_transformation_proposal_endpoint(
    workflow_id: str,
    payload: TransformationCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> TransformationProposalRead:
    """Validate and evaluate recipe against immutable Parquet without modifying source data."""
    return service.create_transformation_proposal(
        current_user,
        workflow_id=workflow_id,
        payload=payload,
    )


@preprocessing_router.get(
    "/workflows/{workflow_id}/transformations",
    response_model=TransformationProposalListResponse,
    summary="List transformation proposals recorded for a workflow",
)
def list_workflow_transformations_endpoint(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> TransformationProposalListResponse:
    """List transformation proposals and canonical integrity hashes for an owned workflow."""
    return service.list_workflow_transformations(current_user, workflow_id=workflow_id)


@preprocessing_router.get(
    "/transformations/{proposal_id}",
    response_model=TransformationProposalRead,
    summary="Retrieve a transformation proposal by ID",
)
def get_transformation_endpoint(
    proposal_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> TransformationProposalRead:
    """Retrieve canonical hash, materiality tier, and status for a transformation proposal."""
    return service.get_transformation(current_user, proposal_id=proposal_id)


@preprocessing_router.get(
    "/transformations/{proposal_id}/preview",
    response_model=TransformationPreviewRead,
    summary="Retrieve non-mutating before/after schema, sample rows, and exact impact preview",
)
def get_transformation_preview_endpoint(
    proposal_id: str,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> TransformationPreviewRead:
    """Return non-cached preview distinguishing exact dataset impacts from representative rows."""
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return service.get_transformation_preview(current_user, proposal_id=proposal_id)


@preprocessing_router.post(
    "/transformations/{proposal_id}/review-requests",
    response_model=ApprovalRequestRead,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a transformation proposal for Gate G2 human review",
)
def create_g2_review_request_endpoint(
    proposal_id: str,
    payload: ReviewRequestCreatePayload,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> JSONResponse:
    """Create a G2 approval request bound to the proposal canonical hash and policy version."""
    code, result = service.create_g2_review_request(
        current_user,
        proposal_id=proposal_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=code, content=result.model_dump(mode="json"))


@preprocessing_router.post(
    "/transformations/{proposal_id}/executions",
    response_model=TransformationExecutionAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Enqueue durable preprocessing execution after verifying G2 or allowlisted R0/R1 skip",
)
def enqueue_transformation_execution_endpoint(
    proposal_id: str,
    payload: TransformationExecutionRequest,
    background_tasks: BackgroundTasks,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> JSONResponse:
    """Verify hash binding and G2 policy, enqueue durable job, and return 202 Accepted."""
    code, accepted = service.enqueue_transformation_execution(
        current_user,
        proposal_id=proposal_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    if accepted.job.status == JobStatus.QUEUED:
        background_tasks.add_task(
            service.execute_transformation_job,
            job_id=accepted.job.id,
            workspace_id=accepted.job.workspace_id,
            actor_user=current_user,
        )
    return JSONResponse(status_code=code, content=accepted.model_dump(mode="json"))


@preprocessing_router.get(
    "/transformations/{proposal_id}/result",
    response_model=TransformationExecutionRead,
    summary="Retrieve execution status and resulting immutable dataset version lineage",
)
def get_transformation_result_endpoint(
    proposal_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> TransformationExecutionRead:
    """Inspect durable transformation execution state, SHA-256 output, and active lineage ID."""
    return service.get_transformation_result(current_user, proposal_id=proposal_id)


@preprocessing_router.get(
    "/approval-requests",
    response_model=ApprovalRequestListResponse,
    summary="List approval requests within the authenticated user workspace",
)
def list_approval_requests_endpoint(
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> ApprovalRequestListResponse:
    """List workspace-owned approval requests strictly isolated to the current tenant."""
    return service.list_approval_requests(current_user)


@preprocessing_router.get(
    "/approval-requests/{request_id}",
    response_model=ApprovalRequestRead,
    summary="Retrieve an owned approval request by ID",
)
def get_approval_request_endpoint(
    request_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> ApprovalRequestRead:
    """Retrieve canonical hash, dependency references, and status for an approval request."""
    return service.get_approval_request(current_user, request_id=request_id)


@preprocessing_router.get(
    "/approval-requests/{request_id}/decisions",
    response_model=ApprovalDecisionListResponse,
    summary="List immutable approval decisions recorded for an approval request",
)
def list_approval_decisions_endpoint(
    request_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> ApprovalDecisionListResponse:
    """Return append-only decision history for an owned approval request."""
    return service.list_approval_decisions(current_user, request_id=request_id)


@preprocessing_router.post(
    "/approval-requests/{request_id}/decisions",
    response_model=ApprovalDecisionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record an immutable Gate G1/G2 human decision with hash and row-version verification",
)
def submit_approval_decision_endpoint(
    request_id: str,
    payload: ApprovalDecisionSubmitRequest,
    background_tasks: BackgroundTasks,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
    analytical_service: AnalyticalExecutionService = Depends(  # noqa: B008
        get_analytical_execution_service
    ),
) -> JSONResponse:
    """Record an atomic, append-only human decision; G1 approve queues analytical execution."""
    code, result = service.submit_approval_decision(
        current_user,
        request_id=request_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    if payload.decision == ApprovalDecisionOutcome.APPROVE:
        queued = service.get_queued_analytical_job_for_approval(current_user, request_id=request_id)
        if queued is not None:
            queued_job_id, queued_workspace_id = queued
            background_tasks.add_task(
                analytical_service.execute_analytical_plan_job,
                job_id=queued_job_id,
                workspace_id=queued_workspace_id,
                actor_user=current_user,
            )
    return JSONResponse(status_code=code, content=result.model_dump(mode="json"))


@preprocessing_router.get(
    "/approval-requests/{request_id}/invalidations",
    response_model=ApprovalInvalidationListResponse,
    summary="List approval invalidation events for an approval request",
)
def list_approval_invalidations_endpoint(
    request_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: GovernedPreprocessingService = Depends(get_preprocessing_service),  # noqa: B008
) -> ApprovalInvalidationListResponse:
    """Return append-only invalidation records explaining why prior approvals became stale."""
    return service.list_approval_invalidations(current_user, request_id=request_id)
