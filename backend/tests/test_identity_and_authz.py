"""Automated tests for development identity, provisioning, authorization, and `/api/v1/me`."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from analystflow.__main__ import run_provision_dev_identity
from analystflow.core.config import Settings
from analystflow.core.errors import (
    AccountDisabledError,
    AuthenticationError,
    AuthorizationDeniedError,
    IdentityConflictError,
    ServiceUnavailableError,
)
from analystflow.domain.identity import (
    AuthenticatedUser,
    IdentityRequestContext,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.services.authorization import require_authorized
from analystflow.services.identity_bootstrap import (
    bootstrap_development_identity,
    provision_development_identity,
)
from analystflow.services.identity_provider import (
    DEV_LOOPBACK_ISSUER,
    DevelopmentLoopbackIdentityProvider,
)

pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.regression]


def _setup_migrated_db(tmp_path: Path, name: str = "identity.db") -> tuple[str, Settings]:
    db_file = tmp_path / name
    db_url = f"sqlite:///{db_file.as_posix()}"
    settings = Settings(app_env="test", database_url=SecretStr(db_url))
    upgrade_database(db_url)
    return db_url, settings


def test_dev_identity_provisioning_idempotency_conflict_and_disabled_preservation(
    tmp_path: Path,
) -> None:
    """Verify provisioning, idempotency, conflict rejection, and disabled status retention."""
    db_url, settings = _setup_migrated_db(tmp_path)
    engine = create_database_engine(db_url)
    try:
        factory = create_session_factory(engine)

        first = provision_development_identity(factory, settings)
        assert first.outcome == "created"
        assert first.user_id == settings.dev_user_id
        assert first.account_status == "active"

        # Repeated provisioning creates zero duplicate rows.
        second = provision_development_identity(factory, settings)
        assert second.outcome == "existing"

        with session_scope(factory) as session:
            user_count = session.scalar(select(func.count()).select_from(UserModel))
            ident_count = session.scalar(select(func.count()).select_from(UserIdentityModel))
            assert user_count == 1
            assert ident_count == 1

            # Disable the account; repeated provisioning must NOT silently reactivate it.
            user = session.get(UserModel, settings.dev_user_id)
            assert user is not None
            user.status = "disabled"

        third = provision_development_identity(factory, settings)
        assert third.outcome == "existing_disabled"
        assert third.account_status == "disabled"

        # Non-development provisioning must fail closed.
        staging_cfg = Settings.model_construct(
            app_env="staging",
            backend_host="127.0.0.1",
            auth_mode="oidc_bff",
            dev_auth_bypass=False,
        )
        with pytest.raises(RuntimeError, match="restricted strictly"):
            provision_development_identity(factory, staging_cfg)

        # Unlinked existing user_id triggers IdentityConflictError cleanly.
        conflict_settings = Settings(
            app_env="test",
            database_url=SecretStr(db_url),
            dev_user_id=str(uuid.uuid4()),
        )
        with session_scope(factory) as session:
            session.add(
                UserModel(
                    id=conflict_settings.dev_user_id,
                    status="active",
                    display_name="Existing Unlinked User",
                    row_version=1,
                )
            )
        with pytest.raises(IdentityConflictError):
            provision_development_identity(factory, conflict_settings)

        # Mismatched existing identity mapping (issuer/subject bound to a different user_id).
        other_user_id = str(uuid.uuid4())
        mismatched_settings = Settings(
            app_env="test",
            database_url=SecretStr(db_url),
            dev_user_id=str(uuid.uuid4()),
        )
        with session_scope(factory) as session:
            session.add(
                UserModel(
                    id=other_user_id,
                    status="active",
                    display_name="Mismatched Owner",
                    row_version=1,
                )
            )
            session.flush()
            session.add(
                UserIdentityModel(
                    id=str(uuid.uuid4()),
                    user_id=other_user_id,
                    issuer=DEV_LOOPBACK_ISSUER,
                    subject=mismatched_settings.dev_user_id,
                    auth_method="development_loopback",
                    is_primary=True,
                )
            )
        with pytest.raises(IdentityConflictError, match="conflicting user_id"):
            provision_development_identity(factory, mismatched_settings)
    finally:
        engine.dispose()


def test_bootstrap_cli_fails_when_unmigrated_and_succeeds_after_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify CLI provisioning blocks unmigrated DB and runs cleanly inside runtime root."""
    runtime_root = tmp_path / "AnalystFlowAI"
    db_file = runtime_root / "database" / "cli_boot.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("LOCAL_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("DATABASE_URL", db_url)

    with pytest.raises(ServiceUnavailableError, match="migrations must reach head"):
        bootstrap_development_identity()

    upgrade_database(db_url, allow_test_db_path=True)
    exit_code = run_provision_dev_identity()
    assert exit_code == 0
    stdout = capsys.readouterr().out
    assert "outcome=created" in stdout
    assert "cli_boot.db" not in stdout


def test_me_endpoint_resolution_header_spoofing_host_validation_and_error_states(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify `/api/v1/me` enforces provisioning, account status, headers, and host bounds."""
    db_url, settings = _setup_migrated_db(tmp_path)

    # Unprovisioned DB -> 401 UNAUTHORIZED (no auto-provisioning on HTTP request).
    app_unprov = create_app(settings)
    with TestClient(app_unprov) as client:
        unprov_resp = client.get("/api/v1/me")
        assert unprov_resp.status_code == 401
        assert unprov_resp.json()["code"] == "UNAUTHORIZED"

    # Provision single synthetic development user.
    engine = create_database_engine(db_url)
    try:
        provision_development_identity(create_session_factory(engine), settings)
    finally:
        engine.dispose()

    app = create_app(settings)
    with TestClient(app) as client:
        ok_resp = client.get("/api/v1/me")
        assert ok_resp.status_code == 200
        assert ok_resp.json() == {
            "user_id": settings.dev_user_id,
            "display_name": "Local Development Analyst",
            "status": "active",
            "auth_mode": "development_loopback",
            "hosted_auth_implemented": False,
        }
        assert "issuer" not in ok_resp.json()
        assert "subject" not in ok_resp.json()
        assert "configured_workspace_id" not in ok_resp.json()
        assert "X-Request-ID" in ok_resp.headers
        assert str(tmp_path) not in ok_resp.text

        # Missing identity provider on app.state returns safe HTTP 503.
        saved_provider = app.state.identity_provider
        app.state.identity_provider = None
        no_prov = client.get("/api/v1/me")
        assert no_prov.status_code == 503
        assert no_prov.json()["code"] == "SERVICE_UNAVAILABLE"
        app.state.identity_provider = saved_provider

        # Spoofed identity headers CANNOT change resolved principal.
        spoofed_user_id = str(uuid.uuid4())
        spoofed = client.get(
            "/api/v1/me",
            headers={
                "X-User-ID": spoofed_user_id,
                "X-Workspace-ID": str(uuid.uuid4()),
                "X-Role": "admin",
                "X-Forwarded-For": "203.0.113.42",
                "Cookie": "session=forged-cookie-token",
            },
        )
        assert spoofed.status_code == 200
        assert spoofed.json()["user_id"] == settings.dev_user_id
        assert spoofed.json()["user_id"] != spoofed_user_id

        # Arbitrary Authorization bearer header is rejected with 401.
        bearer_secret = "secret-forged-jwt-token-xyz"  # noqa: S105
        rejected_bearer = client.get(
            "/api/v1/me",
            headers={"Authorization": f"Bearer {bearer_secret}"},
        )
        assert rejected_bearer.status_code == 401
        assert rejected_bearer.json()["code"] == "UNAUTHORIZED"
        assert bearer_secret not in rejected_bearer.text

        # Untrusted Host header is rejected with 400 (DNS rebinding guard).
        bad_host = client.get("/api/v1/me", headers={"Host": "evil.example.com"})
        assert bad_host.status_code == 400

    # Disabled user receives 403 ACCOUNT_DISABLED cleanly.
    engine2 = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine2)) as session:
            dev_user = session.get(UserModel, settings.dev_user_id)
            assert dev_user is not None
            dev_user.status = "disabled"
    finally:
        engine2.dispose()

    with TestClient(app) as client:
        disabled_resp = client.get("/api/v1/me")
        assert disabled_resp.status_code == 403
        assert disabled_resp.json()["code"] == "ACCOUNT_DISABLED"

    # Unmigrated database fails cleanly with 503 SERVICE_UNAVAILABLE.
    unmigrated_url = f"sqlite:///{(tmp_path / 'empty_unmigrated.db').as_posix()}"
    unmigrated_app = create_app(Settings(app_env="test", database_url=SecretStr(unmigrated_url)))
    with TestClient(unmigrated_app) as client:
        unmig_resp = client.get("/api/v1/me")
        assert unmig_resp.status_code == 503
        assert unmig_resp.json()["code"] == "SERVICE_UNAVAILABLE"

    captured_logs = capsys.readouterr().out
    assert bearer_secret not in captured_logs
    assert "forged-cookie-token" not in captured_logs
    assert spoofed_user_id not in captured_logs


def test_mutation_security_middleware_blocks_cross_origin_and_simple_forms(tmp_path: Path) -> None:
    """Verify state-changing requests reject disallowed origins, cross-site fetches, and forms."""
    _, settings = _setup_migrated_db(tmp_path, "mutation_sec.db")
    app = create_app(settings)
    side_effect_called = False

    @app.post("/api/v1/_test-mutation")
    def _mutation_probe() -> dict[str, bool]:
        nonlocal side_effect_called
        side_effect_called = True
        return {"ok": True}

    with TestClient(app) as client:
        # Cross-origin POST blocked before route executes.
        bad_origin = client.post(
            "/api/v1/_test-mutation",
            json={"k": "v"},
            headers={"Origin": "https://evil.example.com"},
        )
        assert bad_origin.status_code == 403
        assert bad_origin.json()["code"] == "ORIGIN_NOT_ALLOWED"
        assert "X-Request-ID" in bad_origin.headers
        assert side_effect_called is False

        # Null origin blocked.
        null_origin = client.post(
            "/api/v1/_test-mutation",
            json={"k": "v"},
            headers={"Origin": "null"},
        )
        assert null_origin.status_code == 403
        assert side_effect_called is False

        # Cross-origin Referer without Origin blocked.
        bad_referer = client.post(
            "/api/v1/_test-mutation",
            json={"k": "v"},
            headers={"Referer": "https://evil.example.com/attack.html"},
        )
        assert bad_referer.status_code == 403
        assert side_effect_called is False

        # Sec-Fetch-Site: cross-site blocked even without Origin mismatch.
        sec_fetch = client.post(
            "/api/v1/_test-mutation",
            json={"k": "v"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert sec_fetch.status_code == 403
        assert sec_fetch.json()["code"] == "CROSS_SITE_REQUEST_BLOCKED"
        assert side_effect_called is False

        # Simple form and plain-text media types rejected with 415.
        for media_type in (
            "application/x-www-form-urlencoded",
            "multipart/form-data; boundary=abc",
            "text/plain",
        ):
            form_resp = client.post(
                "/api/v1/_test-mutation",
                content="payload=bad",
                headers={"Content-Type": media_type, "Origin": "http://127.0.0.1:3000"},
            )
            assert form_resp.status_code == 415
            assert form_resp.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"
            assert side_effect_called is False

        # Allowed frontend origin + application/json succeeds cleanly.
        ok_mut = client.post(
            "/api/v1/_test-mutation",
            json={"k": "v"},
            headers={"Origin": "http://127.0.0.1:3000"},
        )
        assert ok_mut.status_code == 200
        assert side_effect_called is True


def test_authorization_policy_ownership_and_deny_by_default_across_two_users() -> None:
    """Verify independent ownership, active status, and permission checks across two users."""
    user_one_id = str(uuid.uuid4())
    user_two_id = str(uuid.uuid4())
    ws_one_id = str(uuid.uuid4())
    ws_two_id = str(uuid.uuid4())

    user_one = AuthenticatedUser(
        user_id=user_one_id,
        issuer=DEV_LOOPBACK_ISSUER,
        subject=user_one_id,
        display_name="Synthetic Analyst One",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=ws_one_id,
    )
    user_two = AuthenticatedUser(
        user_id=user_two_id,
        issuer=DEV_LOOPBACK_ISSUER,
        subject=user_two_id,
        display_name="Synthetic Analyst Two",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=ws_two_id,
    )
    disabled_user = AuthenticatedUser(
        user_id=user_one_id,
        issuer=DEV_LOOPBACK_ISSUER,
        subject=user_one_id,
        display_name="Disabled User",
        status="disabled",
        auth_mode="development_loopback",
        configured_workspace_id=ws_one_id,
    )

    owned_ctx = ResourceOwnershipContext(
        owner_user_id=user_one_id,
        workspace_id=ws_one_id,
        require_workspace_match=True,
    )

    # Owner permitted.
    require_authorized(user_one, Permission.PROJECT_READ, ownership=owned_ctx)

    # Second distinct synthetic user denied.
    with pytest.raises(AuthorizationDeniedError):
        require_authorized(user_two, Permission.PROJECT_READ, ownership=owned_ctx)

    # Missing identity -> 401 AuthenticationError.
    with pytest.raises(AuthenticationError):
        require_authorized(None, Permission.PROJECT_READ, ownership=owned_ctx)

    # Disabled user -> 403 AccountDisabledError.
    with pytest.raises(AccountDisabledError):
        require_authorized(disabled_user, Permission.PROJECT_READ, ownership=owned_ctx)

    # Missing ownership context -> denied.
    with pytest.raises(AuthorizationDeniedError):
        require_authorized(
            user_one,
            Permission.PROJECT_READ,
            ownership=ResourceOwnershipContext(owner_user_id=None),
        )

    # Missing user workspace context when require_workspace_match=True -> denied.
    user_no_ws = AuthenticatedUser(
        user_id=user_one_id,
        issuer=DEV_LOOPBACK_ISSUER,
        subject=user_one_id,
        display_name="No Workspace User",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=None,
    )
    with pytest.raises(AuthorizationDeniedError):
        require_authorized(user_no_ws, Permission.PROJECT_READ, ownership=owned_ctx)

    # Workspace mismatch -> denied.
    with pytest.raises(AuthorizationDeniedError):
        require_authorized(
            user_one,
            Permission.PROJECT_READ,
            ownership=ResourceOwnershipContext(
                owner_user_id=user_one_id,
                workspace_id=ws_two_id,
                require_workspace_match=True,
            ),
        )

    # Unknown or wildcard permissions -> denied.
    for bad_perm in ("*", "admin:*", "unknown:action", ""):
        with pytest.raises(AuthorizationDeniedError):
            require_authorized(user_one, bad_perm)


def test_dev_provider_blocks_non_loopback_and_non_dev_modes() -> None:
    """Verify development provider rejects non-dev environments and non-loopback configs."""
    settings = Settings(app_env="test")
    assert settings.auth_mode == "development_loopback"

    constructed_non_loopback = Settings.model_construct(
        app_env="development",
        backend_host="0.0.0.0",  # noqa: S104
        backend_port=8000,
        auth_mode="development_loopback",
        dev_auth_bypass=True,
        ai_provider="mock",
    )
    with pytest.raises(AuthenticationError):
        DevelopmentLoopbackIdentityProvider(constructed_non_loopback).authenticate_request(
            IdentityRequestContext()
        )

    constructed_oidc = Settings.model_construct(
        app_env="development",
        backend_host="127.0.0.1",
        backend_port=8000,
        auth_mode="oidc_bff",
        dev_auth_bypass=False,
        ai_provider="mock",
    )
    with pytest.raises(AuthenticationError):
        DevelopmentLoopbackIdentityProvider(constructed_oidc).authenticate_request(
            IdentityRequestContext()
        )
