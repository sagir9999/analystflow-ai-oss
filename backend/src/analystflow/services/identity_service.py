"""Application identity resolution and readiness verification services."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from analystflow.core.config import Settings
from analystflow.core.errors import (
    AccountDisabledError,
    AuthenticationError,
    ServiceUnavailableError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.identity import AuthenticatedUser, IdentityPrincipal
from analystflow.infrastructure.database import create_session_factory
from analystflow.repositories.identity_repository import IdentityRepository
from analystflow.repositories.workspace_project_repository import WorkspaceRepository
from analystflow.services.identity_provider import DEV_LOOPBACK_ISSUER

AuthReadinessState = Literal[
    "development_loopback_ready",
    "development_identity_missing",
    "account_disabled",
    "unavailable",
    "not_initialized",
    "error",
]
WorkspaceReadinessState = Literal[
    "ready",
    "workspace_missing",
    "suspended",
    "unavailable",
    "not_initialized",
    "error",
]
_logger = get_logger("analystflow.identity.service")


def resolve_authenticated_user(
    session: Session,
    principal: IdentityPrincipal,
) -> AuthenticatedUser:
    """Resolve and verify persistent `users`, `user_identities`, and owned `workspaces`."""
    repo = IdentityRepository(session)
    ws_repo = WorkspaceRepository(session)
    try:
        identity = repo.get_identity_by_issuer_subject(
            issuer=principal.issuer,
            subject=principal.subject,
        )
        if identity is None or identity.user is None:
            _logger.warning("identity_not_provisioned", auth_mode=principal.auth_mode)
            raise AuthenticationError("Authenticated identity is not provisioned.")

        user = identity.user
        if user.status != "active":
            _logger.warning(
                "account_disabled_rejected", user_id=user.id, auth_mode=principal.auth_mode
            )
            raise AccountDisabledError("User account is disabled.")

        verified_workspace = ws_repo.get_personal_workspace_for_owner(user.id)
    except SQLAlchemyError as exc:
        _logger.error("identity_store_query_failed", error_category=type(exc).__name__)
        raise ServiceUnavailableError(
            "Identity persistence store is unavailable or unmigrated."
        ) from exc

    verified_workspace_id = (
        verified_workspace.id
        if verified_workspace is not None and verified_workspace.status == "active"
        else None
    )

    return AuthenticatedUser(
        user_id=user.id,
        issuer=identity.issuer,
        subject=identity.subject,
        display_name=user.display_name,
        status="active",
        auth_mode=principal.auth_mode,
        configured_workspace_id=verified_workspace_id,
    )


def check_dev_identity_readiness(engine: Engine, settings: Settings) -> AuthReadinessState:
    """Inspect configured development identity readiness cleanly on an already-migrated DB."""
    if settings.auth_mode != "development_loopback":
        return "unavailable"

    session_factory = create_session_factory(engine)
    session = session_factory()
    try:
        repo = IdentityRepository(session)
        identity = repo.get_identity_by_issuer_subject(
            issuer=DEV_LOOPBACK_ISSUER,
            subject=settings.dev_user_id,
        )
        if identity is None or identity.user is None:
            return "development_identity_missing"
        if identity.user.status != "active":
            return "account_disabled"
        return "development_loopback_ready"
    except SQLAlchemyError:
        return "unavailable"
    finally:
        session.close()


def check_dev_workspace_readiness(engine: Engine, settings: Settings) -> WorkspaceReadinessState:
    """Inspect whether the local development user owns an active personal workspace."""
    if settings.auth_mode != "development_loopback":
        return "unavailable"

    session_factory = create_session_factory(engine)
    session = session_factory()
    try:
        workspace = WorkspaceRepository(session).get_personal_workspace_for_owner(
            settings.dev_user_id
        )
        if workspace is None:
            return "workspace_missing"
        if workspace.status != "active":
            return "suspended"
        return "ready"
    except SQLAlchemyError:
        return "unavailable"
    finally:
        session.close()
