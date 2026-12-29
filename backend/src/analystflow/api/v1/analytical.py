"""Approved Core MVP analytical plan, G1 review, tool discovery, and read-only result APIs."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Header, Query, Response, status
from fastapi.responses import JSONResponse

from analystflow.api.dependencies import (
    get_ai_planning_service,
    get_analytical_execution_service,
    get_current_user,
)
from analystflow.domain.analytical_plans import (
    AnalyticalPlanClarificationResponse,
    AnalyticalPlanCreateRequest,
    AnalyticalPlanDetailRead,
    AnalyticalPlanListResponse,
    AnalyticalPlanRevisionRequest,
    AnalyticalResultListResponse,
    AnalyticalResultMethodologyRead,
    AnalyticalResultRead,
    AnalyticalToolListResponse,
    AnalyticalToolRead,
    AnalyticalToolSchemaRead,
    PlanStepListResponse,
    PlanVersionListResponse,
    PlanVersionRead,
    ToolExecutionListResponse,
    ToolExecutionRead,
    ValidationCheckListResponse,
    ValidationReportListResponse,
    ValidationReportRead,
)
from analystflow.domain.identity import AuthenticatedUser
from analystflow.domain.preprocessing import ApprovalRequestRead, ReviewRequestCreatePayload
from analystflow.services.ai_planning_service import GovernedAIPlanningService
from analystflow.services.analytical_execution_service import AnalyticalExecutionService

analytical_router = APIRouter(tags=["analytical"])


# ------------------------------------------------------------------
# Analytical tool discovery (3 routes)
# ------------------------------------------------------------------
@analytical_router.get(
    "/analytical-tools",
    response_model=AnalyticalToolListResponse,
    summary="List planned analytical tools (24 Core MVP manual; 32 Conditional V1 disabled; 0 AI)",
)
def list_analytical_tools_endpoint(
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> AnalyticalToolListResponse:
    _ = current_user
    return service.list_tools()


@analytical_router.get(
    "/analytical-tools/{tool_id}",
    response_model=AnalyticalToolRead,
    summary="Retrieve analytical tool metadata by ID",
)
def get_analytical_tool_endpoint(
    tool_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> AnalyticalToolRead:
    _ = current_user
    return service.get_tool(tool_id=tool_id)


@analytical_router.get(
    "/analytical-tools/{tool_id}/schema",
    response_model=AnalyticalToolSchemaRead,
    summary="Retrieve JSON schema for an analytical tool's typed parameters",
)
def get_analytical_tool_schema_endpoint(
    tool_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> AnalyticalToolSchemaRead:
    _ = current_user
    return service.get_tool_schema(tool_id=tool_id)


# ------------------------------------------------------------------
# Manual analytical plans, immutable revisions & Gate G1 review (8 routes)
# ------------------------------------------------------------------
@analytical_router.post(
    "/projects/{project_id}/analytical-plans",
    response_model=AnalyticalPlanDetailRead | AnalyticalPlanClarificationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a manual or AI-assisted analytical plan v1 (G1 approval mandatory)",
)
def create_analytical_plan_endpoint(
    project_id: str,
    payload: AnalyticalPlanCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
    ai_planning_service: GovernedAIPlanningService = Depends(get_ai_planning_service),  # noqa: B008
) -> JSONResponse:
    if payload.mode == "ai_assisted":
        code, ai_result = ai_planning_service.generate_ai_analytical_plan(
            current_user,
            project_id=project_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )
        return JSONResponse(status_code=code, content=ai_result.model_dump(mode="json"))
    manual_result = service.create_analytical_plan(
        current_user, project_id=project_id, payload=payload
    )
    return JSONResponse(
        status_code=status.HTTP_201_CREATED, content=manual_result.model_dump(mode="json")
    )


@analytical_router.get(
    "/projects/{project_id}/analytical-plans",
    response_model=AnalyticalPlanListResponse,
    summary="List analytical plans owned within a project",
)
def list_project_analytical_plans_endpoint(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> AnalyticalPlanListResponse:
    return service.list_project_plans(current_user, project_id=project_id, limit=limit)


@analytical_router.get(
    "/analytical-plans/{plan_id}",
    response_model=AnalyticalPlanDetailRead,
    summary="Retrieve an analytical plan, its active revision, and ordered steps",
)
def get_analytical_plan_endpoint(
    plan_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> AnalyticalPlanDetailRead:
    return service.get_analytical_plan(current_user, plan_id=plan_id)


@analytical_router.get(
    "/analytical-plans/{plan_id}/versions",
    response_model=PlanVersionListResponse,
    summary="List immutable numbered revisions of an analytical plan",
)
def list_plan_versions_endpoint(
    plan_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> PlanVersionListResponse:
    return service.list_plan_versions(current_user, plan_id=plan_id)


@analytical_router.get(
    "/plan-versions/{plan_version_id}",
    response_model=PlanVersionRead,
    summary="Retrieve an immutable analytical plan version by ID",
)
def get_plan_version_endpoint(
    plan_version_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> PlanVersionRead:
    return service.get_plan_version(current_user, plan_version_id=plan_version_id)


@analytical_router.get(
    "/plan-versions/{plan_version_id}/steps",
    response_model=PlanStepListResponse,
    summary="List validated ordered DAG steps for a plan version",
)
def list_plan_version_steps_endpoint(
    plan_version_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> PlanStepListResponse:
    return service.list_plan_version_steps(current_user, plan_version_id=plan_version_id)


@analytical_router.post(
    "/analytical-plans/{plan_id}/revisions",
    response_model=PlanVersionRead | AnalyticalPlanClarificationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new manual or AI-assisted immutable plan revision (invalidates prior G1)",
)
def create_plan_revision_endpoint(
    plan_id: str,
    payload: AnalyticalPlanRevisionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
    ai_planning_service: GovernedAIPlanningService = Depends(get_ai_planning_service),  # noqa: B008
) -> JSONResponse:
    if payload.mode == "ai_assisted":
        code, ai_result = ai_planning_service.revise_ai_analytical_plan(
            current_user,
            plan_id=plan_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )
        return JSONResponse(status_code=code, content=ai_result.model_dump(mode="json"))
    code, result = service.create_plan_revision(
        current_user,
        plan_id=plan_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=code, content=result.model_dump(mode="json"))


@analytical_router.post(
    "/plan-versions/{plan_version_id}/review-requests",
    response_model=ApprovalRequestRead,
    status_code=status.HTTP_201_CREATED,
    summary="Submit an immutable plan version for mandatory Gate G1 human approval",
)
def create_g1_review_request_endpoint(
    plan_version_id: str,
    payload: ReviewRequestCreatePayload,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> JSONResponse:
    code, result = service.create_g1_review_request(
        current_user,
        plan_version_id=plan_version_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=code, content=result.model_dump(mode="json"))


# ------------------------------------------------------------------
# Read-only executions, results, methodology, export & validations (9 routes)
# ------------------------------------------------------------------
@analytical_router.get(
    "/workflows/{workflow_id}/executions",
    response_model=ToolExecutionListResponse,
    summary="List durable analytical tool executions for a workflow",
)
def list_workflow_executions_endpoint(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> ToolExecutionListResponse:
    return service.list_workflow_executions(current_user, workflow_id=workflow_id)


@analytical_router.get(
    "/tool-executions/{execution_id}",
    response_model=ToolExecutionRead,
    summary="Retrieve a durable analytical tool execution by ID",
)
def get_tool_execution_endpoint(
    execution_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> ToolExecutionRead:
    return service.get_tool_execution(current_user, execution_id=execution_id)


@analytical_router.get(
    "/workflows/{workflow_id}/results",
    response_model=AnalyticalResultListResponse,
    summary="List immutable analytical results (pending_gate or blocked) for a workflow",
)
def list_workflow_results_endpoint(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> AnalyticalResultListResponse:
    return service.list_workflow_results(current_user, workflow_id=workflow_id)


@analytical_router.get(
    "/analytical-results/{result_id}",
    response_model=AnalyticalResultRead,
    summary="Retrieve an immutable analytical result record (never approved prior to G3)",
)
def get_analytical_result_endpoint(
    result_id: str,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> AnalyticalResultRead:
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return service.get_analytical_result(current_user, result_id=result_id)


@analytical_router.get(
    "/analytical-results/{result_id}/methodology",
    response_model=AnalyticalResultMethodologyRead,
    summary="Retrieve methodology, assumptions, provenance, warnings, and limitations for a result",
)
def get_analytical_result_methodology_endpoint(
    result_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> AnalyticalResultMethodologyRead:
    return service.get_result_methodology(current_user, result_id=result_id)


@analytical_router.get(
    "/analytical-results/{result_id}/download",
    summary="Download structured JSON export with governance status, warnings, and provenance",
)
def download_analytical_result_endpoint(
    result_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> Response:
    payload = service.export_result_json(current_user, result_id=result_id)
    body = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
    safe_id = str(payload["result"]["id"])
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="analytical-result-{safe_id}.json"',
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )


@analytical_router.get(
    "/workflows/{workflow_id}/validation-reports",
    response_model=ValidationReportListResponse,
    summary="List validation reports for analytical executions in a workflow",
)
def list_workflow_validation_reports_endpoint(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> ValidationReportListResponse:
    return service.list_workflow_validation_reports(current_user, workflow_id=workflow_id)


@analytical_router.get(
    "/validation-reports/{report_id}",
    response_model=ValidationReportRead,
    summary="Retrieve a validation report by ID",
)
def get_validation_report_endpoint(
    report_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> ValidationReportRead:
    return service.get_validation_report(current_user, report_id=report_id)


@analytical_router.get(
    "/validation-reports/{report_id}/checks",
    response_model=ValidationCheckListResponse,
    summary="List structured validation checks recorded for a validation report",
)
def list_validation_checks_endpoint(
    report_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AnalyticalExecutionService = Depends(get_analytical_execution_service),  # noqa: B008
) -> ValidationCheckListResponse:
    return service.list_validation_checks(current_user, report_id=report_id)
