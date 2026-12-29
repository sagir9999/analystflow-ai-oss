"""Phase 4.15 tests: migration 0008, controlled project deletion (FR-PRJ-009), and pool leak fix.

Covers FR-PRJ-009, NFR-PRV-002, UAT-023, and regression coverage for the
`analytical_execution_service.py` stale `storage_repo` session-reuse defect.
"""

from __future__ import annotations

import gc
import io
import json
import threading
import uuid
import warnings
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from analystflow.core.config import Settings
from analystflow.domain.identity import AuthenticatedUser
from analystflow.infrastructure.database import (
    Base,
    create_database_engine,
    create_session_factory,
    downgrade_database,
    get_applied_revision,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserModel
from analystflow.repositories.preprocessing_models import AuditEventModel
from analystflow.repositories.profiling_models import JobModel
from analystflow.repositories.storage_metadata_repository import StorageMetadataRepository
from analystflow.repositories.storage_models import ArtifactModel, ArtifactReferenceModel
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace

pytestmark = [pytest.mark.integration, pytest.mark.regression]

_ORIGIN = {"Origin": "http://127.0.0.1:18998"}


def _make_settings(tmp_path: Path, name: str = "p415") -> Settings:
    runtime_root = tmp_path / name
    db_file = runtime_root / "database" / "analystflow.db"
    ckpt_file = runtime_root / "checkpoints" / "langgraph.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    ckpt_file.parent.mkdir(parents=True, exist_ok=True)
    return Settings(
        app_env="development",
        local_runtime_root=str(runtime_root),
        database_url=SecretStr(f"sqlite:///{db_file.as_posix()}"),
        checkpoint_database_url=SecretStr(f"sqlite:///{ckpt_file.as_posix()}"),
        backend_host="127.0.0.1",
        backend_port=18991,
        frontend_url="http://127.0.0.1:18998",
        cors_allowed_origins=["http://127.0.0.1:18998"],
    )


def _setup_app(tmp_path: Path, name: str = "p415") -> tuple[TestClient, Settings]:
    settings = _make_settings(tmp_path, name=name)
    upgrade_database(settings.get_database_url(), "head", allow_test_db_path=True)
    engine = create_database_engine(settings.get_database_url())
    try:
        sf = create_session_factory(engine)
        provision_development_identity(sf, settings)
        provision_development_workspace(sf, settings)
    finally:
        engine.dispose()

    app = create_app(settings=settings)
    client = TestClient(app, base_url=f"http://127.0.0.1:{settings.backend_port}")
    client.__enter__()
    return client, settings


def _create_project(client: TestClient, name: str = "Deletable Project") -> dict:
    resp = client.post(
        "/api/v1/projects",
        headers=_ORIGIN,
        json={"name": name, "business_objective": "Verify controlled project deletion"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_second_tenant(client: TestClient) -> AuthenticatedUser:
    uid = str(uuid.uuid4())
    wid = str(uuid.uuid4())
    with client.app.state.session_factory() as session:  # type: ignore[union-attr]
        session.add(
            UserModel(
                id=uid,
                status="active",
                display_name="Other Tenant",
                email=None,
                row_version=1,
            )
        )
        session.flush()
        session.add(
            WorkspaceModel(
                id=wid,
                owner_user_id=uid,
                name="Other Workspace",
                status="active",
                row_version=1,
            )
        )
        session.commit()
    return AuthenticatedUser(
        user_id=uid,
        issuer="local-test",
        subject=uid,
        display_name="Other Tenant",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=wid,
    )


def _upload_csv(client: TestClient, project_id: str, filename: str = "sample.csv") -> dict:
    buf = io.BytesIO()
    pd.DataFrame({"x": [1.0, 2.0, 3.0], "y": [4.0, 5.0, 6.0]}).to_csv(buf, index=False)
    resp = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=_ORIGIN,
        files={"file": (filename, buf.getvalue(), "text/csv")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.migration
def test_migration_0007_to_0008_populated_sqlite_safety_and_downgrade_guard(
    tmp_path: Path,
) -> None:
    """Verify populated 0007->0008 rebuild preserves all 22 FKs, constraints, indexes, and rows."""
    db_file = tmp_path / "mig_0008.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    upgrade_database(db_url, "0007_analytical_execution_foundation", allow_test_db_path=True)
    now_iso = datetime.now(UTC).isoformat()
    uid = str(uuid.uuid4())
    wid = str(uuid.uuid4())
    pid = str(uuid.uuid4())
    wf_id = str(uuid.uuid4())
    audit_id = str(uuid.uuid4())

    engine = create_database_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, status, display_name, email, row_version, "
                    "created_at, updated_at) VALUES (:id, 'active', 'Mig User', NULL, 1, :t, :t)"
                ),
                {"id": uid, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO workspaces (id, owner_user_id, name, status, row_version, "
                    "created_at, updated_at) VALUES (:id, :uid, 'WS', 'active', 1, :t, :t)"
                ),
                {"id": wid, "uid": uid, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO projects (id, workspace_id, name, business_objective, "
                    "description, domain, status, row_version, created_at, updated_at) "
                    "VALUES (:id, :wid, 'Seeded', 'Preserve me', 'desc', 'sales', "
                    "'active', 2, :t, :t)"
                ),
                {"id": pid, "wid": wid, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO workflows (id, workspace_id, project_id, created_by_user_id, "
                    "status, stage, row_version, created_at, updated_at) "
                    "VALUES (:id, :wid, :pid, :uid, 'draft', 'preparation_g2', 1, :t, :t)"
                ),
                {"id": wf_id, "wid": wid, "pid": pid, "uid": uid, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO audit_events (id, workspace_id, project_id, workflow_id, "
                    "actor_user_id, event_type, entity_type, entity_id, summary, details_json, "
                    "created_at) VALUES (:id, :wid, :pid, :wf, :uid, 'seed_event', 'project', "
                    ":pid, 'Seeded audit', '{}', :t)"
                ),
                {"id": audit_id, "wid": wid, "pid": pid, "wf": wf_id, "uid": uid, "t": now_iso},
            )
    finally:
        engine.dispose()

    upgrade_database(db_url, "0008_project_deletion_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0008_project_deletion_foundation"
        with engine.connect() as conn:
            later_tables = {
                "budgets",
                "ai_usage_records",
                "conversations",
                "messages",
                "workflow_steps",
                "objective_versions",
            }
            phase53_wf_cols = {
                "thread_id",
                "lineage_id",
                "graph_schema_version",
                "retry_count",
                "max_retries",
                "pause_reason",
                "last_error_code",
                "cancel_requested_at",
            }
            phase54_pv_cols = {
                "source_mode",
                "objective_version_id",
                "ai_usage_record_id",
            }
            phase54_pv_idxs = {
                "ix_plan_versions_objective_version_id",
                "ix_plan_versions_ai_usage_record_id",
            }
            phase54_pv_fks = {
                "fk_plan_versions_objective_version_id_objective_versions",
                "fk_plan_versions_ai_usage_record_id_ai_usage_records",
            }
            ctx = MigrationContext.configure(
                conn,
                opts={
                    "include_object": lambda obj, name, obj_type, _reflected, _cmp: (
                        not (
                            (obj_type == "table" and name in later_tables)
                            or (
                                obj_type == "column"
                                and getattr(getattr(obj, "table", None), "name", None)
                                == "workflows"
                                and name in phase53_wf_cols
                            )
                            or (
                                obj_type == "column"
                                and getattr(getattr(obj, "table", None), "name", None)
                                == "plan_versions"
                                and name in phase54_pv_cols
                            )
                            or (obj_type == "index" and name == "uq_workflows_thread_id")
                            or (obj_type == "index" and name in phase54_pv_idxs)
                            or (obj_type == "foreign_key_constraint" and name in phase54_pv_fks)
                        )
                    )
                },
            )
            assert compare_metadata(ctx, Base.metadata) == []
            assert conn.execute(text("PRAGMA foreign_key_check")).fetchall() == []

            insp = inspect(conn)
            idx_names = {idx["name"] for idx in insp.get_indexes("projects")}
            assert {"ix_projects_workspace_id", "ix_projects_workspace_created_id"}.issubset(
                idx_names
            )
            p_row = conn.execute(
                text("SELECT name, domain, status, row_version FROM projects WHERE id = :pid"),
                {"pid": pid},
            ).one()
            assert tuple(p_row) == ("Seeded", "sales", "active", 2)
            assert (
                conn.execute(
                    text("SELECT project_id FROM workflows WHERE id = :id"), {"id": wf_id}
                ).scalar_one()
                == pid
            )
            assert (
                conn.execute(
                    text("SELECT project_id FROM audit_events WHERE id = :id"), {"id": audit_id}
                ).scalar_one()
                == pid
            )

            # Confirm child tables still point to `projects` (not a temp rebuild name).
            for child_tbl in ("workflows", "audit_events", "datasets", "analytical_plans"):
                fks = insp.get_foreign_keys(child_tbl)
                proj_fks = [fk for fk in fks if fk["constrained_columns"] == ["project_id"]]
                assert len(proj_fks) == 1
                assert proj_fks[0]["referred_table"] == "projects"

        # Invalid status rejected by CHECK constraint.
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text("UPDATE projects SET status = 'invalid' WHERE id = :pid"), {"pid": pid}
            )
        # Direct SQL DELETE blocked by ON DELETE RESTRICT from child rows.
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": pid})
    finally:
        engine.dispose()

    # Downgrade succeeds cleanly when no deleted projects exist.
    downgrade_database(db_url, "0007_analytical_execution_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0007_analytical_execution_foundation"
        with engine.connect() as conn:
            assert conn.execute(text("PRAGMA foreign_key_check")).fetchall() == []
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text("UPDATE projects SET status = 'deleted' WHERE id = :pid"), {"pid": pid}
            )
    finally:
        engine.dispose()

    # Re-upgrade to 0008, mark deleted, and verify downgrade FAILS safely without erasing history.
    upgrade_database(db_url, "0008_project_deletion_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE projects SET status = 'deleted' WHERE id = :pid"), {"pid": pid}
            )
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="refusing to erase historical records"):
        downgrade_database(db_url, "0007_analytical_execution_foundation", allow_test_db_path=True)

    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0008_project_deletion_foundation"
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT status FROM projects WHERE id = :pid"), {"pid": pid}
                ).scalar_one()
                == "deleted"
            )
    finally:
        engine.dispose()


def test_delete_eligible_project_audit_idempotency_and_mutation_blocking(tmp_path: Path) -> None:
    """Verify soft deletion, durable audit retention, idempotency replay, and post-delete guards."""
    client, _settings = _setup_app(tmp_path)
    try:
        proj = _create_project(client, "Empty Eligible Project")
        pid = proj["id"]
        idem_key = f"del-{uuid.uuid4()}"

        del_resp = client.delete(
            f"/api/v1/projects/{pid}?expected_row_version=1",
            headers={**_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert del_resp.status_code == 200, del_resp.text
        body = del_resp.json()
        assert body == {
            "project_id": pid,
            "status": "deleted",
            "already_deleted": False,
            "pending_cleanup_count": 0,
            "cleanup_status": "complete",
            "released_quota_bytes": 0,
            "retained_audit_events_count": 1,
        }

        # Idempotent replay returns exact original response.
        replay = client.delete(
            f"/api/v1/projects/{pid}?expected_row_version=1",
            headers={**_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert replay.status_code == 200
        assert replay.json() == body

        # Same idempotency key with different payload/version fails closed with 409.
        conflict = client.delete(
            f"/api/v1/projects/{pid}?expected_row_version=2",
            headers={**_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"

        # New idempotency key observes already_deleted=True without duplicating audits.
        repeat = client.delete(
            f"/api/v1/projects/{pid}",
            headers={**_ORIGIN, "Idempotency-Key": f"del-repeat-{uuid.uuid4()}"},
        )
        assert repeat.status_code == 200
        assert repeat.json()["already_deleted"] is True
        assert repeat.json()["retained_audit_events_count"] == 1

        # Durable project_deleted audit event persists in database.
        with client.app.state.session_factory() as session:  # type: ignore[union-attr]
            audits = session.scalars(
                select(AuditEventModel).where(
                    AuditEventModel.project_id == pid,
                    AuditEventModel.event_type == "project_deleted",
                )
            ).all()
            assert len(audits) == 1
            db_proj = session.scalar(select(ProjectModel).where(ProjectModel.id == pid))
            assert db_proj is not None and db_proj.status == "deleted"
            assert (
                StorageMetadataRepository(session).lock_project_row(
                    project_id=pid, workspace_id=db_proj.workspace_id
                )
                is None
            )

        # Deleted project is hidden from list/get and blocks every mutation and child creation.
        listed_ids = [
            item["id"] for item in client.get("/api/v1/projects", headers=_ORIGIN).json()["items"]
        ]
        assert pid not in listed_ids
        assert client.get(f"/api/v1/projects/{pid}", headers=_ORIGIN).status_code == 404
        assert (
            client.patch(
                f"/api/v1/projects/{pid}",
                headers=_ORIGIN,
                json={"expected_row_version": 2, "name": "Revived"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/projects/{pid}/workflows",
                headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
                json={},
            ).status_code
            == 404
        )
        buf = io.BytesIO(b"a,b\n1,2\n")
        assert (
            client.post(
                f"/api/v1/projects/{pid}/datasets",
                headers=_ORIGIN,
                files={"file": ("blocked.csv", buf.getvalue(), "text/csv")},
            ).status_code
            == 404
        )
        assert client.post(
            f"/api/v1/projects/{pid}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "title": "Blocked Plan",
                "workflow_id": str(uuid.uuid4()),
                "dataset_version_id": str(uuid.uuid4()),
                "steps": [],
            },
        ).status_code in (404, 422)
    finally:
        client.__exit__(None, None, None)


def test_delete_project_blocks_references_cross_tenant_and_stale_version(tmp_path: Path) -> None:
    """Verify PROJECT_REFERENCED, 404 tenant isolation, 422 validation, and 409 stale conflicts."""
    client, _settings = _setup_app(tmp_path, name="refs")
    try:
        # 1. Stale version conflict and validation errors on empty project.
        empty = _create_project(client, "Empty Stale Test")
        assert (
            client.delete(
                f"/api/v1/projects/{empty['id']}?expected_row_version=99",
                headers=_ORIGIN,
            ).status_code
            == 409
        )
        assert (
            client.delete(
                f"/api/v1/projects/{empty['id']}?expected_row_version=0",
                headers=_ORIGIN,
            ).status_code
            == 422
        )
        assert (
            client.delete(
                f"/api/v1/projects/{empty['id']}",
                headers={**_ORIGIN, "Idempotency-Key": "bad key with spaces!"},
            ).status_code
            == 422
        )
        assert client.delete("/api/v1/projects/not-a-uuid", headers=_ORIGIN).status_code == 422

        # 2. Cross-tenant user receives 404 and cannot delete another tenant's project.
        other_user = _create_second_tenant(client)
        orig_override = dict(client.app.dependency_overrides)  # type: ignore[union-attr]
        from analystflow.api.dependencies import get_current_user

        client.app.dependency_overrides[get_current_user] = lambda: other_user  # type: ignore[union-attr]
        try:
            cross_resp = client.delete(f"/api/v1/projects/{empty['id']}", headers=_ORIGIN)
            assert cross_resp.status_code == 404
        finally:
            client.app.dependency_overrides = orig_override  # type: ignore[union-attr]

        # 3. Workflow reference blocks deletion.
        p_wf = _create_project(client, "With Workflow")
        wf_resp = client.post(
            f"/api/v1/projects/{p_wf['id']}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={},
        )
        assert wf_resp.status_code == 201
        blk_wf = client.delete(f"/api/v1/projects/{p_wf['id']}", headers=_ORIGIN)
        assert blk_wf.status_code == 409
        assert blk_wf.json()["code"] == "PROJECT_REFERENCED"
        assert "workflows=1" in blk_wf.json()["detail"]

        # 4. Dataset + artifacts + active job references block deletion without cascading.
        p_ds = _create_project(client, "With Dataset")
        ds = _upload_csv(client, p_ds["id"])
        blk_ds = client.delete(f"/api/v1/projects/{p_ds['id']}", headers=_ORIGIN)
        assert blk_ds.status_code == 409
        assert blk_ds.json()["code"] == "PROJECT_REFERENCED"
        assert "datasets=1" in blk_ds.json()["detail"]
        assert client.get(f"/api/v1/datasets/{ds['id']}", headers=_ORIGIN).status_code == 200

        # 5. Live queued job + live shared artifact reference block deletion.
        p_job = _create_project(client, "With Active Job")
        with client.app.state.session_factory() as session:  # type: ignore[union-attr]
            db_p = session.scalar(select(ProjectModel).where(ProjectModel.id == p_job["id"]))
            assert db_p is not None
            ws = session.scalar(
                select(WorkspaceModel).where(WorkspaceModel.id == db_p.workspace_id)
            )
            assert ws is not None
            session.add(
                JobModel(
                    id=str(uuid.uuid4()),
                    workspace_id=ws.id,
                    project_id=db_p.id,
                    created_by_user_id=ws.owner_user_id,
                    job_type="profile_dataset_version",
                    status="queued",
                    fencing_token=1,
                    attempt_count=0,
                    max_attempts=1,
                    row_version=1,
                )
            )
            aid = str(uuid.uuid4())
            session.add(
                ArtifactModel(
                    id=aid,
                    workspace_id=ws.id,
                    project_id=db_p.id,
                    created_by_user_id=ws.owner_user_id,
                    storage_key=f"workspaces/{ws.id}/projects/{db_p.id}/artifacts/charts/{aid}",
                    category="chart_artifact",
                    size_bytes=128,
                    sha256="b" * 64,
                    lifecycle_state="finalized",
                )
            )
            session.flush()
            session.add(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    workspace_id=ws.id,
                    project_id=db_p.id,
                    artifact_id=aid,
                    owner_type="dataset_original",
                    owner_entity_id=str(uuid.uuid4()),
                )
            )
            session.commit()
        blk_job = client.delete(f"/api/v1/projects/{p_job['id']}", headers=_ORIGIN)
        assert blk_job.status_code == 409
        detail = blk_job.json()["detail"]
        assert "jobs=1" in detail
        assert "artifacts=1" in detail
        assert "artifact_references=1" in detail
    finally:
        client.__exit__(None, None, None)


def test_delete_project_distinguishes_audit_history_and_reports_pending_reconciliation(
    tmp_path: Path,
) -> None:
    """Historical audit_events never block deletion; unresolved unlink failures stay visible."""
    client, _settings = _setup_app(tmp_path, name="audit_recon")
    try:
        proj = _create_project(client, "Prior Audit Recon Project")
        pid = proj["id"]
        with client.app.state.session_factory() as session:  # type: ignore[union-attr]
            db_p = session.scalar(select(ProjectModel).where(ProjectModel.id == pid))
            assert db_p is not None
            ws = session.scalar(
                select(WorkspaceModel).where(WorkspaceModel.id == db_p.workspace_id)
            )
            assert ws is not None
            session.add(
                AuditEventModel(
                    id=str(uuid.uuid4()),
                    workspace_id=ws.id,
                    project_id=pid,
                    workflow_id=None,
                    actor_user_id=ws.owner_user_id,
                    event_type="dataset_artifact_unlink_pending_reconciliation",
                    entity_type="dataset",
                    entity_id=str(uuid.uuid4()),
                    summary="Simulated prior unshared artifact unlink failure.",
                    details_json=json.dumps({"pending_cleanup_count": 2}),
                )
            )
            session.commit()

        resp = client.delete(
            f"/api/v1/projects/{pid}?expected_row_version=1",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "deleted"
        assert body["cleanup_status"] == "pending_reconciliation"
        assert body["pending_cleanup_count"] == 2
        assert body["retained_audit_events_count"] == 2
    finally:
        client.__exit__(None, None, None)


def test_concurrent_delete_vs_workflow_creation_race(tmp_path: Path) -> None:
    """BEGIN IMMEDIATE serialization ensures delete and workflow creation never both succeed."""
    client, _settings = _setup_app(tmp_path, name="race")
    try:
        proj = _create_project(client, "Race Project")
        pid = proj["id"]
        barrier = threading.Barrier(2)
        results: dict[str, int] = {}

        def _do_delete() -> None:
            barrier.wait()
            r = client.delete(
                f"/api/v1/projects/{pid}?expected_row_version=1",
                headers={**_ORIGIN, "Idempotency-Key": f"race-del-{uuid.uuid4()}"},
            )
            results["delete"] = r.status_code

        def _do_workflow() -> None:
            barrier.wait()
            r = client.post(
                f"/api/v1/projects/{pid}/workflows",
                headers={**_ORIGIN, "Idempotency-Key": f"race-wf-{uuid.uuid4()}"},
                json={},
            )
            results["workflow"] = r.status_code

        t1 = threading.Thread(target=_do_delete)
        t2 = threading.Thread(target=_do_workflow)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert results["delete"] in (200, 409)
        assert results["workflow"] in (201, 404)
        # Strict mutual exclusion invariant:
        assert not (results["delete"] == 200 and results["workflow"] == 201)
    finally:
        client.__exit__(None, None, None)


def test_analytical_execution_closes_publication_session_no_pool_leak(tmp_path: Path) -> None:
    """Regression test for analytical_execution_service.py stale storage_repo session leak."""
    client, _settings = _setup_app(tmp_path, name="pool_leak")
    try:
        proj = _create_project(client, "Pool Regression")
        pid = proj["id"]
        wf_id = client.post(
            f"/api/v1/projects/{pid}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={},
        ).json()["id"]
        ds = _upload_csv(client, pid, "pool.csv")
        vers = client.get(f"/api/v1/datasets/{ds['id']}/versions", headers=_ORIGIN).json()["items"]
        v1_id = next(v["id"] for v in vers if v["version_number"] == 1)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            # Execute 5 consecutive analytical plans (> pool_size=2 + max_overflow=2 = 4).
            for idx in range(5):
                plan_resp = client.post(
                    f"/api/v1/projects/{pid}/analytical-plans",
                    headers={**_ORIGIN, "Idempotency-Key": f"plan-{idx}-{uuid.uuid4()}"},
                    json={
                        "title": f"Pool Check {idx}",
                        "workflow_id": wf_id,
                        "dataset_version_id": v1_id,
                        "steps": [
                            {
                                "step_key": "mean_x",
                                "tool_id": "descriptive:mean",
                                "parameters": {"column": "x"},
                            }
                        ],
                    },
                )
                assert plan_resp.status_code == 201, plan_resp.text
                plan_data = plan_resp.json()
                pv_id = plan_data["active_version"]["id"]
                pv_hash = plan_data["active_version"]["canonical_hash"]
                req_resp = client.post(
                    f"/api/v1/plan-versions/{pv_id}/review-requests",
                    headers={**_ORIGIN, "Idempotency-Key": f"req-{idx}-{uuid.uuid4()}"},
                    json={"rationale": f"Pool regression review {idx}"},
                )
                assert req_resp.status_code == 201, req_resp.text
                req = req_resp.json()
                dec_resp = client.post(
                    f"/api/v1/approval-requests/{req['id']}/decisions",
                    headers={**_ORIGIN, "Idempotency-Key": f"dec-{idx}-{uuid.uuid4()}"},
                    json={
                        "decision": "approve",
                        "proposal_version": 1,
                        "canonical_hash": pv_hash,
                        "expected_row_version": 1,
                        "comments": f"Pool regression check {idx}",
                    },
                )
                assert dec_resp.status_code == 201, dec_resp.text
                execs_resp = client.get(f"/api/v1/workflows/{wf_id}/executions", headers=_ORIGIN)
                assert execs_resp.status_code == 200
                matching = [e for e in execs_resp.json()["items"] if e["plan_version_id"] == pv_id]
                assert len(matching) == 1
                assert matching[0]["status"] == "succeeded"

            gc.collect()
            pool = client.app.state.engine.pool  # type: ignore[union-attr]
            assert pool.checkedout() == 0
            sqlite_rws = [
                w
                for w in caught
                if issubclass(w.category, ResourceWarning)
                and "sqlite3.Connection" in str(w.message)
            ]
            assert sqlite_rws == [], f"Unexpected SQLite ResourceWarnings: {sqlite_rws}"
    finally:
        client.__exit__(None, None, None)
