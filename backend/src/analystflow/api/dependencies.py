"""Reusable FastAPI API dependencies resolving the server-verified current user."""

from __future__ import annotations

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

from analystflow.core.errors import ServiceUnavailableError
from analystflow.core.logging import get_logger
from analystflow.domain.identity import AuthenticatedUser, IdentityRequestContext
from analystflow.services.ai_conversation_service import AIConversationService
from analystflow.services.ai_planning_service import GovernedAIPlanningService
from analystflow.services.analytical_execution_service import AnalyticalExecutionService
from analystflow.services.dataset_ingestion_service import DatasetIngestionService
from analystflow.services.dataset_lifecycle_service import DatasetLifecycleService
from analystflow.services.identity_provider import UNTRUSTED_IDENTITY_HEADERS, IdentityProvider
from analystflow.services.identity_service import resolve_authenticated_user
from analystflow.services.preprocessing_service import GovernedPreprocessingService
from analystflow.services.profiling_service import DatasetProfilingService
from analystflow.services.workflow_orchestration_service import WorkflowOrchestrationService

_logger = get_logger("analystflow.api.auth")


def get_current_user(request: Request) -> AuthenticatedUser:
    """Resolve the active authenticated user via a short-lived DB session.

    Closing the auth lookup session before the route executes prevents nested
    pool checkouts from deadlocking SQLAlchemy's bounded SQLite QueuePool.
    """
    provider: IdentityProvider | None = getattr(request.app.state, "identity_provider", None)
    if provider is None:
        raise ServiceUnavailableError("Identity provider is not initialized.")

    present_untrusted = tuple(
        header for header in UNTRUSTED_IDENTITY_HEADERS if header in request.headers
    )
    req_context = IdentityRequestContext(
        authorization_header=request.headers.get("authorization"),
        present_untrusted_headers=present_untrusted,
    )
    principal = provider.authenticate_request(req_context)

    session_factory: sessionmaker[Session] | None = getattr(
        request.app.state, "session_factory", None
    )
    if session_factory is None:
        raise ServiceUnavailableError("Database session factory is not initialized.")

    session = session_factory()
    try:
        user = resolve_authenticated_user(session, principal)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    _logger.info(
        "current_user_resolved",
        user_id=user.user_id,
        auth_mode=user.auth_mode,
        request_id=getattr(request.state, "request_id", None),
    )
    return user


def get_dataset_ingestion_service(request: Request) -> DatasetIngestionService:
    """Resolve the initialized dataset ingestion service from FastAPI app state."""
    service: DatasetIngestionService | None = getattr(
        request.app.state, "dataset_ingestion_service", None
    )
    if service is None:
        raise ServiceUnavailableError("Dataset storage and ingestion service is not initialized.")
    return service


def get_dataset_lifecycle_service(request: Request) -> DatasetLifecycleService:
    """Resolve the initialized dataset lifecycle service from FastAPI app state."""
    service: DatasetLifecycleService | None = getattr(
        request.app.state, "dataset_lifecycle_service", None
    )
    if service is None:
        raise ServiceUnavailableError("Dataset lifecycle service is not initialized.")
    return service


def get_profiling_service(request: Request) -> DatasetProfilingService:
    """Resolve the initialized dataset profiling service from FastAPI app state."""
    service: DatasetProfilingService | None = getattr(request.app.state, "profiling_service", None)
    if service is None:
        raise ServiceUnavailableError("Dataset profiling service is not initialized.")
    return service


def get_preprocessing_service(request: Request) -> GovernedPreprocessingService:
    """Resolve the initialized governed preprocessing service from FastAPI app state."""
    service: GovernedPreprocessingService | None = getattr(
        request.app.state, "preprocessing_service", None
    )
    if service is None:
        raise ServiceUnavailableError("Governed preprocessing service is not initialized.")
    return service


def get_analytical_execution_service(request: Request) -> AnalyticalExecutionService:
    """Resolve the initialized analytical execution service from FastAPI app state."""
    service: AnalyticalExecutionService | None = getattr(
        request.app.state, "analytical_execution_service", None
    )
    if service is None:
        raise ServiceUnavailableError("Analytical execution service is not initialized.")
    return service


def get_ai_conversation_service(request: Request) -> AIConversationService:
    """Resolve the initialized AI conversation/budget service from FastAPI app state."""
    service: AIConversationService | None = getattr(
        request.app.state, "ai_conversation_service", None
    )
    if service is None:
        raise ServiceUnavailableError("AI conversation service is not initialized.")
    return service


def get_workflow_orchestration_service(request: Request) -> WorkflowOrchestrationService:
    """Resolve the initialized LangGraph workflow orchestration service from app state."""
    service: WorkflowOrchestrationService | None = getattr(
        request.app.state, "workflow_orchestration_service", None
    )
    if service is None:
        raise ServiceUnavailableError("Workflow orchestration service is not initialized.")
    return service


def get_ai_planning_service(request: Request) -> GovernedAIPlanningService:
    """Resolve the initialized governed AI analytical planning service from app state."""
    service: GovernedAIPlanningService | None = getattr(
        request.app.state, "ai_planning_service", None
    )
    if service is None:
        raise ServiceUnavailableError("AI planning service is not initialized.")
    return service


def get_session_factory(request: Request) -> sessionmaker[Session]:
    """Resolve the initialized SQLAlchemy session factory for write-locked units of work."""
    session_factory: sessionmaker[Session] | None = getattr(
        request.app.state, "session_factory", None
    )
    if session_factory is None:
        raise ServiceUnavailableError("Database session factory is not initialized.")
    return session_factory
