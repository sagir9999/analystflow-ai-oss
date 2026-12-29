"""Phase 5.2 deterministic tests for durable AI budgets, usage, conversations, and APIs.

Covers:
- Migration `0008 -> 0009 -> 0008 -> 0009` on populated disposable SQLite DBs + downgrade refusal.
- Multi-process SQLite `BEGIN IMMEDIATE` reservation contention (zero overspend).
- Truthful overrun accounting (never truncating actuals; flips status to `suspended`).
- Unreleased concurrency slot tracking across ALL outcomes (lease expiry != worker stopped).
- Confirmed-dead instance recovery and idempotent late callbacks.
- Nullable `workflow_id` workflow-level limit enforcement.
- Required `Idempotency-Key`, changed-payload `409`, exact replay without duplicate provider calls.
- Non-locking 3-phase lifecycle; reply-persistence failure preserves committed usage accounting.
- CAS conflicts (`409`), cross-tenant isolation (`404`), privacy & audit separation.
- Read-only `GET`s create zero DB rows; Phase 4.15 `DELETE /projects/{id}` blocks all 4 tables.
"""

from __future__ import annotations

import json
import multiprocessing
import threading
import time
from datetime import UTC, datetime, timedelta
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

from analystflow.ai.budgets import micro_to_usd_str, usd_to_micro_ceil
from analystflow.ai.durable_budgets import DatabaseBackedAIBudgetLedger, current_period_key
from analystflow.ai.providers.base import DeterministicMockAIProvider
from analystflow.ai.schemas.contracts import (
    AIBudgetLimits,
    AIModelConfig,
    DataClassification,
    TokenUsage,
)
from analystflow.core.config import Settings
from analystflow.core.errors import (
    AIBudgetExceededError,
    IdempotencyConflictError,
    WorkflowStateConflictError,
)
from analystflow.domain.ai_persistence import ConversationCreateRequest, MessageCreateRequest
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
from analystflow.repositories.ai_models import AIUsageRecordModel, BudgetModel, MessageModel
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.preprocessing_models import AuditEventModel, WorkflowModel
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.ai_conversation_service import AIConversationService
from analystflow.services.identity_provider import DEV_LOOPBACK_ISSUER

_USER_1 = "00000000-0000-0000-0000-000000000001"
_WS_1 = "00000000-0000-0000-0000-000000000001"
_USER_2 = "00000000-0000-0000-0000-000000000002"
_WS_2 = "00000000-0000-0000-0000-000000000002"
_TEST_ORIGIN = "http://127.0.0.1:3000"


def _make_settings(tmp_path: Path, db_name: str = "phase52.db") -> Settings:
    runtime_root = tmp_path / "runtime"
    db_file = runtime_root / "database" / db_name
    return Settings(
        app_env="test",
        local_runtime_root=str(runtime_root),
        database_url=SecretStr(f"sqlite:///{db_file.as_posix()}"),
        ai_provider="mock",
    )


def _seed_two_tenants(db_url: str) -> tuple[str, str, str, str]:
    upgrade_database(db_url, allow_test_db_path=True)
    engine = create_database_engine(db_url)
    sf = create_session_factory(engine)
    now = datetime.now(UTC)
    proj_1 = str(uuid4())
    proj_2 = str(uuid4())
    wf_1 = str(uuid4())
    wf_2 = str(uuid4())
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
                        name="Project One",
                        description="Synthetic test project 1",
                        business_objective="Analyze synthetic Q4 sales.",
                        domain="sales",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ProjectModel(
                        id=proj_2,
                        workspace_id=_WS_2,
                        name="Project Two",
                        description="Synthetic test project 2",
                        business_objective="Analyze synthetic finance metrics.",
                        domain="finance",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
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
    return proj_1, proj_2, wf_1, wf_2


def _auth_user(user_id: str = _USER_1, ws_id: str = _WS_1) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=user_id,
        issuer="local-dev",
        subject=user_id,
        display_name="Owner",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=ws_id,
    )


def _mp_reserve_worker(
    db_url: str,
    project_id: str,
    idx: int,
    barrier: Any,
    result_queue: Any,
) -> None:
    """Separate OS process attempting an atomic budget reservation under contention."""
    engine = create_database_engine(db_url)
    sf = create_session_factory(engine)
    ledger = DatabaseBackedAIBudgetLedger(
        session_factory=sf,
        limits=AIBudgetLimits(
            monthly_budget_usd=Decimal("10.00"),
            per_project_budget_usd=Decimal("0.25"),
            max_concurrent_calls=1,
        ),
        instance_id=f"proc-{idx}",
    )
    try:
        barrier.wait(timeout=10.0)
        res = ledger.reserve(
            workspace_id=_WS_1,
            project_id=project_id,
            workflow_id=None,
            actor_user_id=_USER_1,
            request_id=f"mp-req-{idx}-{uuid4().hex}",
            idempotency_key=f"mp-idem-{idx}-{uuid4().hex}",
            purpose="objective_interpretation",
            prompt_version="v1",
            policy_version="privacy-gateway-v1",
            provider="mock",
            model="mock-deterministic-v1",
            classification=DataClassification.INTERNAL,
            request_bytes=120,
            estimated_input_tokens=100,
            max_output_tokens=100,
            input_cost_per_1k_tokens_usd=Decimal("1.00"),
            output_cost_per_1k_tokens_usd=Decimal("1.00"),
            timeout_seconds=15.0,
        )
        result_queue.put(("acquired", res.reservation_id))
    except AIBudgetExceededError:
        result_queue.put(("rejected", None))
    except Exception as exc:  # pragma: no cover - surfaced in assertion
        result_queue.put(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.migration
@pytest.mark.regression
def test_migration_0009_populated_upgrade_downgrade_and_safety_refusal(tmp_path: Path) -> None:
    db_file = tmp_path / "mig0009.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    # Seed data at revision 0008.
    upgrade_database(db_url, "0008_project_deletion_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    now_iso = datetime.now(UTC).isoformat()
    pid = str(uuid4())
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, display_name, status, row_version, "
                    "created_at, updated_at) "
                    "VALUES (:u, 'Seed User', 'active', 1, :t, :t)"
                ),
                {"u": _USER_1, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO workspaces (id, owner_user_id, name, status, row_version, "
                    "created_at, updated_at) "
                    "VALUES (:w, :u, 'Seed WS', 'active', 1, :t, :t)"
                ),
                {"w": _WS_1, "u": _USER_1, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO projects (id, workspace_id, name, description, "
                    "business_objective, domain, status, row_version, created_at, updated_at) "
                    "VALUES (:p, :w, 'Seed Proj', 'Desc', 'Objective', 'sales', 'active', "
                    "1, :t, :t)"
                ),
                {"p": pid, "w": _WS_1, "t": now_iso},
            )
    finally:
        engine.dispose()

    # 0008 -> 0009 upgrade and ORM parity.
    upgrade_database(
        db_url, "0009_ai_usage_budget_conversation_foundation", allow_test_db_path=True
    )
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0009_ai_usage_budget_conversation_foundation"
        with engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert {"budgets", "ai_usage_records", "conversations", "messages"}.issubset(tables)
            # Explicitly excluded tables must NOT exist at revision 0009.
            assert "workflow_steps" not in tables
            assert "objective_versions" not in tables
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
                            (
                                obj_type == "table"
                                and name in {"workflow_steps", "objective_versions"}
                            )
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
            assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1

        # Partial unique index prevents duplicate NULL-project_id monthly budgets on SQLite.
        period = current_period_key()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO budgets (id, workspace_id, project_id, scope_type, period_key, "
                    "limit_usd_micro, spent_usd_micro, reserved_usd_micro, max_calls_per_workflow, "
                    "max_input_tokens_per_workflow, max_output_tokens_per_workflow, "
                    "max_concurrent_calls, status, row_version, created_at, updated_at) "
                    "VALUES (:id, :w, NULL, 'workspace_monthly', :per, 10000000, 0, 0, 30, "
                    "150000, 30000, 1, 'active', 1, :t, :t)"
                ),
                {"id": str(uuid4()), "w": _WS_1, "per": period, "t": now_iso},
            )
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO budgets (id, workspace_id, project_id, scope_type, period_key, "
                    "limit_usd_micro, spent_usd_micro, reserved_usd_micro, max_calls_per_workflow, "
                    "max_input_tokens_per_workflow, max_output_tokens_per_workflow, "
                    "max_concurrent_calls, status, row_version, created_at, updated_at) "
                    "VALUES (:id, :w, NULL, 'workspace_monthly', :per, 10000000, 0, 0, 30, "
                    "150000, 30000, 1, 'active', 1, :t, :t)"
                ),
                {"id": str(uuid4()), "w": _WS_1, "per": period, "t": now_iso},
            )
    finally:
        engine.dispose()

    # Downgrade MUST refuse when Phase 5.2 rows exist.
    with pytest.raises(RuntimeError, match="Refusing downgrade from 0009"):
        downgrade_database(db_url, "0008_project_deletion_foundation", allow_test_db_path=True)

    # Clear the single seeded budget row and verify clean 0009 -> 0008 -> 0009 round-trip.
    engine = create_database_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM budgets"))
    finally:
        engine.dispose()

    downgrade_database(db_url, "0008_project_deletion_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0008_project_deletion_foundation"
        with engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "budgets" not in tables
            assert conn.execute(text("PRAGMA foreign_key_check")).fetchall() == []
    finally:
        engine.dispose()

    upgrade_database(
        db_url, "0009_ai_usage_budget_conversation_foundation", allow_test_db_path=True
    )
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0009_ai_usage_budget_conversation_foundation"
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_multiprocess_budget_reservation_contention_single_winner(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mp_budget.db")
    db_url = settings.get_database_url()
    proj_1, _proj_2, _wf_1, _wf_2 = _seed_two_tenants(db_url)

    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(3)
    queue: Any = ctx.Queue()
    procs = [
        ctx.Process(target=_mp_reserve_worker, args=(db_url, proj_1, i, barrier, queue))
        for i in range(3)
    ]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(timeout=20.0)
        assert proc.exitcode == 0

    outcomes = [queue.get(timeout=5.0) for _ in range(3)]
    statuses = sorted(item[0] for item in outcomes)
    assert statuses == ["acquired", "rejected", "rejected"]

    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with sf() as session:
            rows = list(session.scalars(select(AIUsageRecordModel)).all())
            assert len(rows) == 1
            assert rows[0].slot_released is False
            assert rows[0].outcome == "reserved"
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_truthful_overrun_accounting_never_truncates_and_suspends_budget(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "overrun.db")
    db_url = settings.get_database_url()
    proj_1, _proj_2, wf_1, _wf_2 = _seed_two_tenants(db_url)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        ledger = DatabaseBackedAIBudgetLedger(
            session_factory=sf,
            limits=AIBudgetLimits(
                monthly_budget_usd=Decimal("10.00"),
                per_project_budget_usd=Decimal("0.25"),
                max_concurrent_calls=2,
            ),
            instance_id="inst-overrun",
        )
        res = ledger.reserve(
            workspace_id=_WS_1,
            project_id=proj_1,
            workflow_id=wf_1,
            actor_user_id=_USER_1,
            request_id="req-overrun-1",
            idempotency_key="idem-overrun-1",
            purpose="objective_interpretation",
            prompt_version="v1",
            policy_version="privacy-gateway-v1",
            provider="mock",
            model="mock-deterministic-v1",
            classification=DataClassification.INTERNAL,
            request_bytes=120,
            estimated_input_tokens=100,
            max_output_tokens=100,
            input_cost_per_1k_tokens_usd=Decimal("0.50"),
            output_cost_per_1k_tokens_usd=Decimal("0.50"),
            timeout_seconds=15.0,
        )
        # Actual cost ($0.40) exceeds BOTH reserved ($0.10) AND project cap ($0.25)!
        reconciled = ledger.reconcile(
            res,
            outcome="succeeded",
            actual_usage=TokenUsage(
                input_tokens=500,
                output_tokens=300,
                estimated_cost_usd=Decimal("0.40"),
                usage_estimated=False,
            ),
            duration_ms=42.0,
            release_concurrency_slot=True,
        )
        assert reconciled.actual_cost_usd_micro == usd_to_micro_ceil(Decimal("0.40"))
        assert reconciled.overrun_usd_micro == usd_to_micro_ceil(Decimal("0.30"))
        assert reconciled.project_budget_status == "suspended"

        # Verify truthful persistence and overrun audit event.
        with sf() as session:
            rec = session.get(AIUsageRecordModel, res.reservation_id)
            assert rec is not None
            assert rec.actual_input_tokens == 500
            assert rec.actual_output_tokens == 300
            assert micro_to_usd_str(rec.actual_cost_usd_micro or 0) == "0.400000"
            assert micro_to_usd_str(rec.overrun_usd_micro) == "0.300000"

            proj_b = session.scalar(select(BudgetModel).where(BudgetModel.project_id == proj_1))
            assert proj_b is not None
            assert proj_b.status == "suspended"
            assert micro_to_usd_str(proj_b.spent_usd_micro) == "0.400000"
            assert proj_b.reserved_usd_micro == 0

            overrun_audits = list(
                session.scalars(
                    select(AuditEventModel).where(
                        AuditEventModel.event_type == "ai_budget_overrun_recorded"
                    )
                ).all()
            )
            assert len(overrun_audits) == 1

        # Further reservations MUST be blocked while suspended.
        with pytest.raises(AIBudgetExceededError, match="suspended"):
            ledger.reserve(
                workspace_id=_WS_1,
                project_id=proj_1,
                workflow_id=wf_1,
                actor_user_id=_USER_1,
                request_id="req-overrun-2",
                idempotency_key="idem-overrun-2",
                purpose="objective_interpretation",
                prompt_version="v1",
                policy_version="privacy-gateway-v1",
                provider="mock",
                model="mock-deterministic-v1",
                classification=DataClassification.INTERNAL,
                request_bytes=120,
                estimated_input_tokens=1,
                max_output_tokens=1,
                input_cost_per_1k_tokens_usd=Decimal("0"),
                output_cost_per_1k_tokens_usd=Decimal("0"),
                timeout_seconds=15.0,
            )
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_stale_lease_keeps_slot_locked_until_confirmed_dead_and_late_callback_safe(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path, "stale.db")
    db_url = settings.get_database_url()
    proj_1, _proj_2, _wf_1, _wf_2 = _seed_two_tenants(db_url)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        ledger = DatabaseBackedAIBudgetLedger(
            session_factory=sf,
            limits=AIBudgetLimits(
                monthly_budget_usd=Decimal("10.00"),
                per_project_budget_usd=Decimal("0.25"),
                max_concurrent_calls=1,
            ),
            instance_id="dead-proc-99",
            lease_grace_seconds=5,
        )
        t0 = datetime.now(UTC) - timedelta(minutes=10)
        res = ledger.reserve(
            workspace_id=_WS_1,
            project_id=proj_1,
            workflow_id=None,
            actor_user_id=_USER_1,
            request_id="req-stale-1",
            idempotency_key="idem-stale-1",
            purpose="objective_interpretation",
            prompt_version="v1",
            policy_version="privacy-gateway-v1",
            provider="mock",
            model="mock-deterministic-v1",
            classification=DataClassification.INTERNAL,
            request_bytes=120,
            estimated_input_tokens=50,
            max_output_tokens=50,
            input_cost_per_1k_tokens_usd=Decimal("0.50"),
            output_cost_per_1k_tokens_usd=Decimal("0.50"),
            timeout_seconds=5.0,
        )
        # Force lease expiration in DB to simulate elapsed lease with uncertain worker liveness.
        with sf() as session:
            row = session.get(AIUsageRecordModel, res.reservation_id)
            assert row is not None
            row.lease_expires_at = t0
            session.commit()

        # Reconcile WITHOUT confirming process death -> money charged, SLOT STILL LOCKED!
        summary_uncertain = ledger.reconcile_stale_reservations(
            workspace_id=_WS_1,
            now_utc=datetime.now(UTC),
            confirmed_dead_instance_ids=frozenset(),
        )
        assert summary_uncertain.reconciled_count == 1
        assert summary_uncertain.slots_kept_locked_count == 1
        assert summary_uncertain.slots_released_count == 0

        # New call MUST be blocked because `slot_released == False` even though outcome is terminal!
        with pytest.raises(AIBudgetExceededError, match="slot is still held"):
            ledger.reserve(
                workspace_id=_WS_1,
                project_id=proj_1,
                workflow_id=None,
                actor_user_id=_USER_1,
                request_id="req-stale-2",
                idempotency_key="idem-stale-2",
                purpose="objective_interpretation",
                prompt_version="v1",
                policy_version="privacy-gateway-v1",
                provider="mock",
                model="mock-deterministic-v1",
                classification=DataClassification.INTERNAL,
                request_bytes=120,
                estimated_input_tokens=10,
                max_output_tokens=10,
                input_cost_per_1k_tokens_usd=Decimal("0"),
                output_cost_per_1k_tokens_usd=Decimal("0"),
                timeout_seconds=5.0,
            )

        # Trusted recovery confirming owning instance is dead releases the terminal row's slot.
        summary_dead = ledger.reconcile_stale_reservations(
            workspace_id=_WS_1,
            now_utc=datetime.now(UTC),
            confirmed_dead_instance_ids=frozenset({"dead-proc-99"}),
        )
        assert summary_dead.reconciled_count == 0
        assert summary_dead.slots_released_count == 1

        # Late callback must be idempotent and MUST NOT alter stale_reconciled_unknown accounting.
        ledger.release_slot(res.reservation_id)
        with sf() as session:
            rec = session.get(AIUsageRecordModel, res.reservation_id)
            assert rec is not None
            assert rec.outcome == "stale_reconciled_unknown"
            assert rec.usage_estimated is True
            assert rec.slot_released is True
            assert rec.actual_cost_usd_micro == res.reserved_cost_usd_micro
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_nullable_workflow_id_enforces_workflow_call_limit(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "null_wf.db")
    db_url = settings.get_database_url()
    proj_1, _proj_2, _wf_1, _wf_2 = _seed_two_tenants(db_url)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        ledger = DatabaseBackedAIBudgetLedger(
            session_factory=sf,
            limits=AIBudgetLimits(max_calls_per_workflow=1, max_concurrent_calls=2),
        )
        res = ledger.reserve(
            workspace_id=_WS_1,
            project_id=proj_1,
            workflow_id=None,
            actor_user_id=_USER_1,
            request_id="req-nwf-1",
            idempotency_key="idem-nwf-1",
            purpose="objective_interpretation",
            prompt_version="v1",
            policy_version="privacy-gateway-v1",
            provider="mock",
            model="mock-deterministic-v1",
            classification=DataClassification.INTERNAL,
            request_bytes=100,
            estimated_input_tokens=10,
            max_output_tokens=10,
            input_cost_per_1k_tokens_usd=Decimal("0"),
            output_cost_per_1k_tokens_usd=Decimal("0"),
            timeout_seconds=10.0,
        )
        ledger.reconcile(
            res,
            outcome="succeeded",
            actual_usage=TokenUsage(
                input_tokens=10,
                output_tokens=10,
                estimated_cost_usd=Decimal("0"),
                usage_estimated=False,
            ),
            release_concurrency_slot=True,
        )
        with pytest.raises(AIBudgetExceededError, match="call limit"):
            ledger.reserve(
                workspace_id=_WS_1,
                project_id=proj_1,
                workflow_id=None,
                actor_user_id=_USER_1,
                request_id="req-nwf-2",
                idempotency_key="idem-nwf-2",
                purpose="objective_interpretation",
                prompt_version="v1",
                policy_version="privacy-gateway-v1",
                provider="mock",
                model="mock-deterministic-v1",
                classification=DataClassification.INTERNAL,
                request_bytes=100,
                estimated_input_tokens=10,
                max_output_tokens=10,
                input_cost_per_1k_tokens_usd=Decimal("0"),
                output_cost_per_1k_tokens_usd=Decimal("0"),
                timeout_seconds=10.0,
            )
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_api_conversations_idempotency_cas_privacy_readonly_and_project_deletion(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path, "api52.db")
    db_url = settings.get_database_url()
    proj_1, proj_2, wf_1, wf_2 = _seed_two_tenants(db_url)
    app = create_app(settings)
    headers_base = {"Origin": _TEST_ORIGIN}

    with TestClient(app) as client:
        # 1. Read-only GETs must NOT create any DB rows — empty project remains deletable!
        assert client.get(f"/api/v1/workspaces/{_WS_1}/budgets").json()["items"] == []
        assert client.get(f"/api/v1/workspaces/{_WS_1}/usage").json()["total_calls"] == 0
        assert client.get(f"/api/v1/projects/{proj_1}/usage").json()["total_calls"] == 0
        assert client.get(f"/api/v1/workflows/{wf_1}/usage").json()["total_calls"] == 0

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                assert session.scalars(select(BudgetModel)).all() == []
                assert session.scalars(select(AIUsageRecordModel)).all() == []
        finally:
            engine.dispose()

        # 2. Cross-tenant access denied with 404 across all endpoints.
        assert client.get(f"/api/v1/workspaces/{_WS_2}/budgets").status_code == 404
        assert client.get(f"/api/v1/workspaces/{_WS_2}/usage").status_code == 404
        assert client.get(f"/api/v1/projects/{proj_2}/usage").status_code == 404
        assert client.get(f"/api/v1/workflows/{wf_2}/usage").status_code == 404
        assert client.get(f"/api/v1/projects/{proj_2}/conversations").status_code == 404
        # Mismatched workflow from another tenant rejected on conversation creation.
        mismatch = client.post(
            f"/api/v1/projects/{proj_1}/conversations",
            headers={**headers_base, "Idempotency-Key": "conv-mismatch-01"},
            json={"title": "Mismatch", "workflow_id": wf_2},
        )
        assert mismatch.status_code == 404

        # 3. Missing Idempotency-Key rejected (422).
        missing_key = client.post(
            f"/api/v1/projects/{proj_1}/conversations",
            headers=headers_base,
            json={"title": "Missing key"},
        )
        assert missing_key.status_code == 422

        # 4. Credential in conversation title rejected BEFORE persistence.
        bad_title = client.post(
            f"/api/v1/projects/{proj_1}/conversations",
            headers={**headers_base, "Idempotency-Key": "conv-bad-title-01"},
            json={"title": "Use " + "sk-" + "test1234567890abcdefghij"},
        )
        assert bad_title.status_code == 403
        assert bad_title.json()["code"] == "AI_PRIVACY_POLICY_DENIED"

        # 5. Create conversation + exact idempotent replay + changed payload 409.
        c_resp = client.post(
            f"/api/v1/projects/{proj_1}/conversations",
            headers={**headers_base, "Idempotency-Key": "conv-create-0001"},
            json={"title": "Q4 Revenue Discussion", "workflow_id": wf_1},
        )
        assert c_resp.status_code == 201
        conv = c_resp.json()
        conv_id = conv["id"]

        c_replay = client.post(
            f"/api/v1/projects/{proj_1}/conversations",
            headers={**headers_base, "Idempotency-Key": "conv-create-0001"},
            json={"title": "Q4 Revenue Discussion", "workflow_id": wf_1},
        )
        assert c_replay.status_code == 201
        assert c_replay.json()["id"] == conv_id

        c_conflict = client.post(
            f"/api/v1/projects/{proj_1}/conversations",
            headers={**headers_base, "Idempotency-Key": "conv-create-0001"},
            json={"title": "Different Title", "workflow_id": wf_1},
        )
        assert c_conflict.status_code == 409
        assert c_conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"

        # 6. Client cannot spoof role/trust_level/pricing (`extra="forbid"` -> 422).
        spoof = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers={**headers_base, "Idempotency-Key": "msg-spoof-00001"},
            json={"content": "Hello", "expected_row_version": 1, "role": "system"},
        )
        assert spoof.status_code == 422

        # 7. Submit message with sentinel content -> verify mock reply, replay safety,
        #    and STRICT separation of content from `ai_usage_records` and `audit_events`.
        sentinel_msg = "CONFIDENTIAL_SENTINEL_PHRASE_449911"
        m_resp = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers={**headers_base, "Idempotency-Key": "msg-submit-0001"},
            json={"content": f"Plan analysis for {sentinel_msg}", "expected_row_version": 1},
        )
        assert m_resp.status_code == 201
        body = m_resp.json()
        assert body["user_message"]["role"] == "user"
        assert body["user_message"]["trust_level"] == "untrusted"
        assert body["assistant_message"]["role"] == "assistant"
        assert body["assistant_message"]["is_mock"] is True
        assert body["assistant_message"]["trust_level"] == "untrusted"
        assert "Mock-generated" in body["assistant_message"]["governance_notice"]
        assert body["usage"]["is_mock"] is True
        assert body["usage"]["outcome"] == "succeeded"

        # Exact replay returns identical result with zero duplicate messages.
        m_replay = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers={**headers_base, "Idempotency-Key": "msg-submit-0001"},
            json={"content": f"Plan analysis for {sentinel_msg}", "expected_row_version": 1},
        )
        assert m_replay.status_code == 201
        assert m_replay.json()["assistant_message"]["id"] == body["assistant_message"]["id"]

        # Stale expected_row_version -> 409 STALE_VERSION_CONFLICT.
        m_stale = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers={**headers_base, "Idempotency-Key": "msg-stale-00001"},
            json={"content": "Follow up", "expected_row_version": 1},
        )
        assert m_stale.status_code == 409
        assert m_stale.json()["code"] == "STALE_VERSION_CONFLICT"

        # Duplicate JSON key rejected by strict JSON middleware.
        dup_resp = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers={
                **headers_base,
                "Content-Type": "application/json",
                "Idempotency-Key": "msg-dupkey-0001",
            },
            content='{"content":"a","content":"b","expected_row_version":3}',
        )
        assert dup_resp.status_code in (400, 422)

        # List messages returns deterministic sequence [1, 2].
        msgs = client.get(f"/api/v1/conversations/{conv_id}/messages").json()["items"]
        assert [m["sequence_number"] for m in msgs] == [1, 2]

        # Audit and usage tables contain ZERO message content or sentinels.
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                for audit in session.scalars(select(AuditEventModel)).all():
                    assert sentinel_msg not in audit.summary
                    assert sentinel_msg not in audit.details_json
                usage_rows = list(session.scalars(select(AIUsageRecordModel)).all())
                assert len(usage_rows) == 1
        finally:
            engine.dispose()

        # Usage & budget read endpoints reflect exact durable state.
        assert client.get(f"/api/v1/projects/{proj_1}/usage").json()["total_calls"] == 1
        assert client.get(f"/api/v1/workflows/{wf_1}/usage").json()["total_calls"] == 1
        budgets = client.get(f"/api/v1/workspaces/{_WS_1}/budgets").json()["items"]
        assert len(budgets) == 2

        # 8. Phase 4.15 controlled project deletion blocks because Phase 5.2 rows exist.
        del_resp = client.delete(
            f"/api/v1/projects/{proj_1}?expected_row_version=1",
            headers=headers_base,
        )
        assert del_resp.status_code == 409
        assert del_resp.json()["code"] == "PROJECT_REFERENCED"
        detail = del_resp.json()["detail"]
        for tbl in ("budgets", "ai_usage_records", "conversations", "messages"):
            assert tbl in detail


@pytest.mark.integration
@pytest.mark.regression
def test_reply_persistence_failure_preserves_usage_accounting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path, "reply_fail.db")
    db_url = settings.get_database_url()
    proj_1, _proj_2, _wf_1, _wf_2 = _seed_two_tenants(db_url)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        mock_prov = DeterministicMockAIProvider(
            default_response=json.dumps({"reply": "Mock reply for resilience test."})
        )
        svc = AIConversationService(
            settings=settings,
            session_factory=sf,
            mock_provider=mock_prov,
            model_config=AIModelConfig(
                input_cost_per_1k_tokens_usd=Decimal("0.10"),
                output_cost_per_1k_tokens_usd=Decimal("0.10"),
            ),
        )
        conv, _ = svc.create_conversation(
            _auth_user(),
            project_id=proj_1,
            payload=ConversationCreateRequest(title="Failure Resilience Test"),
            idempotency_key="conv-resil-0001",
        )

        def _boom(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("simulated reply insert failure")

        monkeypatch.setattr(svc, "_persist_assistant_message_tx", _boom)

        resp, replayed = svc.submit_message(
            _auth_user(),
            conversation_id=conv.id,
            payload=MessageCreateRequest(content="Hello world", expected_row_version=1),
            idempotency_key="msg-resil-00001",
        )
        assert replayed is False
        assert resp.assistant_message is None
        assert resp.reply_persistence_error is not None
        assert resp.usage.outcome == "succeeded"
        assert resp.usage.slot_released is True

        # Usage accounting MUST still be durably persisted!
        with sf() as session:
            usage_rows = list(session.scalars(select(AIUsageRecordModel)).all())
            assert len(usage_rows) == 1
            assert usage_rows[0].outcome == "succeeded"
            assert usage_rows[0].slot_released is True
            proj_b = session.scalar(select(BudgetModel).where(BudgetModel.project_id == proj_1))
            assert proj_b is not None
            assert proj_b.spent_usd_micro > 0
            assert proj_b.reserved_usd_micro == 0

        # Retry with the SAME Idempotency-Key MUST hit the durable 202 claim and NEVER invoke
        # the provider a second time!
        with pytest.raises(WorkflowStateConflictError, match="already in progress"):
            svc.submit_message(
                _auth_user(),
                conversation_id=conv.id,
                payload=MessageCreateRequest(content="Hello world", expected_row_version=1),
                idempotency_key="msg-resil-00001",
            )
        assert mock_prov.call_count == 1
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_simultaneous_identical_message_submissions_invoke_provider_once(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path, "simul_idem.db")
    db_url = settings.get_database_url()
    proj_1, _proj_2, _wf_1, _wf_2 = _seed_two_tenants(db_url)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        in_provider = threading.Event()
        allow_provider_exit = threading.Event()

        def _gated_reply(_env: Any, _max_out: int) -> str:
            in_provider.set()
            allow_provider_exit.wait(timeout=2.0)
            return json.dumps({"reply": "Single mock reply."})

        mock_prov = DeterministicMockAIProvider(responder=_gated_reply)
        svc = AIConversationService(
            settings=settings,
            session_factory=sf,
            mock_provider=mock_prov,
            model_config=AIModelConfig(timeout_seconds=5.0),
        )
        conv, _ = svc.create_conversation(
            _auth_user(),
            project_id=proj_1,
            payload=ConversationCreateRequest(title="Simultaneous Idempotency"),
            idempotency_key="conv-simul-0001",
        )

        first_result: list[Any] = []
        first_error: list[Exception] = []

        def _run_first() -> None:
            try:
                first_result.append(
                    svc.submit_message(
                        _auth_user(),
                        conversation_id=conv.id,
                        payload=MessageCreateRequest(
                            content="Identical concurrent message",
                            expected_row_version=1,
                        ),
                        idempotency_key="msg-simul-00001",
                    )
                )
            except Exception as exc:  # pragma: no cover
                first_error.append(exc)

        t1 = threading.Thread(target=_run_first)
        t1.start()
        assert in_provider.wait(timeout=2.0)

        # While Thread 1 is mid-provider, identical duplicate sees durable 202 claim (NOT a
        # second provider call and NOT STALE_VERSION_CONFLICT).
        with pytest.raises(WorkflowStateConflictError, match="already in progress"):
            svc.submit_message(
                _auth_user(),
                conversation_id=conv.id,
                payload=MessageCreateRequest(
                    content="Identical concurrent message",
                    expected_row_version=1,
                ),
                idempotency_key="msg-simul-00001",
            )

        # Changed payload with same Idempotency-Key returns 409 IDEMPOTENCY_CONFLICT.
        with pytest.raises(IdempotencyConflictError):
            svc.submit_message(
                _auth_user(),
                conversation_id=conv.id,
                payload=MessageCreateRequest(
                    content="Tampered payload",
                    expected_row_version=1,
                ),
                idempotency_key="msg-simul-00001",
            )

        allow_provider_exit.set()
        t1.join(timeout=5.0)
        assert first_error == []
        resp1, replayed1 = first_result[0]
        assert replayed1 is False

        # Completed replay returns exact stored response without calling provider again.
        resp2, replayed2 = svc.submit_message(
            _auth_user(),
            conversation_id=conv.id,
            payload=MessageCreateRequest(
                content="Identical concurrent message",
                expected_row_version=1,
            ),
            idempotency_key="msg-simul-00001",
        )
        assert replayed2 is True
        assert resp2.assistant_message == resp1.assistant_message
        assert mock_prov.call_count == 1

        with sf() as session:
            msgs = list(session.scalars(select(MessageModel)).all())
            assert [m.role for m in sorted(msgs, key=lambda m: m.sequence_number)] == [
                "user",
                "assistant",
            ]
            assert len(list(session.scalars(select(AIUsageRecordModel)).all())) == 1
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_measured_overrun_after_stale_reconciliation_is_preserved(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "stale_overrun.db")
    db_url = settings.get_database_url()
    proj_1, _proj_2, _wf_1, _wf_2 = _seed_two_tenants(db_url)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        ledger = DatabaseBackedAIBudgetLedger(
            session_factory=sf,
            limits=AIBudgetLimits(
                monthly_budget_usd=Decimal("10.00"),
                per_project_budget_usd=Decimal("0.25"),
                max_concurrent_calls=1,
            ),
            instance_id="stale-overrun-inst",
        )
        res = ledger.reserve(
            workspace_id=_WS_1,
            project_id=proj_1,
            workflow_id=None,
            actor_user_id=_USER_1,
            request_id="req-so-1",
            idempotency_key="idem-so-1",
            purpose="objective_interpretation",
            prompt_version="v1",
            policy_version="privacy-gateway-v1",
            provider="mock",
            model="mock-deterministic-v1",
            classification=DataClassification.INTERNAL,
            request_bytes=120,
            estimated_input_tokens=100,
            max_output_tokens=100,
            input_cost_per_1k_tokens_usd=Decimal("0.50"),
            output_cost_per_1k_tokens_usd=Decimal("0.50"),
            timeout_seconds=5.0,
        )
        # Expire lease & stale-reconcile conservatively at $0.10.
        with sf() as session:
            row = session.get(AIUsageRecordModel, res.reservation_id)
            assert row is not None
            row.lease_expires_at = datetime.now(UTC) - timedelta(minutes=5)
            session.commit()
        stale_sum = ledger.reconcile_stale_reservations(workspace_id=_WS_1)
        assert stale_sum.reconciled_count == 1
        assert stale_sum.slots_kept_locked_count == 1

        # Later, measured actual usage reports $0.40 -> incremental $0.30 MUST be charged!
        late = ledger.reconcile(
            res,
            outcome="succeeded",
            actual_usage=TokenUsage(
                input_tokens=600,
                output_tokens=200,
                estimated_cost_usd=Decimal("0.40"),
                usage_estimated=False,
            ),
            release_concurrency_slot=True,
        )
        assert late.actual_cost_usd_micro == usd_to_micro_ceil(Decimal("0.40"))
        assert late.overrun_usd_micro == usd_to_micro_ceil(Decimal("0.30"))
        assert late.usage_estimated is False
        assert late.project_budget_status == "suspended"
        assert late.slot_released is True

        # Replaying the exact same reconciliation MUST NOT double-charge!
        replay = ledger.reconcile(
            res,
            outcome="succeeded",
            actual_usage=TokenUsage(
                input_tokens=600,
                output_tokens=200,
                estimated_cost_usd=Decimal("0.40"),
                usage_estimated=False,
            ),
            release_concurrency_slot=True,
        )
        assert replay.actual_cost_usd_micro == usd_to_micro_ceil(Decimal("0.40"))

        with sf() as session:
            proj_b = session.scalar(select(BudgetModel).where(BudgetModel.project_id == proj_1))
            assert proj_b is not None
            assert micro_to_usd_str(proj_b.spent_usd_micro) == "0.400000"
            assert proj_b.status == "suspended"
            audits = list(
                session.scalars(
                    select(AuditEventModel).where(
                        AuditEventModel.event_type == "ai_budget_overrun_recorded"
                    )
                ).all()
            )
            assert len(audits) == 1
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_service_timeout_holds_db_slot_until_worker_exits(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "svc_timeout.db")
    db_url = settings.get_database_url()
    proj_1, _proj_2, _wf_1, _wf_2 = _seed_two_tenants(db_url)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        started = threading.Event()
        release = threading.Event()

        def _slow(_env: Any, _max_out: int) -> str:
            started.set()
            release.wait(timeout=2.0)
            return json.dumps({"reply": "late mock reply"})

        svc = AIConversationService(
            settings=settings,
            session_factory=sf,
            mock_provider=DeterministicMockAIProvider(responder=_slow),
            model_config=AIModelConfig(timeout_seconds=0.05),
            budget_limits=AIBudgetLimits(max_concurrent_calls=1),
        )
        conv, _ = svc.create_conversation(
            _auth_user(),
            project_id=proj_1,
            payload=ConversationCreateRequest(title="Timeout Slot Test"),
            idempotency_key="conv-tout-00001",
        )
        resp, _ = svc.submit_message(
            _auth_user(),
            conversation_id=conv.id,
            payload=MessageCreateRequest(content="Slow request", expected_row_version=1),
            idempotency_key="msg-tout-000001",
        )
        assert started.is_set()
        assert resp.usage.outcome == "timeout"
        assert resp.usage.slot_released is False
        assert resp.assistant_message is None

        # Second call fails closed while timed-out worker thread is STILL running!
        with pytest.raises(AIBudgetExceededError, match="slot is still held"):
            svc.submit_message(
                _auth_user(),
                conversation_id=conv.id,
                payload=MessageCreateRequest(content="Overlap attempt", expected_row_version=2),
                idempotency_key="msg-tout-000002",
            )

        # Once worker thread finishes, done-callback releases slot cleanly.
        release.set()
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            with sf() as session:
                row = session.get(AIUsageRecordModel, resp.usage.usage_record_id)
                if row is not None and row.slot_released:
                    break
            time.sleep(0.01)

        with sf() as session:
            row = session.get(AIUsageRecordModel, resp.usage.usage_record_id)
            assert row is not None
            assert row.slot_released is True
            assert row.outcome == "timeout"
    finally:
        engine.dispose()
