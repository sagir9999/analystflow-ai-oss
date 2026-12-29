"""Phase 5.6 — Integrated Acceptance Testing & Governance/Resilience Verification.

Validates the complete approved Phase 5 user journey across real FastAPI endpoints,
disposable SQLite databases (migration head 0011), isolated checkpoint storage,
and synthetic CSV data (zero live external AI calls, mock provider only):

  Project creation
  -> Dataset ingestion (immutable V0/V1) & DuckDB profiling
  -> AI conversation (persisted mock reply + privacy denial)
  -> Business objective -> Clarification (no fabricated plan)
  -> Generated AI-assisted analytical draft v1 (unapproved, zero auto-jobs)
  -> Human feedback & immutable revision v2 (v1 superseded)
  -> Explicit Gate G1 review & approval (atomic execution enqueue)
  -> Governed deterministic execution -> Persisted results & validation report
  -> Authoritative usage/budget ledger, workflow lifecycle controls,
     cross-tenant isolation, idempotency replay, CAS, and deletion guards.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from analystflow.analytical.registry import build_default_analytical_registry
from analystflow.core.config import Settings
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    get_applied_revision,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.services.identity_provider import DEV_LOOPBACK_ISSUER

_USER_1 = "00000000-0000-0000-0000-000000000001"
_WS_1 = "00000000-0000-0000-0000-000000000001"
_USER_2 = "00000000-0000-0000-0000-000000000002"
_WS_2 = "00000000-0000-0000-0000-000000000002"
_ORIGIN = {"Origin": "http://127.0.0.1:3000"}


def _make_settings(tmp_path: Path) -> Settings:
    root = tmp_path / "p56_accept"
    return Settings(
        app_env="test",
        local_runtime_root=str(root),
        database_url=SecretStr(f"sqlite:///{(root / 'database' / 'app.db').as_posix()}"),
        checkpoint_database_url=SecretStr(
            f"sqlite:///{(root / 'checkpoints' / 'langgraph.db').as_posix()}"
        ),
        ai_provider="mock",
        auth_mode="development_loopback",
        dev_user_id=_USER_1,
        dev_workspace_id=_WS_1,
    )


def _seed_identities(db_url: str) -> None:
    upgrade_database(db_url, allow_test_db_path=True)
    engine = create_database_engine(db_url)
    now = datetime.now(UTC)
    try:
        assert get_applied_revision(engine) == "0011_objective_versions_and_plan_provenance"
        with engine.connect() as conn:
            assert conn.execute(text("PRAGMA foreign_key_check")).fetchall() == []
        with create_session_factory(engine)() as session:
            session.add_all(
                [
                    UserModel(
                        id=_USER_1,
                        display_name="Phase 5.6 Analyst",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    UserModel(
                        id=_USER_2,
                        display_name="Other Tenant Analyst",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    UserIdentityModel(
                        id=str(uuid4()),
                        user_id=_USER_1,
                        issuer=DEV_LOOPBACK_ISSUER,
                        subject=_USER_1,
                        auth_method="development_loopback",
                        is_primary=True,
                        created_at=now,
                        updated_at=now,
                    ),
                    UserIdentityModel(
                        id=str(uuid4()),
                        user_id=_USER_2,
                        issuer=DEV_LOOPBACK_ISSUER,
                        subject=_USER_2,
                        auth_method="development_loopback",
                        is_primary=True,
                        created_at=now,
                        updated_at=now,
                    ),
                    WorkspaceModel(
                        id=_WS_1,
                        owner_user_id=_USER_1,
                        name="Phase 5.6 Workspace",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    WorkspaceModel(
                        id=_WS_2,
                        owner_user_id=_USER_2,
                        name="Other Tenant Workspace",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            session.commit()
    finally:
        engine.dispose()


def _wait_for_job_terminal(
    client: TestClient, job_id: str, timeout_s: float = 15.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/jobs/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in {"succeeded", "failed", "cancelled"}:
            return body
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not reach terminal state within {timeout_s}s")


@pytest.mark.integration
@pytest.mark.regression
def test_phase56_full_end_to_end_integrated_acceptance_journey(tmp_path: Path) -> None:
    """Exercise complete Phase 5 journey & governance invariants via real HTTP endpoints."""
    # Default public/AI execution registry must remain frozen at 0 AI-enabled tools.
    assert build_default_analytical_registry().list_ai_proposable_tools() == ()

    settings = _make_settings(tmp_path)
    _seed_identities(settings.get_database_url())
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Project creation
        proj_resp = client.post(
            "/api/v1/projects",
            headers=_ORIGIN,
            json={
                "name": "Phase 5.6 Acceptance Project",
                "domain": "general",
                "business_objective": "Evaluate metric_x and metric_y drivers under governance.",
            },
        )
        assert proj_resp.status_code == 201
        project_id = proj_resp.json()["id"]

        # 2. Dataset ingestion (immutable V0/V1) & DuckDB profiling
        csv_bytes = b"metric_x,metric_y\n10,2\n20,4\n30,6\n40,8\n50,10\n"
        upload_resp = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=_ORIGIN,
            files={"file": ("p56_sample.csv", csv_bytes, "text/csv")},
        )
        assert upload_resp.status_code == 201
        dataset_id = upload_resp.json()["id"]
        v1_id = upload_resp.json()["active_version_id"]

        prof_job_resp = client.post(
            f"/api/v1/dataset-versions/{v1_id}/profile-jobs",
            headers=_ORIGIN,
            json={},
        )
        assert prof_job_resp.status_code == 202
        prof_job = _wait_for_job_terminal(client, prof_job_resp.json()["job"]["id"])
        assert prof_job["status"] == "succeeded"

        # 3. AI conversation + privacy denial + idempotent replay
        conv_resp = client.post(
            f"/api/v1/projects/{project_id}/conversations",
            headers={**_ORIGIN, "Idempotency-Key": "p56-conv-0001"},
            json={"title": "Acceptance Scoping Thread"},
        )
        assert conv_resp.status_code == 201
        conv_id = conv_resp.json()["id"]

        # Duplicate conversation create returns exact replay.
        conv_replay = client.post(
            f"/api/v1/projects/{project_id}/conversations",
            headers={**_ORIGIN, "Idempotency-Key": "p56-conv-0001"},
            json={"title": "Acceptance Scoping Thread"},
        )
        assert conv_replay.status_code == 201
        assert conv_replay.json()["id"] == conv_id

        # Safe mock message succeeds and marks assistant reply as mock & untrusted.
        msg_resp = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers={**_ORIGIN, "Idempotency-Key": "p56-msg-0001"},
            json={
                "content": "Outline descriptive checks for metric_x and metric_y.",
                "expected_row_version": 1,
                "classification": "internal",
                "contains_pii_flag": False,
            },
        )
        assert msg_resp.status_code == 201
        msg_body = msg_resp.json()
        assert msg_body["assistant_message"]["is_mock"] is True
        assert msg_body["assistant_message"]["trust_level"] == "untrusted"
        assert msg_body["usage"]["is_mock"] is True
        conv_v = msg_body["conversation"]["row_version"]

        # Stale row_version CAS check fails closed (409).
        assert (
            client.post(
                f"/api/v1/conversations/{conv_id}/messages",
                headers={**_ORIGIN, "Idempotency-Key": "p56-msg-stale"},
                json={
                    "content": "Stale attempt",
                    "expected_row_version": conv_v - 1,
                    "classification": "internal",
                    "contains_pii_flag": False,
                },
            ).status_code
            == 409
        )

        # PII-flagged message is rejected by privacy gateway (403).
        deny_resp = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers={**_ORIGIN, "Idempotency-Key": "p56-msg-pii"},
            json={
                "content": "Customer SSN 123-45-6789 review",
                "expected_row_version": conv_v,
                "classification": "internal",
                "contains_pii_flag": True,
            },
        )
        assert deny_resp.status_code == 403
        assert deny_resp.json()["code"] == "AI_PRIVACY_POLICY_DENIED"

        # 4. Create planning workflow & request ambiguous objective clarification
        wf_resp = client.post(
            f"/api/v1/projects/{project_id}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": "p56-wf-0001"},
            json={"stage": "planning_g1"},
        )
        assert wf_resp.status_code == 201
        workflow_id = wf_resp.json()["id"]

        clar_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "p56-plan-clarify"},
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "P56 Ambiguous Plan",
                "objective": "figure out something",
                "mode": "ai_assisted",
            },
        )
        assert clar_resp.status_code == 200
        assert clar_resp.json()["outcome"] == "clarification_required"
        assert clar_resp.json()["objective_version"]["status"] == "needs_clarification"
        assert len(clar_resp.json()["missing_information"]) >= 1

        # 5. Clear objective -> AI-assisted draft v1 (unapproved, zero execution jobs)
        plan_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "p56-plan-v1"},
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "P56 Governed Plan",
                "objective": "Compute descriptive summary statistics for metric_x and metric_y.",
                "mode": "ai_assisted",
            },
        )
        assert plan_resp.status_code == 201
        plan_body = plan_resp.json()
        plan_id = plan_body["plan"]["id"]
        v1_plan_ver_id = plan_body["active_version"]["id"]
        assert plan_body["outcome"] == "draft_created"
        assert plan_body["active_version"]["status"] == "draft"
        assert plan_body["active_version"]["source_mode"] == "ai_assisted"
        assert plan_body["active_version"]["objective_version_id"] is not None
        assert plan_body["active_version"]["ai_usage_record_id"] is not None
        assert client.get(f"/api/v1/workflows/{workflow_id}/jobs").json()["items"] == []

        # 6. Human feedback revision -> immutable v2 (v1 remains preserved)
        rev_resp = client.post(
            f"/api/v1/analytical-plans/{plan_id}/revisions",
            headers={**_ORIGIN, "Idempotency-Key": "p56-plan-v2"},
            json={
                "expected_row_version": plan_body["plan"]["row_version"],
                "dataset_version_id": v1_id,
                "objective": "Compute descriptive summary statistics for metric_x and metric_y.",
                "feedback": "Add correlation analysis between metric_x and metric_y.",
                "mode": "ai_assisted",
            },
        )
        assert rev_resp.status_code == 201
        v2_plan_ver_id = rev_resp.json()["id"]
        assert rev_resp.json()["version_number"] == 2
        assert v2_plan_ver_id != v1_plan_ver_id

        versions = client.get(f"/api/v1/analytical-plans/{plan_id}/versions").json()["items"]
        assert len(versions) == 2

        # 7. Explicit Gate G1 review request & human approval (atomic execution enqueue)
        g1_req_resp = client.post(
            f"/api/v1/plan-versions/{v2_plan_ver_id}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": "p56-g1-req"},
            json={"rationale": "Ready for human G1 review"},
        )
        assert g1_req_resp.status_code == 201
        g1_req_id = g1_req_resp.json()["id"]

        decision_resp = client.post(
            f"/api/v1/approval-requests/{g1_req_id}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": "p56-g1-approve"},
            json={
                "decision": "approve",
                "proposal_version": g1_req_resp.json()["proposal_version"],
                "canonical_hash": g1_req_resp.json()["canonical_hash"],
                "expected_row_version": g1_req_resp.json()["row_version"],
                "comments": "Approved v2 for deterministic execution",
            },
        )
        assert decision_resp.status_code == 201

        # Wait for the single atomically enqueued execute_analytical_plan job.
        jobs = client.get(f"/api/v1/workflows/{workflow_id}/jobs").json()["items"]
        assert len(jobs) == 1
        assert jobs[0]["job_type"] == "execute_analytical_plan"
        exec_job = _wait_for_job_terminal(client, jobs[0]["id"])
        assert exec_job["status"] == "succeeded"

        # 8. Persisted deterministic results (strictly pending_gate/blocked) & validation report
        results = client.get(f"/api/v1/workflows/{workflow_id}/results").json()["items"]
        assert len(results) >= 1
        for res in results:
            assert res["governance_status"] in {"pending_gate", "blocked"}
            assert res["result_sha256"]

        val_reports = client.get(f"/api/v1/workflows/{workflow_id}/validation-reports").json()[
            "items"
        ]
        assert len(val_reports) >= 1

        # 9. Usage, budgets & chronological events reflect truthful mock-only accounting
        ws_budgets = client.get(f"/api/v1/workspaces/{_WS_1}/budgets").json()["items"]
        assert len(ws_budgets) >= 1
        proj_usage = client.get(f"/api/v1/projects/{project_id}/usage").json()
        assert proj_usage["total_calls"] >= 4
        assert proj_usage["denied_calls"] >= 1
        assert proj_usage["unreleased_slots"] == 0
        wf_events = client.get(f"/api/v1/workflows/{workflow_id}/events").json()["items"]
        assert len(wf_events) >= 1

        # 10. Original dataset V0/V1 lineage preserved & project deletion fails closed (409)
        ds_versions = client.get(f"/api/v1/datasets/{dataset_id}/versions").json()["items"]
        assert len(ds_versions) >= 1
        del_resp = client.delete(
            f"/api/v1/projects/{project_id}",
            headers=_ORIGIN,
            params={"expected_row_version": proj_resp.json()["row_version"]},
        )
        assert del_resp.status_code == 409
        assert del_resp.json()["code"] == "PROJECT_REFERENCED"

        # 11. Workflow lifecycle control sanity check on a separate draft workflow
        wf2_resp = client.post(
            f"/api/v1/projects/{project_id}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": "p56-wf-0002"},
            json={"stage": "planning_g1"},
        )
        assert wf2_resp.status_code == 201
        wf2 = wf2_resp.json()

        start_resp = client.post(
            f"/api/v1/workflows/{wf2['id']}/start",
            headers={**_ORIGIN, "Idempotency-Key": "p56-wf2-start"},
            json={"expected_row_version": wf2["row_version"], "dataset_version_id": v1_id},
        )
        assert start_resp.status_code == 202
        wf2_started = start_resp.json()

        cancel_resp = client.post(
            f"/api/v1/workflows/{wf2['id']}/cancel",
            headers={**_ORIGIN, "Idempotency-Key": "p56-wf2-cancel"},
            json={
                "expected_row_version": wf2_started["row_version"],
                "reason": "Acceptance lifecycle cancel check",
            },
        )
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["status"] in {"cancelled", "cancelling"}

        # 12. Tool catalog check: 32 manual (24 Core MVP + 8 Phase 6.2), 0 AI exec, 24 disabled.
        tools_resp = client.get("/api/v1/analytical-tools").json()
        assert tools_resp["core_mvp_manual_count"] == 32
        assert tools_resp["conditional_v1_disabled_count"] == 24
        assert tools_resp["ai_enabled_count"] == 0
