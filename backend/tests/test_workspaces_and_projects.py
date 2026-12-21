"""Automated tests for personal workspaces, Core MVP projects, concurrency, and DB isolation."""

from __future__ import annotations

import base64
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from analystflow.__main__ import run_provision_dev_workspace
from analystflow.core.config import Settings
from analystflow.core.errors import AccountDisabledError, AuthenticationError, IdentityConflictError
from analystflow.domain.identity import IdentityPrincipal, IdentityRequestContext
from analystflow.domain.workspace_project import ProjectDomain
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.identity_provider import DEV_LOOPBACK_ISSUER
from analystflow.services.workspace_bootstrap import (
    provision_development_workspace,
    provision_personal_workspace,
)


class _TestPrincipalSwitcher:
    """Test-only DI identity provider allowing reciprocal two-user API verification."""

    def __init__(self, *, issuer: str, subject: str, workspace_id: str | None = None) -> None:
        self.issuer = issuer
        self.subject = subject
        self.workspace_id = workspace_id

    def switch_to(self, *, issuer: str, subject: str, workspace_id: str | None = None) -> None:
        self.issuer = issuer
        self.subject = subject
        self.workspace_id = workspace_id

    def authenticate_request(self, request_context: IdentityRequestContext) -> IdentityPrincipal:
        if request_context.authorization_header is not None:
            raise AuthenticationError("Bearer credentials unsupported.")
        return IdentityPrincipal(
            issuer=self.issuer,
            subject=self.subject,
            auth_mode="development_loopback",
            workspace_context_id=self.workspace_id,
        )


pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.regression]


def _setup_migrated_db(tmp_path: Path, name: str = "ws_proj.db") -> tuple[str, Settings]:
    db_file = tmp_path / name
    db_url = f"sqlite:///{db_file.as_posix()}"
    settings = Settings(app_env="test", database_url=SecretStr(db_url))
    upgrade_database(db_url)
    return db_url, settings


def _seed_two_users_with_workspaces(
    db_url: str,
) -> tuple[str, str, str, str]:
    """Seed two independent synthetic users and personal workspaces in disposable SQLite DB."""
    user_a_id = str(uuid.uuid4())
    user_b_id = str(uuid.uuid4())
    ws_a_id = str(uuid.uuid4())
    ws_b_id = str(uuid.uuid4())

    engine = create_database_engine(db_url)
    try:
        factory = create_session_factory(engine)
        with session_scope(factory) as session:
            for uid, name in (
                (user_a_id, "Synthetic User A"),
                (user_b_id, "Synthetic User B"),
            ):
                session.add(UserModel(id=uid, status="active", display_name=name, row_version=1))
                session.flush()
                session.add(
                    UserIdentityModel(
                        id=str(uuid.uuid4()),
                        user_id=uid,
                        issuer=DEV_LOOPBACK_ISSUER,
                        subject=uid,
                        auth_method="development_loopback",
                        is_primary=True,
                    )
                )
        res_a = provision_personal_workspace(
            factory, owner_user_id=user_a_id, workspace_id=ws_a_id, name="Workspace A"
        )
        res_b = provision_personal_workspace(
            factory, owner_user_id=user_b_id, workspace_id=ws_b_id, name="Workspace B"
        )
        assert res_a.outcome == "created" and res_b.outcome == "created"
    finally:
        engine.dispose()

    return user_a_id, ws_a_id, user_b_id, ws_b_id


def test_personal_workspace_provisioning_constraints_and_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify personal workspace cardinality, idempotency, conflict checks, FK, and CLI."""
    runtime_root = tmp_path / "AnalystFlowAI"
    db_file = runtime_root / "database" / "ws_cli.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("LOCAL_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("DATABASE_URL", db_url)
    upgrade_database(db_url, allow_test_db_path=True)

    settings = Settings(app_env="development")
    engine = create_database_engine(db_url)
    try:
        factory = create_session_factory(engine)
        # Missing owner rejects cleanly.
        with pytest.raises(AuthenticationError, match="unprovisioned user"):
            provision_personal_workspace(factory, owner_user_id=str(uuid.uuid4()))

        # Provision dev user + personal workspace twice -> single record only.
        provision_development_identity(factory, settings)
        first = provision_development_workspace(factory, settings)
        second = provision_development_workspace(factory, settings)
        assert first.outcome == "created"
        assert second.outcome == "existing"

        with session_scope(factory) as session:
            count = session.scalar(select(func.count()).select_from(WorkspaceModel))
            assert count == 1

        # Unique owner_user_id constraint enforces one personal workspace per user in SQL.
        with pytest.raises(IntegrityError), session_scope(factory) as session:
            session.add(
                WorkspaceModel(
                    id=str(uuid.uuid4()),
                    owner_user_id=settings.dev_user_id,
                    name="Duplicate Personal Workspace",
                    status="active",
                    row_version=1,
                )
            )

        # Distinct target workspace_id conflict for existing owner rejected cleanly.
        with pytest.raises(IdentityConflictError, match="distinct personal workspace"):
            provision_personal_workspace(
                factory, owner_user_id=settings.dev_user_id, workspace_id=str(uuid.uuid4())
            )

        # Disabled user cannot provision a workspace.
        disabled_uid = str(uuid.uuid4())
        with session_scope(factory) as session:
            session.add(
                UserModel(
                    id=disabled_uid, status="disabled", display_name="Disabled", row_version=1
                )
            )
        with pytest.raises(AccountDisabledError):
            provision_personal_workspace(factory, owner_user_id=disabled_uid)
    finally:
        engine.dispose()

    # CLI bootstrap runs idempotently on already-provisioned dev workspace.
    assert run_provision_dev_workspace() == 0
    out = capsys.readouterr().out
    assert "outcome=existing" in out
    assert "ws_cli.db" not in out


def test_project_crud_pagination_validation_concurrency_and_log_sanitization(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify project CRUD, pagination, PATCH concurrency, and log safety."""
    db_url, settings = _setup_migrated_db(tmp_path, "proj_crud.db")
    engine = create_database_engine(db_url)
    try:
        factory = create_session_factory(engine)
        provision_development_identity(factory, settings)
        provision_development_workspace(factory, settings)
    finally:
        engine.dispose()

    sensitive_objective = "Confidential revenue forecast margin breakdown"
    sensitive_desc = "Sensitive Q4 board note that must never hit logs"

    app = create_app(settings)
    with TestClient(app) as client:
        # Empty list initially.
        empty_list = client.get("/api/v1/projects")
        assert empty_list.status_code == 200
        assert empty_list.json() == {"items": [], "cursor": None, "limit": 20, "has_more": False}

        # Create 3 projects with explicit timestamps for deterministic keyset pagination.
        created_ids: list[str] = []
        for idx, domain in enumerate(("sales", "finance", "churn")):
            resp = client.post(
                "/api/v1/projects",
                json={
                    "name": f"  Project {idx}  ",
                    "business_objective": f"  {sensitive_objective} #{idx}  ",
                    "description": f"  {sensitive_desc} #{idx}  ",
                    "domain": domain,
                },
            )
            assert resp.status_code == 201
            body = resp.json()
            assert body["name"] == f"Project {idx}"
            assert body["workspace_id"] == settings.dev_workspace_id
            assert body["status"] == "draft"
            assert body["row_version"] == 1
            created_ids.append(body["id"])

        # Normalize distinct created_at timestamps for deterministic ordering in fast tests.
        engine2 = create_database_engine(db_url)
        try:
            base_dt = datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)
            with session_scope(create_session_factory(engine2)) as session:
                for offset, pid in enumerate(created_ids):
                    row = session.get(ProjectModel, pid)
                    assert row is not None
                    row.created_at = base_dt + timedelta(seconds=offset)
        finally:
            engine2.dispose()

        # Invalid creations (blank text, unknown domain, extra privileged fields) rejected cleanly.
        for bad_payload in (
            {"name": "   ", "business_objective": "Valid"},
            {"name": "Valid", "business_objective": "Valid", "domain": "invalid_domain"},
            {
                "name": "Hack",
                "business_objective": "Hack",
                "workspace_id": str(uuid.uuid4()),
            },
            {"name": "HackStatus", "business_objective": "Hack", "status": "published"},
        ):
            bad_resp = client.post("/api/v1/projects", json=bad_payload)
            assert bad_resp.status_code == 422

        # Cursor pagination (limit=2 traverses all 3 newest-first cleanly without duplicates).
        page1 = client.get("/api/v1/projects?limit=2")
        assert page1.status_code == 200
        p1 = page1.json()
        assert len(p1["items"]) == 2
        assert p1["has_more"] is True
        assert p1["cursor"] is not None

        page2 = client.get(f"/api/v1/projects?limit=2&cursor={p1['cursor']}")
        assert page2.status_code == 200
        p2 = page2.json()
        assert len(p2["items"]) == 1
        assert p2["has_more"] is False
        assert p2["cursor"] is None

        returned_ids = [item["id"] for item in p1["items"] + p2["items"]]
        assert returned_ids == list(reversed(created_ids))

        # Malformed cursor returns 422 cleanly.
        assert client.get("/api/v1/projects?cursor=not-valid-base64").status_code == 422

        # Retrieve single project + invalid UUID + missing UUID + invalid workspace UUID.
        target_id = created_ids[0]
        got = client.get(f"/api/v1/projects/{target_id}")
        assert got.status_code == 200
        assert got.json()["id"] == target_id
        assert client.get("/api/v1/projects/not-a-uuid").status_code == 422
        assert client.get(f"/api/v1/projects/{uuid.uuid4()}").status_code == 404
        assert client.get("/api/v1/workspaces/not-a-uuid").status_code == 422

        # Empty PATCH & privileged PATCH fields rejected 422.
        assert (
            client.patch(
                f"/api/v1/projects/{target_id}", json={"expected_row_version": 1}
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"/api/v1/projects/{target_id}",
                json={"expected_row_version": 1, "status": "active"},
            ).status_code
            == 422
        )

        # Valid PATCH increments row_version 1 -> 2 and updates mutable fields.
        updated = client.patch(
            f"/api/v1/projects/{target_id}",
            json={
                "expected_row_version": 1,
                "name": "Updated Project Zero",
                "business_objective": "Updated retail stockout objective",
                "description": None,
                "domain": "inventory",
            },
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "Updated Project Zero"
        assert updated.json()["business_objective"] == "Updated retail stockout objective"
        assert updated.json()["description"] is None
        assert updated.json()["domain"] == "inventory"
        assert updated.json()["row_version"] == 2

        # Stale row_version returns 409 STALE_VERSION_CONFLICT without overwriting.
        stale = client.patch(
            f"/api/v1/projects/{target_id}",
            json={"expected_row_version": 1, "name": "Stale Overwrite Attempt"},
        )
        assert stale.status_code == 409
        assert stale.json()["code"] == "STALE_VERSION_CONFLICT"

        # Verify invalid cursor fails safely with 422 VALIDATION_ERROR.
        bad_cursor = client.get("/api/v1/projects", params={"cursor": "invalid-cursor"})
        assert bad_cursor.status_code == 422
        assert bad_cursor.json()["code"] == "VALIDATION_ERROR"

        # Empty PATCH body fails cleanly with 422.
        empty_patch = client.patch(
            f"/api/v1/projects/{target_id}",
            json={"expected_row_version": 2},
        )
        assert empty_patch.status_code == 422

        # Verify session rollback leaves zero partial rows on persistence error.
        session_factory = app.state.session_factory
        with (
            pytest.raises(RuntimeError, match="forced rollback"),
            session_scope(session_factory) as tx,
        ):
            tx.add(
                ProjectModel(
                    id=str(uuid.uuid4()),
                    workspace_id=settings.dev_workspace_id,
                    name="Rolled Back Project",
                    business_objective="Rollback verification objective",
                    domain=ProjectDomain.GENERAL.value,
                    status="draft",
                )
            )
            tx.flush()
            raise RuntimeError("forced rollback")
        with session_scope(session_factory) as check_tx:
            rolled_back = (
                check_tx.execute(
                    select(ProjectModel).where(ProjectModel.name == "Rolled Back Project")
                )
                .scalars()
                .all()
            )
            assert rolled_back == []

    # Reopen via new app instance confirms durable persistence in SQLite.
    with TestClient(create_app(settings)) as fresh_client:
        reopened = fresh_client.get(f"/api/v1/projects/{target_id}")
        assert reopened.status_code == 200
        assert reopened.json()["name"] == "Updated Project Zero"
        assert reopened.json()["row_version"] == 2

    logs = capsys.readouterr().out
    assert sensitive_objective not in logs
    assert sensitive_desc not in logs


def test_database_backed_tenant_isolation_between_two_synthetic_users(tmp_path: Path) -> None:
    """Verify reciprocal cross-tenant isolation across workspaces and projects in real DB."""
    db_url, settings = _setup_migrated_db(tmp_path, "tenant_iso.db")
    user_a_id, ws_a_id, user_b_id, ws_b_id = _seed_two_users_with_workspaces(db_url)

    switcher = _TestPrincipalSwitcher(
        issuer=DEV_LOOPBACK_ISSUER, subject=user_a_id, workspace_id=ws_a_id
    )
    app = create_app(settings, identity_provider=switcher)

    with TestClient(app) as client:
        # User A creates Project A in Workspace A.
        switcher.switch_to(issuer=DEV_LOOPBACK_ISSUER, subject=user_a_id, workspace_id=ws_a_id)
        resp_a = client.post(
            "/api/v1/projects",
            json={"name": "Tenant A Project", "business_objective": "Analyze A", "domain": "sales"},
        )
        assert resp_a.status_code == 201
        project_a_id = resp_a.json()["id"]
        assert resp_a.json()["workspace_id"] == ws_a_id

        # User B creates Project B in Workspace B.
        switcher.switch_to(issuer=DEV_LOOPBACK_ISSUER, subject=user_b_id, workspace_id=ws_b_id)
        resp_b = client.post(
            "/api/v1/projects",
            json={"name": "Tenant B Project", "business_objective": "Analyze B", "domain": "churn"},
        )
        assert resp_b.status_code == 201
        project_b_id = resp_b.json()["id"]
        assert resp_b.json()["workspace_id"] == ws_b_id

        # User A lists only Workspace A and Project A; User B cross-tenant GET/PATCH returns 404.
        switcher.switch_to(issuer=DEV_LOOPBACK_ISSUER, subject=user_a_id, workspace_id=ws_a_id)
        assert [w["id"] for w in client.get("/api/v1/workspaces").json()["items"]] == [ws_a_id]
        assert client.get(f"/api/v1/workspaces/{ws_a_id}").status_code == 200
        ws_b_from_a = client.get(f"/api/v1/workspaces/{ws_b_id}")
        assert ws_b_from_a.status_code == 404
        assert "Workspace B" not in ws_b_from_a.text

        assert [p["id"] for p in client.get("/api/v1/projects").json()["items"]] == [project_a_id]
        assert client.get(f"/api/v1/projects/{project_b_id}").status_code == 404
        patch_b_from_a = client.patch(
            f"/api/v1/projects/{project_b_id}",
            json={"expected_row_version": 1, "name": "Hijack B"},
        )
        assert patch_b_from_a.status_code == 404

        # Forged headers pointing at User B / Workspace B cannot escape User A's boundary.
        forged_list = client.get(
            "/api/v1/projects",
            headers={"X-User-ID": user_b_id, "X-Workspace-ID": ws_b_id, "X-Role": "admin"},
        )
        assert forged_list.status_code == 200
        assert [p["id"] for p in forged_list.json()["items"]] == [project_a_id]

        # Reciprocal check: User B cannot list, read, or mutate Project A or Workspace A.
        switcher.switch_to(issuer=DEV_LOOPBACK_ISSUER, subject=user_b_id, workspace_id=ws_b_id)
        assert [w["id"] for w in client.get("/api/v1/workspaces").json()["items"]] == [ws_b_id]
        assert client.get(f"/api/v1/workspaces/{ws_a_id}").status_code == 404
        assert [p["id"] for p in client.get("/api/v1/projects").json()["items"]] == [project_b_id]
        assert client.get(f"/api/v1/projects/{project_a_id}").status_code == 404
        assert (
            client.patch(
                f"/api/v1/projects/{project_a_id}",
                json={"expected_row_version": 1, "name": "Hijack A"},
            ).status_code
            == 404
        )
        # Verify Project B remained unmutated after User A's blocked hijack attempt.
        still_b = client.get(f"/api/v1/projects/{project_b_id}").json()
        assert still_b["name"] == "Tenant B Project"
        assert still_b["row_version"] == 1

        # Cross-origin mutation rejected without DB side effects.
        evil_mut = client.post(
            "/api/v1/projects",
            json={"name": "CSRF Project", "business_objective": "CSRF"},
            headers={"Origin": "https://evil.example.com"},
        )
        assert evil_mut.status_code == 403
        assert [p["id"] for p in client.get("/api/v1/projects").json()["items"]] == [project_b_id]

    # User without a provisioned personal workspace fails closed (403) on project endpoints.
    no_ws_uid = str(uuid.uuid4())
    eng = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(eng)) as session:
            session.add(
                UserModel(id=no_ws_uid, status="active", display_name="No WS", row_version=1)
            )
            session.flush()
            session.add(
                UserIdentityModel(
                    id=str(uuid.uuid4()),
                    user_id=no_ws_uid,
                    issuer=DEV_LOOPBACK_ISSUER,
                    subject=no_ws_uid,
                    auth_method="development_loopback",
                    is_primary=True,
                )
            )
    finally:
        eng.dispose()

    switcher.switch_to(issuer=DEV_LOOPBACK_ISSUER, subject=no_ws_uid, workspace_id=None)
    with TestClient(app) as client:
        assert client.get("/api/v1/workspaces").json()["items"] == []
        assert client.get("/api/v1/projects").status_code == 403
        assert (
            client.post(
                "/api/v1/projects",
                json={"name": "No WS", "business_objective": "Denied"},
            ).status_code
            == 403
        )


def test_suspended_disabled_unauthorized_workspace_selection_concurrency_and_side_effects(
    tmp_path: Path,
) -> None:
    """Verify suspended/disabled denial, concurrent CAS PATCH, rejected-write safety, and 415."""
    db_url, settings = _setup_migrated_db(tmp_path, "sec_conc.db")
    user_a_id, ws_a_id, _user_b_id, ws_b_id = _seed_two_users_with_workspaces(db_url)
    switcher = _TestPrincipalSwitcher(
        issuer=DEV_LOOPBACK_ISSUER, subject=user_a_id, workspace_id=ws_a_id
    )
    app = create_app(settings, identity_provider=switcher)

    with TestClient(app) as client:
        # 1. Forged workspace_id in JSON rejected (422) and creates 0 rows in Workspace B.
        forged_body = client.post(
            "/api/v1/projects",
            json={
                "name": "Hijacked Workspace",
                "business_objective": "Bypass",
                "workspace_id": ws_b_id,
            },
        )
        assert forged_body.status_code == 422

        # 2. Forged X-Workspace-ID header cannot place a project into Workspace B.
        forged_hdr = client.post(
            "/api/v1/projects",
            headers={"X-Workspace-ID": ws_b_id},
            json={"name": "Header Scoped", "business_objective": "Scoped safely"},
        )
        assert forged_hdr.status_code == 201
        proj_id = forged_hdr.json()["id"]
        assert forged_hdr.json()["workspace_id"] == ws_a_id

        # 3. Disallowed status transition via PATCH is rejected (422) and leaves row intact.
        status_attempt = client.patch(
            f"/api/v1/projects/{proj_id}",
            json={"expected_row_version": 1, "status": "active"},
        )
        assert status_attempt.status_code == 422

        # 4. Null for required string in PATCH rejected (422 VALIDATION_ERROR) cleanly.
        null_name = client.patch(
            f"/api/v1/projects/{proj_id}",
            json={"expected_row_version": 1, "name": None},
        )
        assert null_name.status_code == 422
        assert null_name.json()["code"] == "VALIDATION_ERROR"

        # 5. Unsupported Content-Type rejected (415) without DB side effects.
        bad_ct = client.post(
            "/api/v1/projects",
            content=b'{"name":"Plain","business_objective":"No JSON CT"}',
            headers={"Content-Type": "text/plain"},
        )
        assert bad_ct.status_code == 415
        assert bad_ct.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"
        assert [p["id"] for p in client.get("/api/v1/projects").json()["items"]] == [proj_id]

        # 6. Malformed base64/naive pagination cursors handled cleanly.
        bad_b64 = base64.urlsafe_b64encode(b"\xff\xfe").decode("ascii")
        assert client.get("/api/v1/projects", params={"cursor": bad_b64}).status_code == 422
        naive_cur = base64.urlsafe_b64encode(
            f"{datetime.now(UTC).replace(tzinfo=None).isoformat()}|{proj_id}".encode()
        ).decode("ascii")
        assert client.get("/api/v1/projects", params={"cursor": naive_cur}).status_code == 200

        # 7. Concurrent PATCH updates with same expected_row_version=1 -> one 200, one 409.
        def _send_patch(suffix: str) -> tuple[int, dict[str, object]]:
            resp = client.patch(
                f"/api/v1/projects/{proj_id}",
                json={"expected_row_version": 1, "name": f"Concurrent {suffix}"},
            )
            return resp.status_code, resp.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_send_patch, "One")
            f2 = pool.submit(_send_patch, "Two")
            r1 = f1.result()
            r2 = f2.result()

        statuses = sorted([r1[0], r2[0]])
        assert statuses == [200, 409]
        winner = r1 if r1[0] == 200 else r2
        loser = r2 if r1[0] == 200 else r1
        assert winner[1]["row_version"] == 2
        assert loser[1]["code"] == "STALE_VERSION_CONFLICT"
        persisted = client.get(f"/api/v1/projects/{proj_id}").json()
        assert persisted["name"] == winner[1]["name"]
        assert persisted["row_version"] == 2

    # 8. Suspended workspace denies project endpoints and direct workspace GET (403), 0 writes.
    eng = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(eng)) as session:
            ws_a = session.get(WorkspaceModel, ws_a_id)
            assert ws_a is not None
            ws_a.status = "suspended"
    finally:
        eng.dispose()

    with TestClient(app) as client:
        assert client.get("/api/v1/workspaces").status_code == 200
        assert client.get(f"/api/v1/workspaces/{ws_a_id}").status_code == 403
        assert client.get("/api/v1/projects").status_code == 403
        assert (
            client.post(
                "/api/v1/projects",
                json={"name": "Blocked", "business_objective": "Suspended WS"},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/projects/{proj_id}",
                json={"expected_row_version": 2, "name": "Blocked Update"},
            ).status_code
            == 403
        )

    # 9. Disabled user account denies workspace and project endpoints (403) without writes.
    eng2 = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(eng2)) as session:
            user_a = session.get(UserModel, user_a_id)
            assert user_a is not None
            user_a.status = "disabled"
    finally:
        eng2.dispose()

    with TestClient(app) as client:
        assert client.get("/api/v1/workspaces").status_code == 403
        assert client.get(f"/api/v1/workspaces/{ws_a_id}").status_code == 403
        assert client.get("/api/v1/projects").status_code == 403
        assert (
            client.post(
                "/api/v1/projects",
                json={"name": "Disabled", "business_objective": "Denied"},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/projects/{proj_id}",
                json={"expected_row_version": 2, "name": "Disabled Update"},
            ).status_code
            == 403
        )

    # Verify Workspace B remained completely empty and Project A kept winner state (row_version=2).
    eng3 = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(eng3)) as session:
            ws_b_projects = (
                session.execute(select(ProjectModel).where(ProjectModel.workspace_id == ws_b_id))
                .scalars()
                .all()
            )
            assert ws_b_projects == []
            ws_a_projects = (
                session.execute(select(ProjectModel).where(ProjectModel.workspace_id == ws_a_id))
                .scalars()
                .all()
            )
            assert len(ws_a_projects) == 1
            assert ws_a_projects[0].id == proj_id
            assert ws_a_projects[0].row_version == 2
    finally:
        eng3.dispose()
