"""Tests for `/health/live` and `/health/ready` operational endpoints with DB & dev auth."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from analystflow.core.config import Settings
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    stamp_database,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_liveness_returns_200_independently_of_database_state(tmp_path: Path) -> None:
    """Verify `/health/live` succeeds even when DB is unmigrated/missing and leaks zero secrets."""
    secret_val = "secret-health-token-999"  # noqa: S105
    missing_db = tmp_path / "uninitialized_live_only.db"
    settings = Settings(
        app_env="test",
        database_url=SecretStr(f"sqlite:///{missing_db.as_posix()}"),
        oidc_client_secret=SecretStr(secret_val),
        session_secret=SecretStr(secret_val),
        ai_api_key=SecretStr(secret_val),
    )
    app = create_app(settings)

    with TestClient(app) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")

    assert live.status_code == 200
    assert live.json() == {
        "status": "live",
        "service": "analystflow-ai-api",
        "version": "0.1.0",
    }
    assert ready.status_code == 503
    assert ready.json()["components"]["database"] == "unavailable"
    assert ready.json()["components"]["auth"] == "unavailable"
    assert not missing_db.exists()
    assert secret_val not in live.text
    assert str(tmp_path) not in ready.text
    assert "database_url" not in live.text


def test_readiness_returns_200_when_migrated_and_provisioned(
    tmp_path: Path,
) -> None:
    """Verify `/health/ready` reports foundation readiness cleanly once DB+dev identity ready."""
    db_file = tmp_path / "ready.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    settings = Settings(app_env="test", database_url=SecretStr(db_url))
    upgrade_database(db_url)

    # Migrated DB without provisioned dev identity must still return 503.
    unprovisioned_app = create_app(settings)
    with TestClient(unprovisioned_app) as client:
        missing_auth = client.get("/health/ready")
        assert missing_auth.status_code == 503
        assert missing_auth.json()["foundation_ready"] is False
        assert missing_auth.json()["components"]["database"] == "ready"
        assert missing_auth.json()["components"]["auth"] == "development_identity_missing"
        assert missing_auth.json()["components"]["workspace"] == "unavailable"

    engine = create_database_engine(db_url)
    try:
        provision_development_identity(create_session_factory(engine), settings)
    finally:
        engine.dispose()

    # Identity provisioned without personal workspace must return 503 workspace_missing.
    missing_ws_app = create_app(settings)
    with TestClient(missing_ws_app) as client:
        missing_ws = client.get("/health/ready")
        assert missing_ws.status_code == 503
        assert missing_ws.json()["foundation_ready"] is False
        assert missing_ws.json()["components"]["auth"] == "development_loopback_ready"
        assert missing_ws.json()["components"]["workspace"] == "workspace_missing"

    engine_ws = create_database_engine(db_url)
    try:
        provision_development_workspace(create_session_factory(engine_ws), settings)
    finally:
        engine_ws.dispose()

    app = create_app(settings)
    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "foundation_ready",
        "service": "analystflow-ai-api",
        "version": "0.1.0",
        "foundation_ready": True,
        "full_product_ready": False,
        "components": {
            "configuration": "ready",
            "database": "ready",
            "migrations": "current",
            "auth": "development_loopback_ready",
            "workspace": "ready",
            "hosted_auth": "not_implemented",
            "worker": "not_implemented",
            "ai_provider": "mock_uninitialized",
        },
    }
    assert str(tmp_path) not in response.text
    assert app.state.engine is None
    assert app.state.session_factory is None
    assert app.state.lifespan_ready is False

    # Disabled development user and suspended workspace both fail readiness cleanly (503).
    from analystflow.infrastructure.database import session_scope
    from analystflow.repositories.identity_models import UserModel
    from analystflow.repositories.workspace_project_models import WorkspaceModel

    engine_mod = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine_mod)) as session:
            ws = session.get(WorkspaceModel, settings.dev_workspace_id)
            assert ws is not None
            ws.status = "suspended"
    finally:
        engine_mod.dispose()

    with TestClient(create_app(settings)) as client:
        sus_ready = client.get("/health/ready")
        assert sus_ready.status_code == 503
        assert sus_ready.json()["components"]["workspace"] == "suspended"

    engine2 = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine2)) as session:
            user = session.get(UserModel, settings.dev_user_id)
            assert user is not None
            user.status = "disabled"
    finally:
        engine2.dispose()

    disabled_app = create_app(settings)
    with TestClient(disabled_app) as client:
        assert client.get("/health/live").status_code == 200
        dis_ready = client.get("/health/ready")
        assert dis_ready.status_code == 503
        assert dis_ready.json()["foundation_ready"] is False
        assert dis_ready.json()["components"]["auth"] == "account_disabled"


def test_readiness_returns_503_for_unmigrated_outdated_or_uninitialized_states(
    tmp_path: Path,
) -> None:
    """Verify `/health/ready` returns 503 for uninitialized, error, or outdated DB states."""
    db_file = tmp_path / "migration_check.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    db_file.touch()

    app = create_app(Settings(app_env="test", database_url=SecretStr(db_url)))
    uninit_client = TestClient(app)

    uninitialized = uninit_client.get("/health/ready")
    assert uninitialized.status_code == 503
    assert uninitialized.json()["status"] == "not_ready"
    assert uninitialized.json()["foundation_ready"] is False
    assert uninitialized.json()["components"]["configuration"] == "not_initialized"
    assert uninitialized.json()["components"]["database"] == "not_initialized"
    assert uninitialized.json()["components"]["auth"] == "not_initialized"

    app.state.startup_error = "SimulatedError"
    failed = uninit_client.get("/health/ready")
    assert failed.status_code == 503
    assert failed.json()["components"]["configuration"] == "error"
    assert failed.json()["components"]["database"] == "error"
    assert failed.json()["components"]["auth"] == "error"

    app2 = create_app(Settings(app_env="test", database_url=SecretStr(db_url)))
    with TestClient(app2) as client:
        missing_rev = client.get("/health/ready")
        assert missing_rev.status_code == 503
        assert missing_rev.json()["components"]["database"] == "migration_required"
        assert missing_rev.json()["components"]["migrations"] == "required"

        # Simulate outdated revision stamp (e.g., stuck at 0001_initial_schema).
        stamp_database(db_url, "0001_initial_schema")
        stale_rev = client.get("/health/ready")
        assert stale_rev.status_code == 503
        assert stale_rev.json()["components"]["database"] == "migration_required"
        assert stale_rev.json()["components"]["migrations"] == "required"

        def _broken_connect() -> object:
            raise OSError("C:\\secret\\local\\disk\\failure")

        app2.state.engine.connect = _broken_connect
        assert client.get("/health/live").status_code == 200
        outage = client.get("/health/ready")
        assert outage.status_code == 503
        assert outage.json()["components"]["database"] == "unavailable"
        assert "C:\\secret" not in outage.text
