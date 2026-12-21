"""Phase 3.11 comprehensive foundation integration, migration, concurrency, and security tests.

Traceability: DB-MIG-01 (SQLite scope), FR-USR-005, FR-PRJ-001..005, NFR-SEC-002..003,
NFR-SCL-002, NFR-MNT-010, UAT-001 (foundation subset), UAT-019.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.util import CommandError
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from analystflow.__main__ import run_provision_dev_identity, run_provision_dev_workspace
from analystflow.core.config import Settings
from analystflow.domain.workspace_project import ProjectDomain
from analystflow.infrastructure.database import (
    build_alembic_config,
    check_database_readiness,
    create_database_engine,
    create_session_factory,
    get_applied_revision,
    session_scope,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserModel
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace

pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.regression]


def _setup_ready_env(tmp_path: Path, name: str = "phase311.db") -> tuple[str, Settings]:
    db_file = tmp_path / "AnalystFlowAI" / "database" / name
    db_url = f"sqlite:///{db_file.as_posix()}"
    upgrade_database(db_url)
    settings = Settings(
        app_env="test",
        database_url=SecretStr(db_url),
        local_runtime_root=str(tmp_path / "AnalystFlowAI"),
    )
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        provision_development_identity(sf, settings)
        provision_development_workspace(sf, settings)
    finally:
        engine.dispose()
    return db_url, settings


@pytest.mark.migration
def test_sequential_migrations_0001_to_0003_constraints_and_unknown_rev_rejection(
    tmp_path: Path,
) -> None:
    """Verify sequential 0001 -> 0002 -> 0003 migrations, FK/unique checks, and bad revisions."""
    db_file = tmp_path / "AnalystFlowAI" / "database" / "seq_mig.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    upgrade_database(db_url, "0001_initial_schema")
    upgrade_database(db_url, "0002_identity_foundation")

    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0002_identity_foundation"
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, status, display_name, email, row_version, "
                    "created_at, updated_at) VALUES ('00000000-0000-0000-0000-000000000077', "
                    "'active', 'Seq Identity User', NULL, 1, '2026-12-08T10:00:00+00:00', "
                    "'2026-12-08T10:00:00+00:00')"
                )
            )
    finally:
        engine.dispose()

    upgrade_database(db_url, "0003_workspace_project_foundation")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0003_workspace_project_foundation"
        sf = create_session_factory(engine)

        # Unique personal workspace per owner & foreign-key integrity
        with session_scope(sf) as session:
            ws = WorkspaceModel(
                id=str(uuid.uuid4()),
                owner_user_id="00000000-0000-0000-0000-000000000077",
                name="Primary WS",
                status="active",
                row_version=1,
            )
            session.add(ws)

        with pytest.raises(IntegrityError), session_scope(sf) as session:
            session.add(
                WorkspaceModel(
                    id=str(uuid.uuid4()),
                    owner_user_id="00000000-0000-0000-0000-000000000077",
                    name="Duplicate WS",
                    status="active",
                    row_version=1,
                )
            )

        with pytest.raises(IntegrityError), session_scope(sf) as session:
            session.add(
                ProjectModel(
                    id=str(uuid.uuid4()),
                    workspace_id="00000000-0000-0000-0000-ffffffffffff",
                    name="Orphan Project",
                    description=None,
                    domain=ProjectDomain.GENERAL.value,
                    business_objective="Should violate FK",
                    status="draft",
                    row_version=1,
                )
            )

        # Unknown stamped revision in alembic_version fails readiness check safely
        with engine.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = '0099_unsupported_rev'"))
        readiness = check_database_readiness(
            engine, expected_revision="0003_workspace_project_foundation"
        )
        assert readiness.status == "migration_required"
        assert readiness.migration_current is False
    finally:
        engine.dispose()

    cfg = build_alembic_config(database_url=db_url, allow_test_db_path=True)
    with pytest.raises(CommandError):
        command.upgrade(cfg, "nonexistent_revision_xyz")


def test_repeated_dev_provisioning_idempotency_and_readiness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify repeated CLI provisioning remains idempotent without duplicate rows."""
    db_file = tmp_path / "AnalystFlowAI" / "database" / "repro.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("LOCAL_RUNTIME_ROOT", str(tmp_path / "AnalystFlowAI"))
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("APP_ENV", "test")

    upgrade_database(db_url)
    assert run_provision_dev_identity() == 0
    assert run_provision_dev_identity() == 0
    assert run_provision_dev_workspace() == 0
    assert run_provision_dev_workspace() == 0

    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            assert session.execute(select(func.count()).select_from(UserModel)).scalar_one() == 1
            assert (
                session.execute(select(func.count()).select_from(WorkspaceModel)).scalar_one() == 1
            )
    finally:
        engine.dispose()

    app = create_app(Settings(app_env="test", database_url=SecretStr(db_url)))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["foundation_ready"] is True


def test_cursor_pagination_stability_and_concurrent_update_conflict(tmp_path: Path) -> None:
    """Verify keyset pagination order/boundaries/cursor validation and 409 concurrency conflict."""
    _db_url, settings = _setup_ready_env(tmp_path, "pagination_concurrency.db")
    app = create_app(settings)
    headers = {"Origin": "http://127.0.0.1:3000"}

    created_ids: list[str] = []
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # Empty workspace starts cleanly
        empty_page = client.get("/api/v1/projects?limit=2")
        assert empty_page.status_code == 200
        assert empty_page.json() == {"items": [], "cursor": None, "limit": 2, "has_more": False}

        for idx in range(5):
            res = client.post(
                "/api/v1/projects",
                headers=headers,
                json={
                    "name": f"Pagination Item {idx}",
                    "domain": "sales",
                    "business_objective": f"Verify stable pagination ordering item {idx}.",
                },
            )
            assert res.status_code == 201
            created_ids.append(res.json()["id"])

        # Page forward limit=2 -> 2 + 2 + 1 across 3 pages with zero duplicates/omissions
        observed_ids: list[str] = []
        cursor: str | None = None
        pages = 0
        while True:
            query = "/api/v1/projects?limit=2" + (f"&cursor={cursor}" if cursor else "")
            page = client.get(query)
            assert page.status_code == 200
            payload = page.json()
            observed_ids.extend(item["id"] for item in payload["items"])
            pages += 1
            if not payload["has_more"]:
                assert payload["cursor"] is None
                break
            cursor = payload["cursor"]
            assert cursor is not None
            assert pages <= 4

        assert pages == 3
        assert len(observed_ids) == 5
        assert set(observed_ids) == set(created_ids)

        # Tampered/malformed cursor fails cleanly
        bad_cursor = client.get("/api/v1/projects?cursor=not-valid-base64!!!")
        assert bad_cursor.status_code == 422

        # Concurrent conflicting PATCH using expected_row_version=1
        target_id = created_ids[0]

        def _patch_title(new_title: str) -> int:
            worker_app = create_app(settings)
            with TestClient(worker_app, base_url="http://127.0.0.1:8000") as local_client:
                resp = local_client.patch(
                    f"/api/v1/projects/{target_id}",
                    headers=headers,
                    json={"expected_row_version": 1, "name": new_title},
                )
                return resp.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_patch_title, "Concurrent Winner Candidate A")
            f2 = pool.submit(_patch_title, "Concurrent Winner Candidate B")
            statuses = sorted([f1.result(), f2.result()])

        assert statuses == [200, 409]
        final_proj = client.get(f"/api/v1/projects/{target_id}")
        assert final_proj.status_code == 200
        assert final_proj.json()["row_version"] == 2
        assert final_proj.json()["status"] == "draft"


def test_security_rejections_forged_headers_and_account_workspace_suspension(
    tmp_path: Path,
) -> None:
    """Verify invalid origins/headers/statuses fail closed and leave projects table empty."""
    db_url, settings = _setup_ready_env(tmp_path, "sec_matrix.db")
    app = create_app(settings)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # 1. Forged identity headers cannot alter server-resolved dev user
        me = client.get(
            "/api/v1/me",
            headers={
                "X-User-ID": "99999999-9999-9999-9999-999999999999",
                "X-Workspace-ID": "99999999-9999-9999-9999-999999999999",
                "X-Role": "admin",
            },
        )
        assert me.status_code == 200
        assert me.json()["user_id"] == settings.dev_user_id

        # 2. Disallowed Origin, Referer, Sec-Fetch-Site, and Content-Type block writes
        valid_body = {
            "name": "Rejected Security Project",
            "domain": "general",
            "business_objective": "Should never persist.",
        }
        assert (
            client.post(
                "/api/v1/projects",
                headers={"Origin": "https://evil.example.com"},
                json=valid_body,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/projects",
                headers={"Referer": "https://evil.example.com/csrf"},
                json=valid_body,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/projects",
                headers={
                    "Origin": "http://127.0.0.1:3000",
                    "Sec-Fetch-Site": "cross-site",
                },
                json=valid_body,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/projects",
                headers={
                    "Origin": "http://127.0.0.1:3000",
                    "Content-Type": "text/plain",
                },
                content="not json",
            ).status_code
            == 415
        )
        assert (
            client.post(
                "/api/v1/projects",
                headers={
                    "Origin": "http://127.0.0.1:3000",
                    "Authorization": "Bearer forged",
                },
                json=valid_body,
            ).status_code
            == 401
        )

    # 3. Suspended workspace denies project reads & writes with 403
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            ws = session.get(WorkspaceModel, settings.dev_workspace_id)
            assert ws is not None
            ws.status = "suspended"
    finally:
        engine.dispose()

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        ws_list = client.get("/api/v1/projects")
        assert ws_list.status_code == 403
        assert (
            client.post(
                "/api/v1/projects",
                headers={"Origin": "http://127.0.0.1:3000"},
                json={"name": "Blocked WS", "domain": "general", "business_objective": "Blocked"},
            ).status_code
            == 403
        )

    # 4. Disabled user denies /api/v1/me and projects with 403
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            user = session.get(UserModel, settings.dev_user_id)
            assert user is not None
            user.status = "disabled"
    finally:
        engine.dispose()

    disabled_app = create_app(settings)
    with TestClient(disabled_app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/v1/me").status_code == 403
        assert client.get("/api/v1/projects").status_code == 403

    # 5. Zero unauthorized project rows committed
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            assert session.execute(select(func.count()).select_from(ProjectModel)).scalar_one() == 0
    finally:
        engine.dispose()
