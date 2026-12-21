"""Operational unversioned health endpoints (`/health/live` and `/health/ready`)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from analystflow.infrastructure.database import DatabaseReadinessState, check_database_readiness
from analystflow.services.identity_service import (
    AuthReadinessState,
    WorkspaceReadinessState,
    check_dev_identity_readiness,
    check_dev_workspace_readiness,
)

health_router = APIRouter(tags=["health"])


class LivenessResponse(BaseModel):
    """Process liveness response excluding confidential configuration or DB calls."""

    status: Literal["live"]
    service: str
    version: str


class ReadinessComponents(BaseModel):
    """Honest component readiness breakdown distinguishing foundation vs product scope."""

    configuration: Literal["ready", "not_initialized", "error"]
    database: DatabaseReadinessState
    migrations: Literal["current", "required", "unknown"]
    auth: AuthReadinessState
    workspace: WorkspaceReadinessState
    hosted_auth: Literal["not_implemented"]
    worker: Literal["not_implemented"]
    ai_provider: Literal["mock_uninitialized"]


class ReadinessResponse(BaseModel):
    """Readiness payload distinguishing Phase 3.7 foundation state from full product state."""

    status: Literal["foundation_ready", "not_ready"]
    service: str
    version: str
    foundation_ready: bool
    full_product_ready: bool
    components: ReadinessComponents


@health_router.get(
    "/health/live",
    response_model=LivenessResponse,
    summary="Process liveness check",
)
async def get_liveness(request: Request) -> LivenessResponse:
    """Confirm the API process is responsive without touching databases or external providers."""
    settings = request.app.state.settings
    return LivenessResponse(
        status="live",
        service="analystflow-ai-api",
        version=settings.app_version,
    )


@health_router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ReadinessResponse,
            "description": "Backend foundation is not ready.",
        }
    },
    summary="Foundation readiness check",
)
def get_readiness(request: Request) -> JSONResponse:
    """Report startup, DB, Alembic, dev identity, and personal workspace readiness cleanly."""
    settings = request.app.state.settings
    lifespan_ready = bool(getattr(request.app.state, "lifespan_ready", False))
    startup_error = getattr(request.app.state, "startup_error", None)
    engine = getattr(request.app.state, "engine", None)
    expected_revision = getattr(request.app.state, "expected_db_revision", None)

    if not lifespan_ready or startup_error is not None or engine is None:
        error_state: Literal["not_initialized", "error"] = (
            "error" if startup_error is not None else "not_initialized"
        )
        payload = ReadinessResponse(
            status="not_ready",
            service="analystflow-ai-api",
            version=settings.app_version,
            foundation_ready=False,
            full_product_ready=False,
            components=ReadinessComponents(
                configuration=error_state,
                database=error_state,
                migrations="unknown",
                auth=error_state,
                workspace=error_state,
                hosted_auth="not_implemented",
                worker="not_implemented",
                ai_provider="mock_uninitialized",
            ),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload.model_dump()
        )

    db_status = check_database_readiness(engine, expected_revision=expected_revision)
    if db_status.status != "ready":
        migration_state: Literal["current", "required", "unknown"] = (
            "required" if db_status.status == "migration_required" else "unknown"
        )
        payload = ReadinessResponse(
            status="not_ready",
            service="analystflow-ai-api",
            version=settings.app_version,
            foundation_ready=False,
            full_product_ready=False,
            components=ReadinessComponents(
                configuration="ready",
                database=db_status.status,
                migrations=migration_state,
                auth="unavailable",
                workspace="unavailable",
                hosted_auth="not_implemented",
                worker="not_implemented",
                ai_provider="mock_uninitialized",
            ),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload.model_dump()
        )

    auth_state = check_dev_identity_readiness(engine, settings)
    workspace_state = (
        check_dev_workspace_readiness(engine, settings)
        if auth_state == "development_loopback_ready"
        else "unavailable"
    )
    if auth_state != "development_loopback_ready" or workspace_state != "ready":
        payload = ReadinessResponse(
            status="not_ready",
            service="analystflow-ai-api",
            version=settings.app_version,
            foundation_ready=False,
            full_product_ready=False,
            components=ReadinessComponents(
                configuration="ready",
                database="ready",
                migrations="current",
                auth=auth_state,
                workspace=workspace_state,
                hosted_auth="not_implemented",
                worker="not_implemented",
                ai_provider="mock_uninitialized",
            ),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload.model_dump()
        )

    payload = ReadinessResponse(
        status="foundation_ready",
        service="analystflow-ai-api",
        version=settings.app_version,
        foundation_ready=True,
        full_product_ready=False,
        components=ReadinessComponents(
            configuration="ready",
            database="ready",
            migrations="current",
            auth="development_loopback_ready",
            workspace="ready",
            hosted_auth="not_implemented",
            worker="not_implemented",
            ai_provider="mock_uninitialized",
        ),
    )
    return JSONResponse(status_code=status.HTTP_200_OK, content=payload.model_dump())
