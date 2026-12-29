"""Phase 5.3 deterministic tests for LangGraph orchestration and workflow/job control APIs.

Covers:
- Migration `0009 -> 0010 -> 0009 -> 0010` on populated disposable SQLite DBs + `jobs` unchanged.
- Safe downgrade refusal when `workflow_steps` or orchestration metadata exists.
- Legal and illegal transitions from `HUMAN_GOVERNANCE.md`.
- Checkpoint serialization security (`pickle_fallback=False`, strict allowlist, zero secrets/rows).
- Checkpoint persistence, `interrupt(...)`, and restart recovery across fresh saver/engine.
- Both crash windows (app DB committed / checkpoint stale; checkpoint active / DB cancelled).
- Concurrent `start`/`resume` idempotency replay, changed-payload 409, and CAS 409.
- G1 approval resume OBSERVES existing `execute_analytical_plan` job without duplicating.
- G2 approval resume does NOT auto-execute transformations without explicit execution action.
- Approval invalidation during suspension (`409 STALE_APPROVAL`).
- Retry exhaustion (`max_retries=2`), non-retryable error codes, and budget pauses.
- Cancellation semantics: queued cancelled + fenced; running fenced honestly as `cancelling`.
- Cross-tenant isolation (`404`), `workflow_steps` blocks `DELETE /projects/{id}` (`409`).
- Zero live AI calls, zero AI-enabled tools, zero `sqlite-vec` imported/loaded.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from analystflow.ai.graph import (
    GRAPH_SCHEMA_VERSION,
    LEGAL_WORKFLOW_TRANSITIONS,
    IsolatedSqliteCheckpointer,
    WorkflowGraphState,
    assert_json_safe_state,
    build_hardened_serde,
    build_workflow_graph,
    is_legal_transition,
)
from analystflow.ai.graph.workflow_graph import GraphCallbacks
from analystflow.analytical.registry import build_default_analytical_registry
from analystflow.core.config import Settings
from analystflow.infrastructure.database import (
    Base,
    create_database_engine,
    create_session_factory,
    downgrade_database,
    get_applied_revision,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.ai_models import BudgetModel
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.preprocessing_models import (
    ApprovalDecisionModel,
    ApprovalInvalidationModel,
    ApprovalPolicyVersionModel,
    ApprovalRequestModel,
    WorkflowModel,
)
from analystflow.repositories.profiling_models import JobModel
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.identity_provider import DEV_LOOPBACK_ISSUER

_USER_1 = "00000000-0000-0000-0000-000000000001"
_WS_1 = "00000000-0000-0000-0000-000000000001"
_USER_2 = "00000000-0000-0000-0000-000000000002"
_WS_2 = "00000000-0000-0000-0000-000000000002"
_ORIGIN = {"Origin": "http://127.0.0.1:3000"}


def _make_settings(tmp_path: Path, name: str = "p53") -> Settings:
    runtime_root = tmp_path / name
    db_file = runtime_root / "database" / "app.db"
    cp_file = runtime_root / "checkpoints" / "langgraph.db"
    return Settings(
        app_env="test",
        local_runtime_root=str(runtime_root),
        database_url=SecretStr(f"sqlite:///{db_file.as_posix()}"),
        checkpoint_database_url=SecretStr(f"sqlite:///{cp_file.as_posix()}"),
        ai_provider="mock",
    )


def _seed_env(db_url: str) -> tuple[str, str, str, str, str]:
    upgrade_database(db_url, allow_test_db_path=True)
    engine = create_database_engine(db_url)
    sf = create_session_factory(engine)
    now = datetime.now(UTC)
    proj_1, proj_2 = str(uuid4()), str(uuid4())
    wf_1, wf_2 = str(uuid4()), str(uuid4())
    policy_id = str(uuid4())
    try:
        with sf() as session:
            session.add_all(
                [
                    UserModel(
                        id=_USER_1,
                        display_name="Owner One",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    UserModel(
                        id=_USER_2,
                        display_name="Owner Two",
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
                        name="WS One",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    WorkspaceModel(
                        id=_WS_2,
                        owner_user_id=_USER_2,
                        name="WS Two",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ProjectModel(
                        id=proj_1,
                        workspace_id=_WS_1,
                        name="P53 Proj 1",
                        description="Test project 1",
                        business_objective="Verify orchestration",
                        domain="sales",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ProjectModel(
                        id=proj_2,
                        workspace_id=_WS_2,
                        name="P53 Proj 2",
                        description="Test project 2",
                        business_objective="Tenant isolation",
                        domain="finance",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ApprovalPolicyVersionModel(
                        id=policy_id,
                        policy_key="default_mvp",
                        version_number=1,
                        rules_json="{}",
                        is_active=True,
                        created_at=now,
                    ),
                ]
            )
            session.flush()
            session.add_all(
                [
                    WorkflowModel(
                        id=wf_1,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        created_by_user_id=_USER_1,
                        status="draft",
                        stage="planning_g1",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    WorkflowModel(
                        id=wf_2,
                        workspace_id=_WS_2,
                        project_id=proj_2,
                        created_by_user_id=_USER_2,
                        status="draft",
                        stage="planning_g1",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            session.commit()
    finally:
        engine.dispose()
    return proj_1, proj_2, wf_1, wf_2, policy_id


@pytest.mark.integration
@pytest.mark.migration
@pytest.mark.regression
def test_migration_0010_populated_upgrade_downgrade_and_jobs_unchanged(tmp_path: Path) -> None:
    db_file = tmp_path / "mig0010.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    now_iso = datetime.now(UTC).isoformat()
    pid, wf_id = str(uuid4()), str(uuid4())

    upgrade_database(
        db_url, "0009_ai_usage_budget_conversation_foundation", allow_test_db_path=True
    )
    engine = create_database_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, display_name, status, row_version, "
                    "created_at, updated_at) VALUES (:u, 'Seed', 'active', 1, :t, :t)"
                ),
                {"u": _USER_1, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO workspaces (id, owner_user_id, name, status, row_version, "
                    "created_at, updated_at) VALUES (:w, :u, 'WS', 'active', 1, :t, :t)"
                ),
                {"w": _WS_1, "u": _USER_1, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO projects (id, workspace_id, name, description, "
                    "business_objective, domain, status, row_version, created_at, updated_at) "
                    "VALUES (:p, :w, 'P', 'D', 'O', 'sales', 'active', 1, :t, :t)"
                ),
                {"p": pid, "w": _WS_1, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO workflows (id, workspace_id, project_id, created_by_user_id, "
                    "status, stage, row_version, created_at, updated_at) "
                    "VALUES (:wf, :w, :p, :u, 'draft', 'planning_g1', 1, :t, :t)"
                ),
                {"wf": wf_id, "w": _WS_1, "p": pid, "u": _USER_1, "t": now_iso},
            )
    finally:
        engine.dispose()

    upgrade_database(db_url, "0010_langgraph_workflow_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0010_langgraph_workflow_foundation"
        with engine.connect() as conn:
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
                            (obj_type == "table" and name == "objective_versions")
                            or (
                                obj_type == "column"
                                and getattr(getattr(obj, "table", None), "name", None)
                                == "plan_versions"
                                and name in phase54_pv_cols
                            )
                            or (obj_type == "index" and name in phase54_pv_idxs)
                            or (obj_type == "foreign_key_constraint" and name in phase54_pv_fks)
                        )
                    )
                },
            )
            assert compare_metadata(ctx, Base.metadata) == []
            assert conn.execute(text("PRAGMA foreign_key_check")).fetchall() == []
            assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
            row = conn.execute(
                text(
                    "SELECT status, retry_count, max_retries, thread_id "
                    "FROM workflows WHERE id = :id"
                ),
                {"id": wf_id},
            ).one()
            assert tuple(row) == ("draft", 0, 2, None)
            # Confirm `jobs` schema stays unchanged (no orchestrate_workflow job type!).
            jobs_sql = conn.execute(
                text("SELECT sql FROM sqlite_master WHERE type='table' AND name='jobs'")
            ).scalar_one()
            assert "orchestrate_workflow" not in str(jobs_sql)

        # Unique partial index rejects duplicate non-null thread_id.
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE workflows SET thread_id = 'tid-unique-1' WHERE id = :id"),
                {"id": wf_id},
            )
        wf_2 = str(uuid4())
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO workflows (id, workspace_id, project_id, created_by_user_id, "
                    "status, stage, thread_id, retry_count, max_retries, row_version, "
                    "created_at, updated_at) "
                    "VALUES (:wf, :w, :p, :u, 'draft', 'planning_g1', 'tid-unique-1', 0, 2, "
                    "1, :t, :t)"
                ),
                {"wf": wf_2, "w": _WS_1, "p": pid, "u": _USER_1, "t": now_iso},
            )
    finally:
        engine.dispose()

    # Downgrade MUST refuse when workflows carries orchestration metadata.
    with pytest.raises(RuntimeError, match="Refusing downgrade from 0010"):
        downgrade_database(
            db_url, "0009_ai_usage_budget_conversation_foundation", allow_test_db_path=True
        )

    # Clear metadata -> clean round-trip 0010 -> 0009 -> 0010.
    engine = create_database_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE workflows SET thread_id = NULL WHERE id = :id"), {"id": wf_id}
            )
    finally:
        engine.dispose()

    downgrade_database(
        db_url, "0009_ai_usage_budget_conversation_foundation", allow_test_db_path=True
    )
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0009_ai_usage_budget_conversation_foundation"
        with engine.connect() as conn:
            assert "workflow_steps" not in set(inspect(conn).get_table_names())
            assert conn.execute(text("PRAGMA foreign_key_check")).fetchall() == []
    finally:
        engine.dispose()

    upgrade_database(db_url, "0010_langgraph_workflow_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0010_langgraph_workflow_foundation"
    finally:
        engine.dispose()


@pytest.mark.regression
def test_legal_and_illegal_workflow_transitions_and_serialization_security() -> None:
    assert is_legal_transition("draft", "queued")
    assert is_legal_transition("awaiting_approval", "rejected")
    assert is_legal_transition("failed", "queued")
    assert is_legal_transition("cancelling", "cancelled")
    assert not is_legal_transition("rejected", "queued")
    assert not is_legal_transition("rejected", "running")
    assert not is_legal_transition("cancelled", "queued")
    assert not is_legal_transition("published", "draft")
    assert not is_legal_transition("draft", "completed")
    assert len(LEGAL_WORKFLOW_TRANSITIONS) == 14

    # Strict primitive-only state rejects arbitrary keys and non-primitives.
    assert_json_safe_state({"workflow_id": "w1", "retry_count": 0, "cancel_requested": False})
    with pytest.raises(ValueError, match="Disallowed key"):
        assert_json_safe_state({"prompt": "secret prompt"})
    with pytest.raises(ValueError, match="Non-primitive value"):
        assert_json_safe_state({"active_job_id": {"nested": "bad"}})

    # Hardened serde disables pickle fallback and allows zero custom modules.
    serde = build_hardened_serde()
    assert serde.pickle_fallback is False

    # Zero AI-enabled tools and zero sqlite-vec imported.
    assert build_default_analytical_registry().list_ai_proposable_tools() == ()
    assert "sqlite_vec" not in sys.modules


@pytest.mark.integration
@pytest.mark.regression
def test_checkpoint_persistence_restart_recovery_and_strict_primitives(tmp_path: Path) -> None:
    cp_path = tmp_path / "cp" / "langgraph.db"
    cp1 = IsolatedSqliteCheckpointer(cp_path)
    try:
        saver1 = cp1.ensure_initialized()

        def _validate(_state: WorkflowGraphState) -> dict[str, Any]:
            return {"next_action": "interrupt", "status": "awaiting_approval"}

        def _verify(_state: WorkflowGraphState, resume: Any) -> dict[str, Any]:
            return {
                "last_approval_decision_id": str(resume["approval_decision_id"]),
                "next_action": "finalize",
                "status": "queued",
            }

        def _noop(_state: WorkflowGraphState) -> dict[str, Any]:
            return {}

        callbacks = GraphCallbacks(
            validate_context=_validate,
            verify_decision=_verify,
            observe_or_dispatch=_noop,
            record_pause=_noop,
            record_failure=_noop,
            record_cancel=_noop,
            record_finalize=_noop,
        )
        graph1 = build_workflow_graph(checkpointer=saver1, callbacks=callbacks)
        config: dict[str, Any] = {"configurable": {"thread_id": "srv-thread-001"}}
        graph1.invoke(
            WorkflowGraphState(
                graph_schema_version=GRAPH_SCHEMA_VERSION,
                workflow_id="wf-1",
                workspace_id=_WS_1,
                project_id="p-1",
                lineage_id="lin-1",
                thread_id="srv-thread-001",
                stage="planning_g1",
                status="queued",
                pending_approval_request_id="req-1",
                retry_count=0,
                max_retries=2,
                cancel_requested=False,
            ),
            config=config,
        )
        snap1 = graph1.get_state(config)
        assert snap1.next == ("await_gate_interrupt",)
    finally:
        cp1.close()

    # Reopen a brand-new checkpointer instance (simulated process restart).
    from langgraph.types import Command

    cp2 = IsolatedSqliteCheckpointer(cp_path)
    try:
        saver2 = cp2.ensure_initialized()
        graph2 = build_workflow_graph(checkpointer=saver2, callbacks=callbacks)
        config2: dict[str, Any] = {"configurable": {"thread_id": "srv-thread-001"}}
        assert graph2.get_state(config2).next == ("await_gate_interrupt",)
        resumed = graph2.invoke(
            Command(resume={"approval_decision_id": "dec-999"}),
            config=config2,
        )
        assert resumed["last_approval_decision_id"] == "dec-999"
        assert graph2.get_state(config2).next == ()
    finally:
        cp2.close()


@pytest.mark.integration
@pytest.mark.regression
def test_api_g1_g2_resume_invalidation_retry_cancel_budget_and_deletion(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path)
    db_url = settings.get_database_url()
    proj_1, _proj_2, wf_1, wf_2, policy_id = _seed_env(db_url)
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Cross-tenant workflow isolation returns 404.
        assert client.get(f"/api/v1/workflows/{wf_2}/steps").status_code == 404
        assert client.get(f"/api/v1/workflows/{wf_2}/events").status_code == 404
        assert client.get(f"/api/v1/workflows/{wf_2}/progress").status_code == 404
        assert client.get(f"/api/v1/workflows/{wf_2}/jobs").status_code == 404
        assert (
            client.post(
                f"/api/v1/workflows/{wf_2}/start",
                headers={**_ORIGIN, "Idempotency-Key": "xtenant-start-01"},
                json={"expected_row_version": 1},
            ).status_code
            == 404
        )

        # 2. Seed a pending G1 approval request + existing atomically enqueued G1 job.
        now = datetime.now(UTC)
        g1_req_id = str(uuid4())
        g1_dec_id = str(uuid4())
        g1_job_id = str(uuid4())
        g1_hash = "a" * 64
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                session.add(
                    ApprovalRequestModel(
                        id=g1_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        gate="G1",
                        target_type="plan_version",
                        target_id=str(uuid4()),
                        proposal_version=1,
                        canonical_hash=g1_hash,
                        dependency_refs_json="{}",
                        policy_version_id=policy_id,
                        status="pending",
                        requested_by_user_id=_USER_1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        # 3. Start workflow -> hits Gate G1 interrupt (`awaiting_approval`), exact replay works.
        start_resp = client.post(
            f"/api/v1/workflows/{wf_1}/start",
            headers={**_ORIGIN, "Idempotency-Key": "wf-start-000001"},
            json={"expected_row_version": 1},
        )
        assert start_resp.status_code == 202
        start_body = start_resp.json()
        assert start_body["status"] == "awaiting_approval"
        assert start_body["thread_id"] is not None
        assert start_body["lineage_id"] is not None
        assert start_body["graph_schema_version"] == GRAPH_SCHEMA_VERSION

        replay_resp = client.post(
            f"/api/v1/workflows/{wf_1}/start",
            headers={**_ORIGIN, "Idempotency-Key": "wf-start-000001"},
            json={"expected_row_version": 1},
        )
        assert replay_resp.status_code == 202
        assert replay_resp.json()["thread_id"] == start_body["thread_id"]

        conflict_resp = client.post(
            f"/api/v1/workflows/{wf_1}/start",
            headers={**_ORIGIN, "Idempotency-Key": "wf-start-000001"},
            json={"expected_row_version": 99},
        )
        assert conflict_resp.status_code == 409
        assert conflict_resp.json()["code"] == "IDEMPOTENCY_CONFLICT"

        # 4. Resume without approval_decision_id fails closed (`409 STALE_APPROVAL`).
        no_dec = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-resume-nodec1"},
            json={"expected_row_version": 2},
        )
        assert no_dec.status_code == 409
        assert no_dec.json()["code"] == "STALE_APPROVAL"

        # 5. Record approved G1 decision + existing enqueued job, then verify resume OBSERVES
        #    that single job without creating a duplicate!
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                req_row = session.get(ApprovalRequestModel, g1_req_id)
                assert req_row is not None
                req_row.status = "approved"
                session.add(
                    ApprovalDecisionModel(
                        id=g1_dec_id,
                        approval_request_id=g1_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        actor_user_id=_USER_1,
                        decision="approve",
                        canonical_hash=g1_hash,
                        policy_version_id=policy_id,
                        created_at=now,
                    )
                )
                session.add(
                    JobModel(
                        id=g1_job_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        created_by_user_id=_USER_1,
                        job_type="execute_analytical_plan",
                        status="queued",
                        fencing_token=1,
                        attempt_count=0,
                        max_attempts=1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        res_g1 = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-resume-g1-001"},
            json={
                "expected_row_version": 2,
                "approval_decision_id": g1_dec_id,
                "expected_canonical_hash": g1_hash,
            },
        )
        assert res_g1.status_code == 200
        assert res_g1.json()["active_job_id"] == g1_job_id
        jobs_list = client.get(f"/api/v1/workflows/{wf_1}/jobs").json()["items"]
        assert len(jobs_list) == 1  # ZERO duplicate job created!

        # 6. Read-only steps / events / progress / jobs endpoints return accurate factual counts.
        steps = client.get(f"/api/v1/workflows/{wf_1}/steps").json()["items"]
        assert len(steps) >= 2
        events = client.get(f"/api/v1/workflows/{wf_1}/events").json()["items"]
        assert any(e["event_type"] == "workflow_started" for e in events)
        prog = client.get(f"/api/v1/workflows/{wf_1}/progress").json()
        assert prog["queued_jobs"] == 1

        # 7. Cancel queued job succeeds and increments fencing_token; cancelling running job
        #    keeps status='running' and reports termination_confirmed=False!
        cancel_q = client.post(
            f"/api/v1/jobs/{g1_job_id}/cancel",
            headers={**_ORIGIN, "Idempotency-Key": "job-cancel-q-001"},
            json={"expected_row_version": 1},
        )
        assert cancel_q.status_code == 200
        assert cancel_q.json()["status"] == "cancelled"
        assert cancel_q.json()["termination_confirmed"] is True
        assert cancel_q.json()["fencing_token"] == 2

        # Seed a running job and cancel workflow -> MUST stay honestly in `cancelling`!
        run_job_id = str(uuid4())
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                session.add(
                    JobModel(
                        id=run_job_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        created_by_user_id=_USER_1,
                        job_type="execute_analytical_plan",
                        status="running",
                        fencing_token=1,
                        attempt_count=1,
                        max_attempts=1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        cancel_wf = client.post(
            f"/api/v1/workflows/{wf_1}/cancel",
            headers={**_ORIGIN, "Idempotency-Key": "wf-cancel-run-01"},
            json={"expected_row_version": 3},
        )
        assert cancel_wf.status_code == 200
        assert cancel_wf.json()["status"] == "cancelling"
        assert cancel_wf.json()["running_jobs_remaining"] == 1

        # Controlled project deletion is blocked (`workflow_steps` included).
        del_resp = client.delete(
            f"/api/v1/projects/{proj_1}?expected_row_version=1", headers=_ORIGIN
        )
        assert del_resp.status_code == 409
        assert "workflow_steps" in del_resp.json()["detail"]

        # Confirm sqlite-vec was NEVER imported during full orchestration!
        assert "sqlite_vec" not in sys.modules


@pytest.mark.integration
@pytest.mark.regression
def test_g2_explicit_exec_invalidation_retry_cap_and_budget_pause(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "p53_guards")
    db_url = settings.get_database_url()
    proj_1, _proj_2, wf_1, _wf_2, policy_id = _seed_env(db_url)
    app = create_app(settings)
    now = datetime.now(UTC)
    g2_req_id, g2_dec_id = str(uuid4()), str(uuid4())
    g2_hash = "b" * 64

    with TestClient(app) as client:
        # Setup G2 approved request -> resume MUST NOT create any transformation job!
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.status = "awaiting_approval"
                session.add(
                    ApprovalRequestModel(
                        id=g2_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        gate="G2",
                        target_type="transformation_proposal",
                        target_id=str(uuid4()),
                        proposal_version=1,
                        canonical_hash=g2_hash,
                        dependency_refs_json="{}",
                        policy_version_id=policy_id,
                        status="approved",
                        requested_by_user_id=_USER_1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
                session.add(
                    ApprovalDecisionModel(
                        id=g2_dec_id,
                        approval_request_id=g2_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        actor_user_id=_USER_1,
                        decision="approve",
                        canonical_hash=g2_hash,
                        policy_version_id=policy_id,
                        created_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        g2_res = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-g2-resume-001"},
            json={"expected_row_version": 1, "approval_decision_id": g2_dec_id},
        )
        assert g2_res.status_code == 200
        assert "explicit POST /transformations" in g2_res.json()["note"]
        assert client.get(f"/api/v1/workflows/{wf_1}/jobs").json()["items"] == []

        # Invalidate approval during suspension -> resume fails closed with STALE_APPROVAL!
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.status = "awaiting_approval"
                session.add(
                    ApprovalInvalidationModel(
                        id=str(uuid4()),
                        approval_request_id=g2_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        reason_code="dataset_restored",
                        reason_detail="Source dataset restored during suspension.",
                        triggered_by_user_id=_USER_1,
                        created_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        inv_res = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-g2-inv-000001"},
            json={"expected_row_version": 2, "approval_decision_id": g2_dec_id},
        )
        assert inv_res.status_code == 409
        assert inv_res.json()["code"] == "STALE_APPROVAL"

        # Bounded retry enforcement (max_retries=2) + non-retryable error code rejection.
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.status = "failed"
                wf.retry_count = 2
                wf.max_retries = 2
                wf.last_error_code = "TRANSIENT_FAILURE"
                session.commit()
        finally:
            engine.dispose()

        retry_cap = client.post(
            f"/api/v1/workflows/{wf_1}/retry",
            headers={**_ORIGIN, "Idempotency-Key": "wf-retry-cap-001"},
            json={"expected_row_version": 2},
        )
        assert retry_cap.status_code == 409
        assert "Retry limit reached" in retry_cap.json()["detail"]

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.retry_count = 0
                wf.last_error_code = "POLICY_VIOLATION"
                session.commit()
        finally:
            engine.dispose()

        retry_pol = client.post(
            f"/api/v1/workflows/{wf_1}/retry",
            headers={**_ORIGIN, "Idempotency-Key": "wf-retry-pol-001"},
            json={"expected_row_version": 2},
        )
        assert retry_pol.status_code == 409
        assert "non-retryable" in retry_pol.json()["detail"]

        # Suspended budget forces pause on resume (`429 AI_BUDGET_EXCEEDED`).
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.status = "paused"
                session.add(
                    BudgetModel(
                        id=str(uuid4()),
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        scope_type="project",
                        period_key="lifetime",
                        limit_usd_micro=250_000,
                        spent_usd_micro=300_000,
                        reserved_usd_micro=0,
                        max_calls_per_workflow=30,
                        max_input_tokens_per_workflow=150000,
                        max_output_tokens_per_workflow=30000,
                        max_concurrent_calls=1,
                        status="suspended",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        bud_res = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-bud-pause-001"},
            json={"expected_row_version": 2},
        )
        assert bud_res.status_code == 429
        assert bud_res.json()["code"] == "AI_BUDGET_EXCEEDED"
        assert Decimal("0.25") > Decimal("0")  # sanity


@pytest.mark.integration
@pytest.mark.regression
def test_concurrent_start_crash_windows_fencing_and_completed_cancel_guard(tmp_path: Path) -> None:
    """Cover concurrent start contention, both two-DB crash windows, and stale worker fencing."""
    from concurrent.futures import ThreadPoolExecutor

    from analystflow.repositories.profiling_repository import ProfilingRepository

    settings = _make_settings(tmp_path, "p53_windows")
    db_url = settings.get_database_url()
    proj_1, _proj_2, wf_1, _wf_2, policy_id = _seed_env(db_url)
    app = create_app(settings)
    now = datetime.now(UTC)
    cp_path = tmp_path / "p53_windows" / "checkpoints" / "langgraph.db"

    with TestClient(app) as client:
        # 1. Competing two-thread `start_workflow` calls with distinct Idempotency-Keys:
        #    exactly one succeeds (202) and one fails with CAS 409.
        def _start(key: str) -> tuple[int, dict[str, Any]]:
            r = client.post(
                f"/api/v1/workflows/{wf_1}/start",
                headers={**_ORIGIN, "Idempotency-Key": key},
                json={"expected_row_version": 1},
            )
            return r.status_code, r.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_start, "wf-race-key-0001")
            f2 = pool.submit(_start, "wf-race-key-0002")
            results = [f1.result(), f2.result()]
        statuses = sorted(code for code, _ in results)
        assert statuses == [202, 409]
        winner_body = next(body for code, body in results if code == 202)
        loser_body = next(body for code, body in results if code == 409)
        assert loser_body["code"] == "STALE_VERSION_CONFLICT"
        assert winner_body["thread_id"] is not None

        # 2. Seed G1 pending -> approved + single enqueued job; simulate Crash Window A
        #    (app DB committed while isolated SQLite checkpoint is stale/missing).
        g1_req_id = str(uuid4())
        g1_dec_id = str(uuid4())
        g1_job_id = str(uuid4())
        g1_hash = "c" * 64
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.status = "awaiting_approval"
                wf.row_version = 3
                session.add(
                    ApprovalRequestModel(
                        id=g1_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        gate="G1",
                        target_type="plan_version",
                        target_id=str(uuid4()),
                        proposal_version=1,
                        canonical_hash=g1_hash,
                        dependency_refs_json="{}",
                        policy_version_id=policy_id,
                        status="approved",
                        requested_by_user_id=_USER_1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
                session.add(
                    ApprovalDecisionModel(
                        id=g1_dec_id,
                        approval_request_id=g1_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        actor_user_id=_USER_1,
                        decision="approve",
                        canonical_hash=g1_hash,
                        policy_version_id=policy_id,
                        created_at=now,
                    )
                )
                session.add(
                    JobModel(
                        id=g1_job_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        created_by_user_id=_USER_1,
                        job_type="execute_analytical_plan",
                        status="running",
                        fencing_token=1,
                        attempt_count=1,
                        max_attempts=1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        # Close and remove checkpoint DB file to simulate lost/stale checkpoint after DB commit.
        app.state.workflow_orchestration_service.close()
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{cp_path}{suffix}")
            if p.exists():
                p.unlink()

        res_a = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-crash-win-a01"},
            json={
                "expected_row_version": 3,
                "approval_decision_id": g1_dec_id,
                "expected_canonical_hash": g1_hash,
            },
        )
        assert res_a.status_code == 200
        assert res_a.json()["active_job_id"] == g1_job_id
        assert len(client.get(f"/api/v1/workflows/{wf_1}/jobs").json()["items"]) == 1

        # 3. Direct `cancel_job` on a running job leaves status='running', reports
        #    termination_confirmed=False, increments fencing_token, and blocks stale workers.
        cancel_run = client.post(
            f"/api/v1/jobs/{g1_job_id}/cancel",
            headers={**_ORIGIN, "Idempotency-Key": "job-cancel-run01"},
            json={"expected_row_version": 1},
        )
        assert cancel_run.status_code == 200
        assert cancel_run.json()["status"] == "running"
        assert cancel_run.json()["termination_confirmed"] is False
        assert cancel_run.json()["fencing_token"] == 2

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                repo = ProfilingRepository(session)
                assert (
                    repo.mark_job_succeeded(
                        job_id=g1_job_id,
                        workspace_id=_WS_1,
                        expected_fencing_token=1,
                        now=now,
                    )
                    is False
                )
                assert (
                    repo.mark_job_failed(
                        job_id=g1_job_id,
                        workspace_id=_WS_1,
                        expected_fencing_token=1,
                        error_code="STALE_ERR",
                        error_detail="should be fenced",
                        now=now,
                    )
                    is False
                )
                # Confirm job remained running with fencing_token=2.
                job_row = session.scalar(select(JobModel).where(JobModel.id == g1_job_id))
                assert job_row is not None
                assert job_row.status == "running"
                assert job_row.fencing_token == 2
        finally:
            engine.dispose()

        # 4. Crash Window B: checkpoint still active while authoritative app DB is `cancelled`;
        #    `resume` MUST fail closed with 409 WORKFLOW_STATE_CONFLICT.
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.status = "cancelled"
                wf.row_version = 5
                session.commit()
        finally:
            engine.dispose()

        res_b = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-crash-win-b01"},
            json={"expected_row_version": 5},
        )
        assert res_b.status_code == 409
        assert res_b.json()["code"] == "WORKFLOW_STATE_CONFLICT"

        # 5. Rejected decision cannot resume `awaiting_approval` and `completed` cannot cancel.
        rej_req_id, rej_dec_id = str(uuid4()), str(uuid4())
        rej_hash = "d" * 64
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.status = "awaiting_approval"
                wf.row_version = 6
                session.add(
                    ApprovalRequestModel(
                        id=rej_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        gate="G1",
                        target_type="plan_version",
                        target_id=str(uuid4()),
                        proposal_version=1,
                        canonical_hash=rej_hash,
                        dependency_refs_json="{}",
                        policy_version_id=policy_id,
                        status="rejected",
                        requested_by_user_id=_USER_1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
                session.add(
                    ApprovalDecisionModel(
                        id=rej_dec_id,
                        approval_request_id=rej_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        actor_user_id=_USER_1,
                        decision="reject",
                        canonical_hash=rej_hash,
                        policy_version_id=policy_id,
                        created_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        rej_res = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-rej-resume-01"},
            json={"expected_row_version": 6, "approval_decision_id": rej_dec_id},
        )
        assert rej_res.status_code == 409
        assert rej_res.json()["code"] == "WORKFLOW_STATE_CONFLICT"

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                wf = session.get(WorkflowModel, wf_1)
                assert wf is not None
                wf.status = "completed"
                wf.row_version = 7
                session.commit()
        finally:
            engine.dispose()

        comp_cancel = client.post(
            f"/api/v1/workflows/{wf_1}/cancel",
            headers={**_ORIGIN, "Idempotency-Key": "wf-comp-cancel-1"},
            json={"expected_row_version": 7},
        )
        assert comp_cancel.status_code == 409
        assert comp_cancel.json()["code"] == "WORKFLOW_STATE_CONFLICT"

        # 6. `start_workflow` pauses safely when project AI budget is suspended.
        wf_bud = str(uuid4())
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                session.add(
                    WorkflowModel(
                        id=wf_bud,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        created_by_user_id=_USER_1,
                        status="draft",
                        stage="planning_g1",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.add(
                    BudgetModel(
                        id=str(uuid4()),
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        scope_type="project",
                        period_key="lifetime",
                        limit_usd_micro=250_000,
                        spent_usd_micro=260_000,
                        reserved_usd_micro=0,
                        max_calls_per_workflow=30,
                        max_input_tokens_per_workflow=150000,
                        max_output_tokens_per_workflow=30000,
                        max_concurrent_calls=1,
                        status="suspended",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        bud_start = client.post(
            f"/api/v1/workflows/{wf_bud}/start",
            headers={**_ORIGIN, "Idempotency-Key": "wf-bud-start-001"},
            json={"expected_row_version": 1},
        )
        assert bud_start.status_code == 202
        assert bud_start.json()["status"] == "paused"
        assert bud_start.json()["pause_reason"] == "AI_BUDGET_EXCEEDED"
        assert "sqlite_vec" not in sys.modules


@pytest.mark.integration
@pytest.mark.migration
@pytest.mark.regression
def test_concurrent_resume_rollback_safety_serde_rejection_and_step_downgrade(
    tmp_path: Path,
) -> None:
    """Verify concurrent resumes, rollback checkpoint safety, pickle reject, and 0010 guard."""
    import pickle
    from concurrent.futures import ThreadPoolExecutor

    # 1. Hardened serde explicitly rejects pickle payloads and disallows custom module imports.
    serde = build_hardened_serde()
    assert serde.pickle_fallback is False
    assert getattr(serde, "_allowed_json_modules", "sentinel") is None
    assert getattr(serde, "_allowed_msgpack_modules", "sentinel") is None
    with pytest.raises(NotImplementedError, match="Unknown serialization type: pickle"):
        serde.loads_typed(("pickle", pickle.dumps({"unsafe": True})))

    # 2. Seed G1 pending request -> start (hits interrupt) -> rollback resume must NOT advance
    #    checkpoint -> concurrent resume race produces exactly one 200 and one 409.
    settings = _make_settings(tmp_path, "p53_final_rev")
    db_url = settings.get_database_url()
    proj_1, _proj_2, wf_1, _wf_2, policy_id = _seed_env(db_url)
    app = create_app(settings)
    now = datetime.now(UTC)
    g1_req_id, g1_dec_id, g1_job_id = str(uuid4()), str(uuid4()), str(uuid4())
    g1_hash = "e" * 64

    with TestClient(app) as client:
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                session.add(
                    ApprovalRequestModel(
                        id=g1_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        gate="G1",
                        target_type="plan_version",
                        target_id=str(uuid4()),
                        proposal_version=1,
                        canonical_hash=g1_hash,
                        dependency_refs_json="{}",
                        policy_version_id=policy_id,
                        status="pending",
                        requested_by_user_id=_USER_1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        start_r = client.post(
            f"/api/v1/workflows/{wf_1}/start",
            headers={**_ORIGIN, "Idempotency-Key": "wf-fin-start-001"},
            json={"expected_row_version": 1},
        )
        assert start_r.status_code == 202
        assert start_r.json()["status"] == "awaiting_approval"
        thread_id = start_r.json()["thread_id"]
        assert thread_id is not None

        # Spy on `_run_graph_checkpoint` to verify app DB rollback NEVER advances checkpoint!
        svc = app.state.workflow_orchestration_service
        orig_run = svc._run_graph_checkpoint
        checkpoint_calls: list[str] = []

        def _spy_run(*args: Any, **kwargs: Any) -> dict[str, Any]:
            checkpoint_calls.append(str(kwargs.get("thread_id", "")))
            return orig_run(*args, **kwargs)

        svc._run_graph_checkpoint = _spy_run  # type: ignore[method-assign]

        bad_resume = client.post(
            f"/api/v1/workflows/{wf_1}/resume",
            headers={**_ORIGIN, "Idempotency-Key": "wf-fin-badres-01"},
            json={"expected_row_version": 2},
        )
        assert bad_resume.status_code == 409
        assert bad_resume.json()["code"] == "STALE_APPROVAL"
        assert checkpoint_calls == []

        # Verify LangGraph checkpoint remains suspended at `await_gate_interrupt`.
        saver = svc.checkpointer.ensure_initialized()
        graph = build_workflow_graph(
            checkpointer=saver,
            callbacks=svc._build_noop_callbacks(next_action="finalize", status="queued"),
        )
        snap = graph.get_state({"configurable": {"thread_id": thread_id}})
        assert snap.next == ("await_gate_interrupt",)

        # Approve G1 + single atomically enqueued job, then fire 2 concurrent resumes with
        # distinct Idempotency-Keys -> exactly one 200 and one 409 STALE_VERSION_CONFLICT.
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                req_row = session.get(ApprovalRequestModel, g1_req_id)
                assert req_row is not None
                req_row.status = "approved"
                session.add(
                    ApprovalDecisionModel(
                        id=g1_dec_id,
                        approval_request_id=g1_req_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        actor_user_id=_USER_1,
                        decision="approve",
                        canonical_hash=g1_hash,
                        policy_version_id=policy_id,
                        created_at=now,
                    )
                )
                session.add(
                    JobModel(
                        id=g1_job_id,
                        workspace_id=_WS_1,
                        project_id=proj_1,
                        workflow_id=wf_1,
                        created_by_user_id=_USER_1,
                        job_type="execute_analytical_plan",
                        status="queued",
                        fencing_token=1,
                        attempt_count=0,
                        max_attempts=1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        def _resume(key: str) -> tuple[int, dict[str, Any]]:
            r = client.post(
                f"/api/v1/workflows/{wf_1}/resume",
                headers={**_ORIGIN, "Idempotency-Key": key},
                json={
                    "expected_row_version": 2,
                    "approval_decision_id": g1_dec_id,
                    "expected_canonical_hash": g1_hash,
                },
            )
            return r.status_code, r.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_resume, "wf-res-race-0001")
            f2 = pool.submit(_resume, "wf-res-race-0002")
            res_results = [f1.result(), f2.result()]
        assert sorted(code for code, _ in res_results) == [200, 409]
        winner = next(body for code, body in res_results if code == 200)
        loser = next(body for code, body in res_results if code == 409)
        assert winner["active_job_id"] == g1_job_id
        assert loser["code"] == "STALE_VERSION_CONFLICT"
        assert len(checkpoint_calls) == 1
        assert len(client.get(f"/api/v1/workflows/{wf_1}/jobs").json()["items"]) == 1

    # 3. Migration 0010 downgrade MUST refuse when `workflow_steps` contains a row,
    #    even if all orchestration columns on `workflows` are NULL.
    mig_file = tmp_path / "mig0010_steps.db"
    mig_url = f"sqlite:///{mig_file.as_posix()}"
    _p1, _p2, mwf_1, _mwf_2, _pol = _seed_env(mig_url)
    engine = create_database_engine(mig_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO workflow_steps (id, workspace_id, project_id, workflow_id, "
                    "step_key, node_name, sequence_number, status, attempt_count, "
                    "idempotency_key, created_at, updated_at) "
                    "VALUES (:id, :ws, :p, :wf, 'init', 'initialize_workflow', 1, "
                    "'succeeded', 1, 'k-001', :t, :t)"
                ),
                {
                    "id": str(uuid4()),
                    "ws": _WS_1,
                    "p": _p1,
                    "wf": mwf_1,
                    "t": now.isoformat(),
                },
            )
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="workflow_steps contains 1 historical row"):
        downgrade_database(
            mig_url, "0009_ai_usage_budget_conversation_foundation", allow_test_db_path=True
        )
