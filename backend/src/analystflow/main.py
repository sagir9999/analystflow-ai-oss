"""FastAPI application factory and lifespan management for AnalystFlow AI."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine
from starlette.middleware.trustedhost import TrustedHostMiddleware

from analystflow.api.health import health_router
from analystflow.api.strict_json_middleware import StrictCanonicalJsonMiddleware
from analystflow.api.v1.router import api_v1_router
from analystflow.core.config import Settings, get_repo_root, load_settings
from analystflow.core.errors import register_exception_handlers
from analystflow.core.logging import configure_logging, get_logger
from analystflow.core.middleware import (
    LocalMutationSecurityMiddleware,
    RequestContextMiddleware,
    StreamingUploadSizeLimitMiddleware,
)
from analystflow.infrastructure.database import (
    DatabaseReadinessResult,
    check_database_readiness,
    create_database_engine,
    create_session_factory,
    get_expected_head_revision,
    initialize_local_database_runtime,
)
from analystflow.services.ai_conversation_service import AIConversationService
from analystflow.services.ai_planning_service import GovernedAIPlanningService
from analystflow.services.analytical_execution_service import AnalyticalExecutionService
from analystflow.services.dataset_ingestion_service import DatasetIngestionService
from analystflow.services.dataset_lifecycle_service import DatasetLifecycleService
from analystflow.services.identity_provider import (
    DevelopmentLoopbackIdentityProvider,
    IdentityProvider,
)
from analystflow.services.identity_service import (
    check_dev_identity_readiness,
    check_dev_workspace_readiness,
)
from analystflow.services.preprocessing_service import GovernedPreprocessingService
from analystflow.services.profiling_service import DatasetProfilingService
from analystflow.services.storage_lifecycle_service import StorageLifecycleService
from analystflow.services.workflow_orchestration_service import WorkflowOrchestrationService
from analystflow.storage import LocalFilesystemStorageAdapter, StorageError

_logger = get_logger("analystflow.app")


def _initialize_database_resources(
    settings: Settings,
) -> tuple[Engine, object, str, DatabaseReadinessResult]:
    """Run synchronous local DB runtime validation and engine construction off the event loop."""
    db_url = settings.get_database_url()
    initialize_local_database_runtime(
        db_url,
        runtime_root=settings.resolved_runtime_root,
        min_free_disk_gb=settings.min_free_disk_guard_gb,
        allow_outside_runtime_root=(settings.app_env == "test"),
    )
    expected_revision = get_expected_head_revision()
    engine = create_database_engine(
        db_url,
        busy_timeout_ms=settings.database_busy_timeout_ms,
        enable_wal=settings.database_enable_wal,
    )
    session_factory = create_session_factory(engine)
    db_status = check_database_readiness(engine, expected_revision=expected_revision)
    return engine, session_factory, expected_revision, db_status


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage explicit application startup, database engine lifecycle, and clean disposal."""
    settings: Settings = app.state.settings
    engine: Engine | None = None
    try:
        settings.validate_startup_policy()
        engine, session_factory, expected_revision, db_status = await anyio.to_thread.run_sync(
            _initialize_database_resources, settings
        )
        auth_state = (
            await anyio.to_thread.run_sync(check_dev_identity_readiness, engine, settings)
            if db_status.status == "ready"
            else "unavailable"
        )
        workspace_state = (
            await anyio.to_thread.run_sync(check_dev_workspace_readiness, engine, settings)
            if db_status.status == "ready" and auth_state == "development_loopback_ready"
            else "unavailable"
        )

        session_factory = create_session_factory(engine)
        storage_service: StorageLifecycleService | None = None
        dataset_service: DatasetIngestionService | None = None
        dataset_lifecycle_service: DatasetLifecycleService | None = None
        profiling_service: DatasetProfilingService | None = None
        preprocessing_service: GovernedPreprocessingService | None = None
        analytical_execution_service: AnalyticalExecutionService | None = None
        ai_conversation_service: AIConversationService | None = None
        workflow_orchestration_service: WorkflowOrchestrationService | None = None
        ai_planning_service: GovernedAIPlanningService | None = None
        if db_status.status == "ready":
            ai_conversation_service = AIConversationService(
                settings=settings,
                session_factory=session_factory,
            )
            workflow_orchestration_service = WorkflowOrchestrationService(
                settings=settings,
                session_factory=session_factory,
            )
            ai_planning_service = GovernedAIPlanningService(
                settings=settings,
                session_factory=session_factory,
                workflow_orchestration_service=workflow_orchestration_service,
            )
            try:
                adapter = LocalFilesystemStorageAdapter.from_settings(
                    settings, repo_root=get_repo_root()
                )
                await anyio.to_thread.run_sync(adapter.initialize)
                storage_service = StorageLifecycleService(
                    session_factory=session_factory, adapter=adapter
                )
                dataset_service = DatasetIngestionService(
                    settings=settings,
                    session_factory=session_factory,
                    adapter=adapter,
                    storage_lifecycle=storage_service,
                )
                dataset_lifecycle_service = DatasetLifecycleService(
                    session_factory=session_factory,
                    adapter=adapter,
                )
                profiling_service = DatasetProfilingService(
                    settings=settings,
                    session_factory=session_factory,
                    adapter=adapter,
                )
                preprocessing_service = GovernedPreprocessingService(
                    settings=settings,
                    session_factory=session_factory,
                    adapter=adapter,
                    storage_lifecycle=storage_service,
                )
                analytical_execution_service = AnalyticalExecutionService(
                    settings=settings,
                    session_factory=session_factory,
                    adapter=adapter,
                )
            except (StorageError, OSError) as exc:
                _logger.warning(
                    "storage_adapter_startup_skipped",
                    error_category=type(exc).__name__,
                )

        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.storage_lifecycle_service = storage_service
        app.state.dataset_ingestion_service = dataset_service
        app.state.dataset_lifecycle_service = dataset_lifecycle_service
        app.state.profiling_service = profiling_service
        app.state.preprocessing_service = preprocessing_service
        app.state.analytical_execution_service = analytical_execution_service
        app.state.ai_conversation_service = ai_conversation_service
        app.state.workflow_orchestration_service = workflow_orchestration_service
        app.state.ai_planning_service = ai_planning_service
        app.state.expected_db_revision = expected_revision
        app.state.startup_error = None
        app.state.lifespan_ready = True
        _logger.info(
            "app_startup",
            **settings.redacted_summary(),
            database_status=db_status.status,
            database_migration_current=db_status.migration_current,
            auth_status=auth_state,
            workspace_status=workspace_state,
        )
        yield
    except Exception as exc:
        app.state.lifespan_ready = False
        app.state.startup_error = type(exc).__name__
        _logger.error("app_startup_failed", error_category=type(exc).__name__)
        raise
    finally:
        wf_svc = getattr(app.state, "workflow_orchestration_service", None)
        if wf_svc is not None:
            await anyio.to_thread.run_sync(wf_svc.close)
        active_engine = getattr(app.state, "engine", None) or engine
        if active_engine is not None:
            await anyio.to_thread.run_sync(active_engine.dispose)
        app.state.engine = None
        app.state.session_factory = None
        app.state.storage_lifecycle_service = None
        app.state.dataset_ingestion_service = None
        app.state.dataset_lifecycle_service = None
        app.state.profiling_service = None
        app.state.preprocessing_service = None
        app.state.analytical_execution_service = None
        app.state.ai_conversation_service = None
        app.state.workflow_orchestration_service = None
        app.state.ai_planning_service = None
        app.state.lifespan_ready = False
        _logger.info("app_shutdown", app_env=settings.app_env, app_version=settings.app_version)


def create_app(
    settings: Settings | None = None,
    *,
    identity_provider: IdentityProvider | None = None,
) -> FastAPI:
    """Construct an isolated FastAPI application instance with fail-closed policy checks."""
    active_settings = settings or load_settings()
    active_settings.validate_startup_policy()

    configure_logging()

    docs_url = "/docs" if active_settings.openapi_enabled else None
    redoc_url = "/redoc" if active_settings.openapi_enabled else None
    openapi_url = "/openapi.json" if active_settings.openapi_enabled else None

    app = FastAPI(
        title=active_settings.app_name,
        version=active_settings.app_version,
        summary="AnalystFlow AI Backend API (Phase 3.7 Workspace & Project Foundation)",
        description=(
            "Autonomous Analytics. Human Governance. Phase 3.7 adds personal workspace "
            "persistence, Core MVP project creation/listing/retrieval/metadata update with "
            "optimistic row-version concurrency, and database-backed ownership enforcement."
        ),
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=_lifespan,
    )

    app.state.settings = active_settings
    app.state.identity_provider = identity_provider or DevelopmentLoopbackIdentityProvider(
        active_settings
    )
    app.state.lifespan_ready = False
    app.state.startup_error = None
    app.state.engine = None
    app.state.session_factory = None
    app.state.storage_lifecycle_service = None
    app.state.dataset_ingestion_service = None
    app.state.profiling_service = None
    app.state.preprocessing_service = None
    app.state.expected_db_revision = None

    allowed_hosts = ["127.0.0.1", "localhost", "::1", "[::1]"]
    if active_settings.app_env == "test":
        allowed_hosts.append("testserver")

    mutation_origins = list(active_settings.cors_allowed_origins)
    mutation_origins.extend(
        [
            f"http://127.0.0.1:{active_settings.backend_port}",
            f"http://localhost:{active_settings.backend_port}",
        ]
    )

    max_upload_body_bytes = (active_settings.max_upload_size_mb * 1024 * 1024) + (1024 * 1024)
    register_exception_handlers(app)
    # Starlette executes outermost (last-added) middleware first:
    # TrustedHost -> RequestContext -> CORS -> LocalMutation -> StreamingUploadLimit -> Routes.
    app.add_middleware(StrictCanonicalJsonMiddleware)
    app.add_middleware(
        StreamingUploadSizeLimitMiddleware,
        max_upload_body_bytes=max_upload_body_bytes,
    )
    app.add_middleware(
        LocalMutationSecurityMiddleware,
        allowed_origins=mutation_origins,
        max_upload_body_bytes=max_upload_body_bytes,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts, www_redirect=False)

    app.include_router(health_router)
    app.include_router(api_v1_router)

    return app
