"""Explicit, transactional, idempotent provisioning for personal workspaces."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from analystflow.core.config import LOOPBACK_HOSTS, Settings, load_settings
from analystflow.core.errors import (
    AccountDisabledError,
    AuthenticationError,
    IdentityConflictError,
    ServiceUnavailableError,
)
from analystflow.core.logging import get_logger
from analystflow.infrastructure.database import (
    check_database_readiness,
    create_database_engine,
    create_session_factory,
    initialize_local_database_runtime,
    session_scope,
)
from analystflow.repositories.identity_repository import IdentityRepository
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.repositories.workspace_project_repository import WorkspaceRepository

DEFAULT_PERSONAL_WORKSPACE_NAME = "Personal Workspace"
WorkspaceProvisioningOutcome = Literal["created", "existing", "existing_suspended"]
_logger = get_logger("analystflow.workspace.bootstrap")


@dataclass(frozen=True, slots=True)
class WorkspaceProvisioningResult:
    """Outcome summary of explicit personal workspace provisioning."""

    outcome: WorkspaceProvisioningOutcome
    workspace_id: str
    owner_user_id: str
    status: str


def provision_personal_workspace(
    session_factory: sessionmaker[Session],
    *,
    owner_user_id: str,
    workspace_id: str | None = None,
    name: str = DEFAULT_PERSONAL_WORKSPACE_NAME,
) -> WorkspaceProvisioningResult:
    """Idempotently provision the unique personal workspace for an active internal user."""
    target_ws_id = workspace_id or str(uuid.uuid4())

    try:
        with session_scope(session_factory) as session:
            ident_repo = IdentityRepository(session)
            ws_repo = WorkspaceRepository(session)

            owner = ident_repo.get_user_by_id(owner_user_id)
            if owner is None:
                raise AuthenticationError("Cannot provision workspace for unprovisioned user.")
            if owner.status != "active":
                raise AccountDisabledError(
                    "Cannot provision workspace for a disabled user account."
                )

            existing_for_owner = ws_repo.get_personal_workspace_for_owner(owner_user_id)
            if existing_for_owner is not None:
                if workspace_id is not None and existing_for_owner.id != workspace_id:
                    raise IdentityConflictError(
                        "Owner already has a distinct personal workspace assigned."
                    )
                outcome: WorkspaceProvisioningOutcome = (
                    "existing_suspended" if existing_for_owner.status == "suspended" else "existing"
                )
                _logger.info(
                    "personal_workspace_provisioned",
                    outcome=outcome,
                    workspace_id=existing_for_owner.id,
                    owner_user_id=owner_user_id,
                    status=existing_for_owner.status,
                )
                return WorkspaceProvisioningResult(
                    outcome=outcome,
                    workspace_id=existing_for_owner.id,
                    owner_user_id=owner_user_id,
                    status=existing_for_owner.status,
                )

            existing_target = ws_repo.get_by_id(target_ws_id)
            if existing_target is not None:
                raise IdentityConflictError(
                    "Target workspace_id is already owned by another account."
                )

            ws = WorkspaceModel(
                id=target_ws_id,
                owner_user_id=owner_user_id,
                name=name.strip() or DEFAULT_PERSONAL_WORKSPACE_NAME,
                status="active",
                row_version=1,
            )
            ws_repo.add(ws)
    except IntegrityError as exc:
        # Handle concurrent provisioning race cleanly without duplicates.
        with session_scope(session_factory) as verify_session:
            ws_repo = WorkspaceRepository(verify_session)
            raced = ws_repo.get_personal_workspace_for_owner(owner_user_id)
            if raced is not None and (workspace_id is None or raced.id == workspace_id):
                raced_outcome: WorkspaceProvisioningOutcome = (
                    "existing_suspended" if raced.status == "suspended" else "existing"
                )
                return WorkspaceProvisioningResult(
                    outcome=raced_outcome,
                    workspace_id=raced.id,
                    owner_user_id=owner_user_id,
                    status=raced.status,
                )
        raise IdentityConflictError("Concurrent personal workspace conflict detected.") from exc

    _logger.info(
        "personal_workspace_provisioned",
        outcome="created",
        workspace_id=target_ws_id,
        owner_user_id=owner_user_id,
        status="active",
    )
    return WorkspaceProvisioningResult(
        outcome="created",
        workspace_id=target_ws_id,
        owner_user_id=owner_user_id,
        status="active",
    )


def provision_development_workspace(
    session_factory: sessionmaker[Session], settings: Settings
) -> WorkspaceProvisioningResult:
    """Provision the single authorized personal workspace for the local dev user."""
    if (
        settings.app_env not in ("development", "test")
        or settings.auth_mode != "development_loopback"
        or not settings.dev_auth_bypass
        or settings.backend_host.strip().lower() not in LOOPBACK_HOSTS
    ):
        raise RuntimeError(
            "Development workspace provisioning is restricted strictly to local loopback dev mode."
        )

    return provision_personal_workspace(
        session_factory,
        owner_user_id=settings.dev_user_id,
        workspace_id=settings.dev_workspace_id,
        name="Local Development Workspace",
    )


def bootstrap_development_workspace(
    settings: Settings | None = None,
    *,
    allow_test_db_path: bool = False,
) -> WorkspaceProvisioningResult:
    """Validate DB migration readiness and provision the local dev personal workspace."""
    active_settings = settings or load_settings()
    active_settings.validate_startup_policy()

    db_url = active_settings.get_database_url()
    initialize_local_database_runtime(
        db_url,
        runtime_root=active_settings.resolved_runtime_root,
        min_free_disk_gb=active_settings.min_free_disk_guard_gb,
        allow_outside_runtime_root=(allow_test_db_path or active_settings.app_env == "test"),
    )
    engine = create_database_engine(
        db_url,
        busy_timeout_ms=active_settings.database_busy_timeout_ms,
        enable_wal=active_settings.database_enable_wal,
    )
    try:
        readiness = check_database_readiness(engine)
        if readiness.status != "ready":
            raise ServiceUnavailableError(
                "Database migrations must reach head revision before provisioning workspace."
            )
        session_factory = create_session_factory(engine)
        return provision_development_workspace(session_factory, active_settings)
    finally:
        engine.dispose()
