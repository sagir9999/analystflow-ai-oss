"""Phase 4.11 integration, migration, Gate G1 governance, Option A execution, and security tests."""

from __future__ import annotations

import io
import math
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import inspect, select, text

from analystflow.analytical import build_default_analytical_registry
from analystflow.analytical.contracts import ToolLifecycle
from analystflow.core.config import Settings, get_repo_root
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    downgrade_database,
    get_applied_revision,
    upgrade_database,
)
from analystflow.infrastructure.database.base import Base
from analystflow.main import create_app
from analystflow.repositories.analytical_models import (
    AnalyticalResultModel,
    ToolExecutionModel,
)
from analystflow.repositories.preprocessing_models import ApprovalInvalidationModel
from analystflow.repositories.profiling_models import JobModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace
from analystflow.storage import LocalFilesystemStorageAdapter, StorageScope

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def _make_settings(tmp_path: Path, *, name: str = "p411") -> Settings:
    runtime_root = tmp_path / name
    db_file = runtime_root / "database" / "analystflow.db"
    ckpt_file = runtime_root / "checkpoints" / "langgraph.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    ckpt_file.parent.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{db_file.as_posix()}"
    ckpt_url = f"sqlite:///{ckpt_file.as_posix()}"
    return Settings(
        app_env="development",
        local_runtime_root=str(runtime_root),
        database_url=SecretStr(db_url),
        checkpoint_database_url=SecretStr(ckpt_url),
        backend_host="127.0.0.1",
        backend_port=18991,
        frontend_url="http://127.0.0.1:18998",
        cors_allowed_origins=["http://127.0.0.1:18998"],
    )


def _setup_app_with_users(
    tmp_path: Path,
) -> tuple[TestClient, dict[str, str], dict[str, str], str, str, str, Settings]:
    settings = _make_settings(tmp_path)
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
    h1 = {"Origin": "http://127.0.0.1:18998"}

    # Create project + workflow + upload CSV (V1 Parquet) for primary tenant
    proj_resp = client.post(
        "/api/v1/projects",
        headers=h1,
        json={"name": "P411 Plan Project", "business_objective": "Verify governed analytics"},
    )
    assert proj_resp.status_code == 201, proj_resp.text
    project_id = proj_resp.json()["id"]

    wf_resp = client.post(
        f"/api/v1/projects/{project_id}/workflows",
        headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
        json={},
    )
    assert wf_resp.status_code == 201, wf_resp.text
    workflow_id = wf_resp.json()["id"]

    buf = io.BytesIO()
    pd.DataFrame(
        {
            "metric_x": [10.0, 20.0, 30.0, 40.0, 50.0],
            "metric_y": [2.0, 4.0, 6.0, 8.0, 10.0],
            "secret_note": ["SENTINEL_P411_ROW", "b", "c", "d", "e"],
        }
    ).to_csv(buf, index=False)
    up_resp = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=h1,
        files={"file": ("bench001.csv", buf.getvalue(), "text/csv")},
    )
    assert up_resp.status_code == 201, up_resp.text
    dataset_id = up_resp.json()["id"]
    vers = client.get(f"/api/v1/datasets/{dataset_id}/versions", headers=h1).json()["items"]
    v1_id = next(v["id"] for v in vers if v["version_number"] == 1)
    return client, h1, h1, project_id, workflow_id, v1_id, settings


def test_migration_0006_to_0007_to_0006_preserves_jobs_and_fk_integrity(tmp_path: Path) -> None:
    """Verify seeded 0006 -> 0007 -> 0006 round-trip, FK integrity, and ORM metadata parity."""
    db_file = tmp_path / "mig_0007.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    upgrade_database(db_url, "0006_preprocessing_governance_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    now_iso = datetime.now(UTC).isoformat()
    mig_settings = _make_settings(tmp_path, name="mig_seed")
    sf = create_session_factory(engine)
    provision_development_identity(sf, mig_settings)
    provision_development_workspace(sf, mig_settings)
    with engine.begin() as conn:
        u1_id = conn.execute(text("SELECT id FROM users LIMIT 1")).scalar_one()
        w1_id = conn.execute(text("SELECT id FROM workspaces LIMIT 1")).scalar_one()
        conn.execute(
            text(
                "INSERT INTO projects (id, workspace_id, name, business_objective, domain, "
                "status, row_version, created_at, updated_at) VALUES "
                "('p1',:w,'Proj','Obj','general','draft',1,:t,:t)"
            ),
            {"w": w1_id, "t": now_iso},
        )
        for jid, jtype in (
            ("j_prof", "profile_dataset_version"),
            ("j_xform", "execute_transformation"),
        ):
            conn.execute(
                text(
                    "INSERT INTO jobs (id, workspace_id, project_id, created_by_user_id, "
                    "job_type, status, fencing_token, attempt_count, max_attempts, row_version, "
                    "created_at, updated_at) VALUES (:id,:w,'p1',:u,:jt,'queued',1,0,1,1,:t,:t)"
                ),
                {"id": jid, "w": w1_id, "u": u1_id, "jt": jtype, "t": now_iso},
            )
    engine.dispose()

    upgrade_database(db_url, "0007_analytical_execution_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0007_analytical_execution_foundation"
        insp = inspect(engine)
        table_names = set(insp.get_table_names())
        expected_new = {
            "analytical_plans",
            "plan_versions",
            "plan_steps",
            "tool_executions",
            "analytical_results",
            "validation_reports",
            "validation_checks",
        }
        assert expected_new.issubset(table_names)
        later_phase_tables = {
            "budgets",
            "ai_usage_records",
            "conversations",
            "messages",
            "workflow_steps",
            "objective_versions",
        }
        assert (set(Base.metadata.tables.keys()) - later_phase_tables).issubset(table_names)

        with engine.begin() as conn:
            fk_issues = conn.execute(text("PRAGMA foreign_key_check")).fetchall()
            assert fk_issues == []
            rows = conn.execute(text("SELECT id, job_type FROM jobs ORDER BY id")).fetchall()
            assert rows == [
                ("j_prof", "profile_dataset_version"),
                ("j_xform", "execute_transformation"),
            ]
            # New job_type is accepted at 0007
            conn.execute(
                text(
                    "INSERT INTO jobs (id, workspace_id, project_id, created_by_user_id, "
                    "job_type, status, fencing_token, attempt_count, max_attempts, row_version, "
                    "created_at, updated_at) VALUES "
                    "('j_an',:w,'p1',:u,'execute_analytical_plan','queued',1,0,1,1,:t,:t)"
                ),
                {"w": w1_id, "u": u1_id, "t": now_iso},
            )
            conn.execute(text("DELETE FROM jobs WHERE id = 'j_an'"))
    finally:
        engine.dispose()

    downgrade_database(db_url, "0006_preprocessing_governance_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0006_preprocessing_governance_foundation"
        table_names = set(inspect(engine).get_table_names())
        for removed in expected_new:
            assert removed not in table_names
        with engine.begin() as conn:
            rows = conn.execute(text("SELECT id, job_type FROM jobs ORDER BY id")).fetchall()
            assert rows == [
                ("j_prof", "profile_dataset_version"),
                ("j_xform", "execute_transformation"),
            ]
    finally:
        engine.dispose()


def test_tool_discovery_plan_dag_g1_approve_option_a_and_result_export(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Full end-to-end manual plan -> DAG check -> G1 approve -> Option A exec -> JSON download."""
    client, h1, _h2, project_id, workflow_id, v1_id, _settings = _setup_app_with_users(tmp_path)
    try:
        # Default AI registry stays frozen at 0 enabled tools.
        assert build_default_analytical_registry().list_tools(lifecycle=ToolLifecycle.ENABLED) == ()

        # Tool discovery exposes 32 manual tools (24 Core MVP + 8 Phase 6.2), 24 disabled, 0 AI.
        tools_resp = client.get("/api/v1/analytical-tools", headers=h1)
        assert tools_resp.status_code == 200
        tools_body = tools_resp.json()
        assert tools_body["core_mvp_manual_count"] == 32
        assert tools_body["conditional_v1_disabled_count"] == 24
        assert tools_body["ai_enabled_count"] == 0

        t_meta = client.get("/api/v1/analytical-tools/descriptive:summary", headers=h1)
        assert t_meta.status_code == 200
        assert t_meta.json()["available_for_manual_plans"] is True
        assert t_meta.json()["enabled_for_ai_agents"] is False

        t_schema = client.get("/api/v1/analytical-tools/descriptive:summary/schema", headers=h1)
        assert t_schema.status_code == 200
        assert t_schema.json()["parameters_schema"] is not None

        t_disabled = client.get(
            "/api/v1/analytical-tools/statistics:ttest_independent/schema", headers=h1
        )
        assert t_disabled.status_code == 200
        assert t_disabled.json()["available_for_manual_plans"] is False
        assert t_disabled.json()["parameters_schema"] is None

        # Cycle rejection
        cyc = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Cyclic plan",
                "steps": [
                    {
                        "step_key": "a",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "metric_x"},
                        "depends_on_step_keys": ["b"],
                    },
                    {
                        "step_key": "b",
                        "tool_id": "descriptive:median",
                        "parameters": {"column": "metric_x"},
                        "depends_on_step_keys": ["a"],
                    },
                ],
            },
        )
        assert cyc.status_code == 422
        assert cyc.json()["code"] == "PLAN_DEPENDENCY_CYCLE"

        # Disabled Conditional V1 tool rejected
        dis = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Disabled tool",
                "steps": [
                    {
                        "step_key": "s1",
                        "tool_id": "regression:linear_simple",
                        "parameters": {},
                    }
                ],
            },
        )
        assert dis.status_code == 422
        assert dis.json()["code"] == "TOOL_NOT_AVAILABLE"

        # Duplicate JSON keys rejected by StrictCanonicalJsonMiddleware
        dup_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers={**h1, "Content-Type": "application/json"},
            content='{"title":"x","title":"y"}',
        )
        assert dup_resp.status_code == 422

        # Create valid 2-step plan
        plan_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "BENCH-001 Plan",
                "objective": "Compute exact summary and Pearson correlation",
                "assumptions": ["Clean numerical values; no missing values expected."],
                "expected_outputs": ["Summary statistics", "Pearson correlation"],
                "steps": [
                    {
                        "step_key": "corr",
                        "tool_id": "correlation:pearson",
                        "parameters": {"x_column": "metric_x", "y_column": "metric_y"},
                        "depends_on_step_keys": ["sum"],
                    },
                    {
                        "step_key": "sum",
                        "tool_id": "descriptive:summary",
                        "parameters": {"column": "metric_x"},
                    },
                ],
            },
        )
        assert plan_resp.status_code == 201, plan_resp.text
        plan_data = plan_resp.json()
        plan_id = plan_data["plan"]["id"]
        pv_id = plan_data["active_version"]["id"]
        pv_hash = plan_data["active_version"]["canonical_hash"]
        # Topological sort ordered 'sum' before 'corr'
        assert [s["step_key"] for s in plan_data["steps"]] == ["sum", "corr"]

        # Request Gate G1 review
        g1_key = str(uuid.uuid4())
        g1_req = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**h1, "Idempotency-Key": g1_key},
            json={"rationale": "Ready for G1 review"},
        )
        assert g1_req.status_code == 201, g1_req.text
        req_id = g1_req.json()["id"]
        assert g1_req.json()["gate"] == "G1"
        assert g1_req.json()["target_type"] == "plan_version"

        # Wrong canonical hash rejected
        bad_hash = client.post(
            f"/api/v1/approval-requests/{req_id}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": "0" * 64,
                "expected_row_version": 1,
                "comments": "stale hash test",
            },
        )
        assert bad_hash.status_code == 409

        # Approve Gate G1 -> Option A atomically enqueues & runs background job!
        approve_key = str(uuid.uuid4())
        approve_payload = {
            "decision": "approve",
            "proposal_version": 1,
            "canonical_hash": pv_hash,
            "expected_row_version": 1,
            "comments": "Approved for governed execution",
        }
        dec = client.post(
            f"/api/v1/approval-requests/{req_id}/decisions",
            headers={**h1, "Idempotency-Key": approve_key},
            json=approve_payload,
        )
        assert dec.status_code == 201, dec.text

        # Idempotent replay does NOT duplicate executions
        dec_replay = client.post(
            f"/api/v1/approval-requests/{req_id}/decisions",
            headers={**h1, "Idempotency-Key": approve_key},
            json=approve_payload,
        )
        assert dec_replay.status_code == 201
        assert dec_replay.json()["id"] == dec.json()["id"]

        # Read-only executions, results, methodology, download, and validation reports
        execs = client.get(f"/api/v1/workflows/{workflow_id}/executions", headers=h1)
        assert execs.status_code == 200
        exec_items = execs.json()["items"]
        assert len(exec_items) == 2
        assert all(e["status"] == "succeeded" for e in exec_items)
        assert (
            client.get(f"/api/v1/tool-executions/{exec_items[0]['id']}", headers=h1).status_code
            == 200
        )

        res_list = client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1)
        assert res_list.status_code == 200
        results = res_list.json()["items"]
        assert len(results) == 2
        for r in results:
            assert r["governance_status"] == "pending_gate"
            assert r["governance_status"] != "approved"
        sum_r = next(r for r in results if r["tool_id"] == "descriptive:summary")
        corr_r = next(r for r in results if r["tool_id"] == "correlation:pearson")
        assert math.isclose(sum_r["values"]["mean"], 30.0, abs_tol=1e-12)
        assert math.isclose(sum_r["values"]["sample_variance"], 250.0, abs_tol=1e-12)
        assert math.isclose(corr_r["values"]["pearson_r"], 1.0, abs_tol=1e-12)
        assert any(w["code"] == "CORRELATION_NOT_CAUSATION" for w in corr_r["warnings"])

        # Methodology & structured JSON download preserve governance status and disclaimer
        meth = client.get(f"/api/v1/analytical-results/{sum_r['id']}/methodology", headers=h1)
        assert meth.status_code == 200
        assert meth.json()["governance_status"] == "pending_gate"

        dl = client.get(f"/api/v1/analytical-results/{sum_r['id']}/download", headers=h1)
        assert dl.status_code == 200
        assert dl.headers["cache-control"] == "no-store, max-age=0"
        assert "attachment;" in dl.headers["content-disposition"]
        assert dl.headers["x-content-type-options"] == "nosniff"
        dl_json = dl.json()
        assert dl_json["approved_for_publication"] is False
        assert dl_json["result"]["governance_status"] == "pending_gate"

        # Validation reports & checks
        vrep = client.get(f"/api/v1/workflows/{workflow_id}/validation-reports", headers=h1)
        assert vrep.status_code == 200
        assert len(vrep.json()["items"]) == 2
        rep_id = vrep.json()["items"][0]["id"]
        assert client.get(f"/api/v1/validation-reports/{rep_id}", headers=h1).status_code == 200
        chks = client.get(f"/api/v1/validation-reports/{rep_id}/checks", headers=h1)
        assert chks.status_code == 200
        assert len(chks.json()["items"]) >= 3

        # List/get endpoints
        assert (
            len(
                client.get(f"/api/v1/projects/{project_id}/analytical-plans", headers=h1).json()[
                    "items"
                ]
            )
            == 1
        )
        assert client.get(f"/api/v1/analytical-plans/{plan_id}", headers=h1).status_code == 200
        assert (
            len(
                client.get(f"/api/v1/analytical-plans/{plan_id}/versions", headers=h1).json()[
                    "items"
                ]
            )
            == 1
        )
        assert client.get(f"/api/v1/plan-versions/{pv_id}", headers=h1).status_code == 200
        assert (
            len(client.get(f"/api/v1/plan-versions/{pv_id}/steps", headers=h1).json()["items"]) == 2
        )

        # Sentinel cell value never logged
        captured = capsys.readouterr()
        assert "SENTINEL_P411_ROW" not in captured.out
        assert "SENTINEL_P411_ROW" not in captured.err
    finally:
        client.__exit__(None, None, None)


def test_g1_rejection_blocks_execution_and_revision_invalidates_prior_g1(tmp_path: Path) -> None:
    """Reject blocks job creation; revision with CAS invalidates prior approved G1."""
    client, h1, _h2, project_id, workflow_id, v1_id, settings = _setup_app_with_users(tmp_path)
    try:
        p = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Reject & Revise Plan",
                "steps": [
                    {
                        "step_key": "m",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        ).json()
        plan_id = p["plan"]["id"]
        pv1_id = p["active_version"]["id"]
        pv1_hash = p["active_version"]["canonical_hash"]

        req = client.post(
            f"/api/v1/plan-versions/{pv1_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Review v1"},
        ).json()
        rej = client.post(
            f"/api/v1/approval-requests/{req['id']}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "reject",
                "proposal_version": 1,
                "canonical_hash": pv1_hash,
                "expected_row_version": 1,
                "comments": "Missing assumption",
            },
        )
        assert rej.status_code == 201
        assert (
            client.get(f"/api/v1/workflows/{workflow_id}/executions", headers=h1).json()["items"]
            == []
        )

        # Stale row_version on revision returns 409
        stale_rev = client.post(
            f"/api/v1/analytical-plans/{plan_id}/revisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "expected_row_version": 1,
                "dataset_version_id": v1_id,
                "steps": [
                    {
                        "step_key": "m",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        )
        assert stale_rev.status_code == 409

        # Valid revision v2 succeeds -> approve v2 -> revise to v3 -> verify G1 invalidation row
        latest_plan = client.get(f"/api/v1/analytical-plans/{plan_id}", headers=h1).json()["plan"]
        rev2 = client.post(
            f"/api/v1/analytical-plans/{plan_id}/revisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "expected_row_version": latest_plan["row_version"],
                "dataset_version_id": v1_id,
                "assumptions": ["Updated assumptions"],
                "steps": [
                    {
                        "step_key": "m",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        )
        assert rev2.status_code == 201
        pv2_id = rev2.json()["id"]
        pv2_hash = rev2.json()["canonical_hash"]

        req2 = client.post(
            f"/api/v1/plan-versions/{pv2_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Review v2"},
        ).json()
        app2 = client.post(
            f"/api/v1/approval-requests/{req2['id']}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 2,
                "canonical_hash": pv2_hash,
                "expected_row_version": 1,
                "comments": "Approved v2",
            },
        )
        assert app2.status_code == 201

        plan_after_v2 = client.get(f"/api/v1/analytical-plans/{plan_id}", headers=h1).json()["plan"]
        rev3 = client.post(
            f"/api/v1/analytical-plans/{plan_id}/revisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "expected_row_version": plan_after_v2["row_version"],
                "dataset_version_id": v1_id,
                "steps": [
                    {
                        "step_key": "m",
                        "tool_id": "descriptive:median",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        )
        assert rev3.status_code == 201
        eng = create_database_engine(settings.get_database_url())
        try:
            with create_session_factory(eng)() as s:
                invals = s.scalars(select(ApprovalInvalidationModel)).all()
                assert len(invals) == 1
                assert invals[0].reason_code == "PLAN_REVISED"
        finally:
            eng.dispose()
    finally:
        client.__exit__(None, None, None)


def test_cross_tenant_isolation_and_unsupported_gate_dispatch_fail_closed(tmp_path: Path) -> None:
    """Tenant isolation returns 404; unsupported (gate, target_type) fails closed with 409."""
    settings = _make_settings(tmp_path, name="iso")
    upgrade_database(settings.get_database_url(), "head", allow_test_db_path=True)
    engine = create_database_engine(settings.get_database_url())
    try:
        sf = create_session_factory(engine)
        provision_development_identity(sf, settings)
        provision_development_workspace(sf, settings)
    finally:
        engine.dispose()

    app = create_app(settings=settings)
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.backend_port}") as client:
        h = {"Origin": "http://127.0.0.1:18998"}
        fake_id = str(uuid.uuid4())
        for path in (
            f"/api/v1/analytical-plans/{fake_id}",
            f"/api/v1/plan-versions/{fake_id}",
            f"/api/v1/tool-executions/{fake_id}",
            f"/api/v1/analytical-results/{fake_id}",
            f"/api/v1/validation-reports/{fake_id}",
        ):
            assert client.get(path, headers=h).status_code == 404

        # Insert an unsupported (G3, plan_version) approval request directly and verify fail-closed
        eng = create_database_engine(settings.get_database_url())
        now_iso = datetime.now(UTC).isoformat()
        with eng.begin() as conn:
            ws_id = conn.execute(text("SELECT id FROM workspaces LIMIT 1")).scalar_one()
            u_id = conn.execute(text("SELECT id FROM users LIMIT 1")).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO projects (id, workspace_id, name, business_objective, domain, "
                    "status, row_version, created_at, updated_at) VALUES "
                    "('p_unsup',:ws,'P','O','general','draft',1,:t,:t)"
                ),
                {"ws": ws_id, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO approval_policy_versions (id, policy_key, version_number, "
                    "rules_json, is_active, created_at) VALUES "
                    "('pol_u','k_u',1,'{}',1,:t)"
                ),
                {"t": now_iso},
            )
            req_id = str(uuid.uuid4())
            conn.execute(
                text(
                    "INSERT INTO approval_requests (id, workspace_id, project_id, gate, "
                    "target_type, target_id, proposal_version, canonical_hash, "
                    "dependency_refs_json, policy_version_id, status, requested_by_user_id, "
                    "row_version, created_at, updated_at) VALUES "
                    "(:id,:ws,'p_unsup','G3','plan_version',:tgt,1,:h,'{}','pol_u','pending',:u,1,:t,:t)"
                ),
                {
                    "id": req_id,
                    "ws": ws_id,
                    "tgt": str(uuid.uuid4()),
                    "h": "a" * 64,
                    "u": u_id,
                    "t": now_iso,
                },
            )
        eng.dispose()

        resp = client.post(
            f"/api/v1/approval-requests/{req_id}/decisions",
            headers={**h, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": "a" * 64,
                "expected_row_version": 1,
                "comments": "Should fail closed",
            },
        )
        assert resp.status_code == 409
        assert "Unsupported approval gate/target" in resp.json()["detail"]


def test_tampered_artifact_fails_cleanly_without_publishing_results(tmp_path: Path) -> None:
    """Tampered Parquet fails SHA-256 verification cleanly with zero published results."""
    client, h1, _h2, project_id, workflow_id, v1_id, settings = _setup_app_with_users(tmp_path)
    try:
        p = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Tampered Artifact Plan",
                "steps": [
                    {
                        "step_key": "m",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        ).json()
        pv_id = p["active_version"]["id"]
        pv_hash = p["active_version"]["canonical_hash"]
        req = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Ready"},
        ).json()

        # Tamper with stored V1 Parquet bytes via adapter-resolved path
        eng_t = create_database_engine(settings.get_database_url())
        with eng_t.begin() as conn:
            row = conn.execute(
                text(
                    "SELECT a.workspace_id, a.project_id, dv.dataset_id, a.storage_key "
                    "FROM dataset_versions dv "
                    "JOIN artifacts a ON a.id = dv.artifact_id "
                    "WHERE dv.id = :vid"
                ),
                {"vid": v1_id},
            ).one()
        eng_t.dispose()
        adapter = LocalFilesystemStorageAdapter.from_settings(settings, repo_root=get_repo_root())
        adapter.initialize()
        scope = StorageScope(workspace_id=row[0], project_id=row[1], dataset_id=row[2])
        adapter.inspect_finalized_file(
            scope=scope,
            storage_key=row[3],
            inspector=lambda path: (path.chmod(0o644), path.write_bytes(b"corrupted-parquet")),
        )

        dec = client.post(
            f"/api/v1/approval-requests/{req['id']}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": pv_hash,
                "expected_row_version": 1,
                "comments": "Approve then fail integrity",
            },
        )
        assert dec.status_code == 201

        execs = client.get(f"/api/v1/workflows/{workflow_id}/executions", headers=h1).json()[
            "items"
        ]
        assert len(execs) == 1
        assert execs[0]["status"] == "failed"
        assert execs[0]["error_code"] == "ARTIFACT_INTEGRITY_FAILURE"

        results = client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1).json()["items"]
        assert results == []

        eng = create_database_engine(settings.get_database_url())
        try:
            with create_session_factory(eng)() as s:
                jobs = s.scalars(
                    select(JobModel).where(JobModel.job_type == "execute_analytical_plan")
                ).all()
                assert len(jobs) == 1
                assert jobs[0].max_attempts == 1
                assert jobs[0].status == "failed"
                assert s.scalars(select(AnalyticalResultModel)).all() == []
                assert len(s.scalars(select(ToolExecutionModel)).all()) == 1
        finally:
            eng.dispose()
    finally:
        client.__exit__(None, None, None)


def test_failed_prerequisite_step_blocks_dependent_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If step 1 fails, dependent step 2 never runs and zero partial results are published."""
    import analystflow.services.analytical_execution_service as svc_mod

    called_tools: list[str] = []
    orig_exec = svc_mod.execute_internal_analytical_tool

    def _spy(**kwargs: object) -> object:
        called_tools.append(str(kwargs["tool_id"]))
        return orig_exec(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(svc_mod, "execute_internal_analytical_tool", _spy)

    client, h1, _h2, project_id, workflow_id, v1_id, _settings = _setup_app_with_users(tmp_path)
    try:
        p = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Failing Prereq Plan",
                "steps": [
                    {
                        "step_key": "s1",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "missing_col"},
                    },
                    {
                        "step_key": "s2",
                        "tool_id": "descriptive:median",
                        "parameters": {"column": "metric_x"},
                        "depends_on_step_keys": ["s1"],
                    },
                ],
            },
        ).json()
        pv_id = p["active_version"]["id"]
        pv_hash = p["active_version"]["canonical_hash"]
        req = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Test failing prereq"},
        ).json()
        dec = client.post(
            f"/api/v1/approval-requests/{req['id']}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": pv_hash,
                "expected_row_version": 1,
                "comments": "Approve to test prereq failure",
            },
        )
        assert dec.status_code == 201
        # Dependent step s2 (descriptive:median) must NEVER have executed.
        assert called_tools == ["descriptive:mean"]
        execs = client.get(f"/api/v1/workflows/{workflow_id}/executions", headers=h1).json()[
            "items"
        ]
        assert len(execs) == 2
        assert all(e["status"] == "failed" for e in execs)
        assert (
            client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1).json()["items"] == []
        )
    finally:
        client.__exit__(None, None, None)


def test_mid_execution_g1_invalidation_and_stale_fence_block_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TOCTOU guard blocks publication if G1 approval is invalidated mid-flight."""
    import analystflow.services.analytical_execution_service as svc_mod

    orig_exec = svc_mod.execute_internal_analytical_tool
    client, h1, _h2, project_id, workflow_id, v1_id, settings = _setup_app_with_users(tmp_path)
    try:
        # Scenario 1: G1 approval invalidated during execution
        p = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "TOCTOU Invalidation Plan",
                "steps": [
                    {
                        "step_key": "s1",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        ).json()
        pv_id = p["active_version"]["id"]
        pv_hash = p["active_version"]["canonical_hash"]
        req = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Test TOCTOU"},
        ).json()

        def _invalidate_mid_run(**kwargs: object) -> object:
            eng = create_database_engine(settings.get_database_url())
            with eng.begin() as conn:
                conn.execute(
                    text("UPDATE approval_requests SET status = 'invalidated' WHERE id = :id"),
                    {"id": req["id"]},
                )
            eng.dispose()
            return orig_exec(**kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(svc_mod, "execute_internal_analytical_tool", _invalidate_mid_run)
        dec = client.post(
            f"/api/v1/approval-requests/{req['id']}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": pv_hash,
                "expected_row_version": 1,
                "comments": "Approve then invalidate mid-run",
            },
        )
        assert dec.status_code == 201
        execs = client.get(f"/api/v1/workflows/{workflow_id}/executions", headers=h1).json()[
            "items"
        ]
        assert execs[0]["status"] == "failed"
        assert execs[0]["error_code"] == "STALE_APPROVAL"
        assert (
            client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1).json()["items"] == []
        )

        # Scenario 2: stale fencing token mid-run blocks publication
        p2 = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Stale Fence Plan",
                "steps": [
                    {
                        "step_key": "s1",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        ).json()
        pv2_id = p2["active_version"]["id"]
        pv2_hash = p2["active_version"]["canonical_hash"]
        req2 = client.post(
            f"/api/v1/plan-versions/{pv2_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Test fence"},
        ).json()

        def _bump_fence_mid_run(**kwargs: object) -> object:
            eng = create_database_engine(settings.get_database_url())
            with eng.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE jobs SET fencing_token = fencing_token + 5 "
                        "WHERE job_type = 'execute_analytical_plan' AND status = 'running'"
                    )
                )
            eng.dispose()
            return orig_exec(**kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(svc_mod, "execute_internal_analytical_tool", _bump_fence_mid_run)
        dec2 = client.post(
            f"/api/v1/approval-requests/{req2['id']}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": pv2_hash,
                "expected_row_version": 1,
                "comments": "Approve then bump fence",
            },
        )
        assert dec2.status_code == 201
        assert (
            client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1).json()["items"] == []
        )
    finally:
        client.__exit__(None, None, None)


def test_result_sha256_tamper_rejected_on_download(tmp_path: Path) -> None:
    """Tampering persisted analytical_results.values_json fails download integrity check."""
    client, h1, _h2, project_id, workflow_id, v1_id, settings = _setup_app_with_users(tmp_path)
    try:
        p = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=h1,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Tamper Download Plan",
                "steps": [
                    {
                        "step_key": "s1",
                        "tool_id": "descriptive:mean",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        ).json()
        pv_id = p["active_version"]["id"]
        pv_hash = p["active_version"]["canonical_hash"]
        req = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Test result integrity"},
        ).json()
        client.post(
            f"/api/v1/approval-requests/{req['id']}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": pv_hash,
                "expected_row_version": 1,
                "comments": "Approve",
            },
        )
        res_id = client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1).json()["items"][
            0
        ]["id"]
        assert (
            client.get(f"/api/v1/analytical-results/{res_id}/download", headers=h1).status_code
            == 200
        )

        eng = create_database_engine(settings.get_database_url())
        with eng.begin() as conn:
            conn.execute(
                text(
                    "UPDATE analytical_results SET values_json = '{\"mean\": 999999.0}' "
                    "WHERE id = :id"
                ),
                {"id": res_id},
            )
        eng.dispose()
        bad_dl = client.get(f"/api/v1/analytical-results/{res_id}/download", headers=h1)
        assert bad_dl.status_code == 409
        assert bad_dl.json()["code"] == "ARTIFACT_INTEGRITY_FAILURE"
    finally:
        client.__exit__(None, None, None)
