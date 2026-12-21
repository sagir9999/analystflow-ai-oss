"""Explicit, idempotent, transactional provisioning for the local development identity."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from analystflow.core.config import LOOPBACK_HOSTS, Settings, load_settings
from analystflow.core.errors import IdentityConflictError, ServiceUnavailableError
from analystflow.core.logging import get_logger
from analystflow.infrastructure.database import (
    check_database_readiness,
    create_database_engine,
    create_session_factory,
    initialize_local_database_runtime,
    session_scope,
)
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.identity_repository import IdentityRepository
from analystflow.services.identity_provider import DEV_LOOPBACK_ISSUER

DEV_DISPLAY_NAME = "Local Development Analyst"
ProvisioningOutcome = Literal["created", "existing", "existing_disabled"]
_logger = get_logger("analystflow.identity.bootstrap")


@dataclass(frozen=True, slots=True)
class ProvisioningResult:
    """Outcome summary of explicit development identity provisioning."""

    outcome: ProvisioningOutcome
    user_id: str
    issuer: str
    subject: str
    account_status: str


def provision_development_identity(
    session_factory: sessionmaker[Session], settings: Settings
) -> ProvisioningResult:
    """Idempotently provision the single configured synthetic local development user."""
    if (
        settings.app_env not in ("development", "test")
        or settings.auth_mode != "development_loopback"
        or not settings.dev_auth_bypass
        or settings.backend_host.strip().lower() not in LOOPBACK_HOSTS
    ):
        raise RuntimeError(
            "Development identity provisioning is restricted strictly to local loopback dev mode."
        )

    subject = settings.dev_user_id
    user_id = settings.dev_user_id

    try:
        with session_scope(session_factory) as session:
            repo = IdentityRepository(session)
            existing_identity = repo.get_identity_by_issuer_subject(
                issuer=DEV_LOOPBACK_ISSUER, subject=subject
            )
            existing_user = repo.get_user_by_id(user_id)

            if existing_identity is not None:
                if existing_identity.user_id != user_id:
                    raise IdentityConflictError(
                        "Existing development identity mapping points to a conflicting user_id."
                    )
                account_status = existing_identity.user.status
                outcome: ProvisioningOutcome = (
                    "existing_disabled" if account_status == "disabled" else "existing"
                )
                _logger.info(
                    "dev_identity_provisioned",
                    outcome=outcome,
                    user_id=user_id,
                    account_status=account_status,
                )
                return ProvisioningResult(
                    outcome=outcome,
                    user_id=user_id,
                    issuer=DEV_LOOPBACK_ISSUER,
                    subject=subject,
                    account_status=account_status,
                )

            if existing_user is not None:
                raise IdentityConflictError(
                    "Configured dev_user_id already exists without expected development identity."
                )

            user = UserModel(
                id=user_id,
                status="active",
                display_name=DEV_DISPLAY_NAME,
                email=None,
                row_version=1,
            )
            identity = UserIdentityModel(
                id=str(uuid.uuid4()),
                user_id=user_id,
                issuer=DEV_LOOPBACK_ISSUER,
                subject=subject,
                auth_method="development_loopback",
                is_primary=True,
            )
            repo.add_user_and_identity(user=user, identity=identity)
    except IntegrityError as exc:
        # Handle concurrent provisioning race cleanly without duplicate/partial state.
        with session_scope(session_factory) as verify_session:
            repo = IdentityRepository(verify_session)
            raced = repo.get_identity_by_issuer_subject(issuer=DEV_LOOPBACK_ISSUER, subject=subject)
            if raced is not None and raced.user_id == user_id:
                raced_status = raced.user.status
                raced_outcome: ProvisioningOutcome = (
                    "existing_disabled" if raced_status == "disabled" else "existing"
                )
                return ProvisioningResult(
                    outcome=raced_outcome,
                    user_id=user_id,
                    issuer=DEV_LOOPBACK_ISSUER,
                    subject=subject,
                    account_status=raced_status,
                )
        raise IdentityConflictError("Concurrent identity provisioning conflict detected.") from exc

    _logger.info(
        "dev_identity_provisioned",
        outcome="created",
        user_id=user_id,
        account_status="active",
    )
    return ProvisioningResult(
        outcome="created",
        user_id=user_id,
        issuer=DEV_LOOPBACK_ISSUER,
        subject=subject,
        account_status="active",
    )


def bootstrap_development_identity(
    settings: Settings | None = None,
    *,
    allow_test_db_path: bool = False,
) -> ProvisioningResult:
    """Validate runtime DB readiness and provision the single local development identity."""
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
                "Database migrations must reach head revision before provisioning identity."
            )
        session_factory = create_session_factory(engine)
        return provision_development_identity(session_factory, active_settings)
    finally:
        engine.dispose()
