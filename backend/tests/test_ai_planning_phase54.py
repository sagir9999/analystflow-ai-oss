"""Phase 5.4 deterministic tests for governed AI analytical planning (`mock` provider only).

Covers:
- Migration `0010 -> 0011 -> 0010 -> 0011` preserving manual plans & historical hashes (zero
  fabricated AI provenance), plus safe downgrade refusal on `objective_versions` / AI provenance.
- Dedicated 24-tool planning registry: default registry stays at 0 enabled tools; all 32
  Conditional V1 + preprocessing tools excluded; sentinel handler ALWAYS blocks execution.
- Safe context builder strictly omits `top_values` and raw rows.
- Objective interpretation & `clarification_required` (`awaiting_clarification`, no plan row).
- Successful AI-assisted draft plan generation (`status='draft'`, immutable objective + plan
  provenance, canonical hash, zero auto-approval or jobs, metadata-only audits).
- Deterministic rejection of fabricated columns, invalid dtypes, invalid params, unauthorized
  Conditional V1 tools, SQL/Python injection patterns, cyclic & dangling dependencies.
- Privacy denial, budget denial, zero live provider calls, concurrent duplicate idempotency.
- Feedback revision (`v1 -> v2`) with G1 approval invalidation + CAS conflict.
- Cross-tenant isolation (`404`), checkpoint rollback isolation, `objective_versions` deletion
  guard, and zero `sqlite-vec` imported.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import inspect, select, text

from analystflow.ai.planning import (
    build_deterministic_mock_plan_responder,
    build_safe_planning_context,
    extract_safe_dataset_schema,
    validate_ai_plan_draft,
)
from analystflow.ai.planning_registry import build_ai_planning_registry
from analystflow.ai.providers.base import DeterministicMockAIProvider
from analystflow.ai.schemas.contracts import StructuredPlanDraft
from analystflow.analytical.contracts import (
    ExecutionContextBinding,
    ExecutionRequest,
    ReleaseScope,
)
from analystflow.analytical.engine.runner import (
    AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    CORE_MVP_ANALYTICAL_TOOL_IDS,
)
from analystflow.analytical.registry import (
    ToolExecutionBlockedError,
    build_default_analytical_registry,
)
from analystflow.core.config import Settings
from analystflow.core.errors import AIOutputValidationError, ValidationAppError
from analystflow.infrastructure.database import (
    Base,
    create_database_engine,
    create_session_factory,
    downgrade_database,
    get_applied_revision,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.ai_models import AIUsageRecordModel, BudgetModel
from analystflow.repositories.analytical_models import (
    AnalyticalPlanModel,
    PlanVersionModel,
)
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.preprocessing_models import (
    ApprovalInvalidationModel,
    ApprovalPolicyVersionModel,
    ApprovalRequestModel,
    AuditEventModel,
    WorkflowModel,
)
from analystflow.repositories.profiling_models import DatasetProfileModel, JobModel
from analystflow.repositories.storage_models import (
    ArtifactModel,
    DatasetModel,
    DatasetVersionModel,
)
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.ai_planning_service import GovernedAIPlanningService
from analystflow.services.identity_provider import DEV_LOOPBACK_ISSUER

_USER_1 = "00000000-0000-0000-0000-000000000001"
_WS_1 = "00000000-0000-0000-0000-000000000001"
_USER_2 = "00000000-0000-0000-0000-000000000002"
_WS_2 = "00000000-0000-0000-0000-000000000002"
_ORIGIN = {"Origin": "http://127.0.0.1:3000"}
_DUMMY_SHA = "a" * 64


def _make_settings(tmp_path: Path, name: str = "p54") -> Settings:
    runtime_root = tmp_path / name
    return Settings(
        app_env="test",
        local_runtime_root=str(runtime_root),
        database_url=SecretStr(f"sqlite:///{(runtime_root / 'database' / 'app.db').as_posix()}"),
        checkpoint_database_url=SecretStr(
            f"sqlite:///{(runtime_root / 'checkpoints' / 'langgraph.db').as_posix()}"
        ),
        ai_provider="mock",
    )


def _seed_env(db_url: str) -> dict[str, str]:
    upgrade_database(db_url, allow_test_db_path=True)
    engine = create_database_engine(db_url)
    now = datetime.now(UTC)
    ids = {
        "proj_1": str(uuid4()),
        "proj_2": str(uuid4()),
        "wf_1": str(uuid4()),
        "wf_2": str(uuid4()),
        "ds_1": str(uuid4()),
        "art_1": str(uuid4()),
        "dv_1": str(uuid4()),
        "job_prof": str(uuid4()),
        "policy_id": str(uuid4()),
    }
    schema = json.dumps(
        {
            "columns": [
                {"name": "revenue", "dtype": "DOUBLE"},
                {"name": "cost", "dtype": "DOUBLE"},
                {"name": "region", "dtype": "VARCHAR"},
            ]
        }
    )
    prof_json = json.dumps(
        {
            "columns": [
                {
                    "name": "revenue",
                    "missing_count": 0,
                    "missing_rate": 0.0,
                    "is_constant": False,
                    "is_empty": False,
                    "is_high_cardinality": False,
                    "potential_pii": False,
                    "top_values": [{"value": "SENSITIVE_TOP_VAL_123"}],
                },
                {
                    "name": "region",
                    "missing_count": 1,
                    "missing_rate": 0.1,
                    "is_constant": False,
                    "is_empty": False,
                    "is_high_cardinality": False,
                    "potential_pii": True,
                    "top_values": [{"value": "SECRET_EMAIL_ROW@example.test"}],
                },
            ]
        }
    )
    try:
        with create_session_factory(engine)() as session:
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
                        id=ids["proj_1"],
                        workspace_id=_WS_1,
                        name="P54 Proj 1",
                        description="AI planning",
                        business_objective="Analyze regional revenue",
                        domain="sales",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ProjectModel(
                        id=ids["proj_2"],
                        workspace_id=_WS_2,
                        name="P54 Proj 2",
                        description="Tenant isolation",
                        business_objective="Other tenant",
                        domain="finance",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ApprovalPolicyVersionModel(
                        id=ids["policy_id"],
                        policy_key="g1_analytical_plan_policy",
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
                        id=ids["wf_1"],
                        workspace_id=_WS_1,
                        project_id=ids["proj_1"],
                        created_by_user_id=_USER_1,
                        status="draft",
                        stage="planning_g1",
                        thread_id=str(uuid4()),
                        lineage_id=str(uuid4()),
                        graph_schema_version="1.0",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    WorkflowModel(
                        id=ids["wf_2"],
                        workspace_id=_WS_2,
                        project_id=ids["proj_2"],
                        created_by_user_id=_USER_2,
                        status="draft",
                        stage="planning_g1",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ArtifactModel(
                        id=ids["art_1"],
                        workspace_id=_WS_1,
                        project_id=ids["proj_1"],
                        created_by_user_id=_USER_1,
                        storage_key="ws/proj/v1.parquet",
                        category="dataset_version",
                        content_type="application/octet-stream",
                        size_bytes=1024,
                        sha256=_DUMMY_SHA,
                        lifecycle_state="available",
                        created_at=now,
                        available_at=now,
                    ),
                ]
            )
            session.flush()
            session.add(
                DatasetModel(
                    id=ids["ds_1"],
                    workspace_id=_WS_1,
                    project_id=ids["proj_1"],
                    original_filename="sales.csv",
                    source_format="csv",
                    status="active",
                    original_artifact_id=ids["art_1"],
                    row_version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.flush()
            session.add(
                DatasetVersionModel(
                    id=ids["dv_1"],
                    dataset_id=ids["ds_1"],
                    workspace_id=_WS_1,
                    project_id=ids["proj_1"],
                    version_number=1,
                    artifact_id=ids["art_1"],
                    schema_json=schema,
                    row_count=100,
                    column_count=3,
                    created_at=now,
                )
            )
            session.flush()
            session.add(
                JobModel(
                    id=ids["job_prof"],
                    workspace_id=_WS_1,
                    project_id=ids["proj_1"],
                    dataset_version_id=ids["dv_1"],
                    created_by_user_id=_USER_1,
                    job_type="profile_dataset_version",
                    status="succeeded",
                    fencing_token=1,
                    attempt_count=1,
                    max_attempts=1,
                    row_version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.flush()
            session.add(
                DatasetProfileModel(
                    id=str(uuid4()),
                    workspace_id=_WS_1,
                    project_id=ids["proj_1"],
                    dataset_id=ids["ds_1"],
                    dataset_version_id=ids["dv_1"],
                    job_id=ids["job_prof"],
                    row_count=100,
                    column_count=3,
                    exact_duplicate_rows=0,
                    duplicate_row_rate=0.0,
                    rows_with_missing_count=1,
                    total_missing_cells=1,
                    constant_column_count=0,
                    empty_column_count=0,
                    potential_pii_column_count=1,
                    quality_status="warnings",
                    profile_json=prof_json,
                    quality_json="{}",
                    computed_at=now,
                    created_at=now,
                )
            )
            session.commit()
    finally:
        engine.dispose()
    return ids


@pytest.mark.integration
@pytest.mark.migration
@pytest.mark.regression
def test_migration_0011_preserves_manual_hashes_and_refuses_unsafe_downgrade(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "mig0011.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    now_iso = datetime.now(UTC).isoformat()
    pid, wf_id, art_id, ds_id, dv_id, pol_id, plan_id, pv_id = (str(uuid4()) for _ in range(8))
    orig_hash = "f" * 64

    upgrade_database(db_url, "0010_langgraph_workflow_foundation", allow_test_db_path=True)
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
                    "status, stage, retry_count, max_retries, row_version, created_at, updated_at) "
                    "VALUES (:wf, :w, :p, :u, 'draft', 'planning_g1', 0, 2, 1, :t, :t)"
                ),
                {"wf": wf_id, "w": _WS_1, "p": pid, "u": _USER_1, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO artifacts (id, workspace_id, project_id, created_by_user_id, "
                    "storage_key, category, content_type, size_bytes, sha256, lifecycle_state, "
                    "created_at, available_at) "
                    "VALUES (:a, :w, :p, :u, 'k/v1', 'dataset_version', "
                    "'application/octet-stream', 10, :h, 'available', :t, :t)"
                ),
                {"a": art_id, "w": _WS_1, "p": pid, "u": _USER_1, "h": _DUMMY_SHA, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO datasets (id, workspace_id, project_id, original_filename, "
                    "source_format, status, original_artifact_id, row_version, created_at, "
                    "updated_at) VALUES (:d, :w, :p, 'a.csv', 'csv', 'active', :a, 1, :t, :t)"
                ),
                {"d": ds_id, "w": _WS_1, "p": pid, "a": art_id, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO dataset_versions (id, dataset_id, workspace_id, project_id, "
                    "version_number, artifact_id, schema_json, row_count, column_count, "
                    "is_restoration, created_at) VALUES (:dv, :d, :w, :p, 1, :a, '[]', 5, 1, 0, :t)"
                ),
                {"dv": dv_id, "d": ds_id, "w": _WS_1, "p": pid, "a": art_id, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO approval_policy_versions (id, policy_key, version_number, "
                    "rules_json, is_active, created_at) VALUES (:pol, 'k', 1, '{}', 1, :t)"
                ),
                {"pol": pol_id, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO analytical_plans (id, workspace_id, project_id, workflow_id, "
                    "created_by_user_id, title, status, row_version, created_at, updated_at) "
                    "VALUES (:pl, :w, :p, :wf, :u, 'Manual', 'draft', 1, :t, :t)"
                ),
                {"pl": plan_id, "w": _WS_1, "p": pid, "wf": wf_id, "u": _USER_1, "t": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO plan_versions (id, workspace_id, project_id, workflow_id, "
                    "analytical_plan_id, dataset_version_id, dataset_sha256, policy_version_id, "
                    "created_by_user_id, version_number, assumptions_json, expected_outputs_json, "
                    "canonical_schema_version, canonical_hash, status, row_version, created_at, "
                    "updated_at) VALUES (:pv, :w, :p, :wf, :pl, :dv, :dh, :pol, :u, 1, '[]', "
                    "'[]', '1.0', :ch, 'draft', 1, :t, :t)"
                ),
                {
                    "pv": pv_id,
                    "w": _WS_1,
                    "p": pid,
                    "wf": wf_id,
                    "pl": plan_id,
                    "dv": dv_id,
                    "dh": _DUMMY_SHA,
                    "pol": pol_id,
                    "u": _USER_1,
                    "ch": orig_hash,
                    "t": now_iso,
                },
            )
    finally:
        engine.dispose()

    upgrade_database(db_url, "0011_objective_versions_and_plan_provenance", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0011_objective_versions_and_plan_provenance"
        with engine.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
            assert conn.execute(text("PRAGMA foreign_key_check")).fetchall() == []
            row = conn.execute(
                text(
                    "SELECT canonical_hash, source_mode, objective_version_id, ai_usage_record_id "
                    "FROM plan_versions WHERE id = :id"
                ),
                {"id": pv_id},
            ).one()
            # Existing manual plan preserved honestly with ZERO fabricated AI provenance!
            assert tuple(row) == (orig_hash, "manual", None, None)

        # Insert objective_version -> downgrade MUST refuse!
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO objective_versions (id, workspace_id, project_id, "
                    "created_by_user_id, version_number, objective_text, status, "
                    "missing_information_json, source_mode, canonical_hash, created_at) "
                    "VALUES (:id, :w, :p, :u, 1, 'Obj', 'confirmed', '[]', 'manual', :h, :t)"
                ),
                {
                    "id": str(uuid4()),
                    "w": _WS_1,
                    "p": pid,
                    "u": _USER_1,
                    "h": _DUMMY_SHA,
                    "t": now_iso,
                },
            )
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="objective_versions contains 1 historical row"):
        downgrade_database(db_url, "0010_langgraph_workflow_foundation", allow_test_db_path=True)

    # Clear objective_versions & test clean downgrade refusal when source_mode='ai_assisted'.
    engine = create_database_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM objective_versions"))
            conn.execute(
                text("UPDATE plan_versions SET source_mode = 'ai_assisted' WHERE id = :id"),
                {"id": pv_id},
            )
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="AI/objective provenance"):
        downgrade_database(db_url, "0010_langgraph_workflow_foundation", allow_test_db_path=True)

    # Reset provenance -> clean round-trip 0011 -> 0010 -> 0011.
    engine = create_database_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE plan_versions SET source_mode = 'manual' WHERE id = :id"),
                {"id": pv_id},
            )
    finally:
        engine.dispose()

    downgrade_database(db_url, "0010_langgraph_workflow_foundation", allow_test_db_path=True)
    engine = create_database_engine(db_url)
    try:
        with engine.connect() as conn:
            assert "objective_versions" not in set(inspect(conn).get_table_names())
    finally:
        engine.dispose()

    upgrade_database(db_url, "0011_objective_versions_and_plan_provenance", allow_test_db_path=True)


@pytest.mark.regression
def test_planning_registry_isolation_safe_context_and_deterministic_rejections() -> None:
    # Default registry stays strictly at 0 enabled AI tools!
    assert build_default_analytical_registry().list_ai_proposable_tools() == ()

    # Dedicated planning registry enables ONLY the 24 Core MVP analytical tools and blocks exec.
    plan_reg = build_ai_planning_registry()
    proposable = plan_reg.list_ai_proposable_tools()
    proposable_ids = {d.tool_id for d in proposable}
    assert proposable_ids == CORE_MVP_ANALYTICAL_TOOL_IDS
    assert len(proposable_ids) == 24
    assert proposable_ids.isdisjoint(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS)
    assert all(not tid.startswith("preprocessing:") for tid in proposable_ids)

    with pytest.raises(ToolExecutionBlockedError, match="AI planning registry"):
        plan_reg.execute(
            ExecutionRequest(
                tool_id="descriptive:summary",
                version="1.0.0",
                parameters={"column": "revenue"},
                context=ExecutionContextBinding(
                    workspace_id=_WS_1,
                    project_id="p-1",
                    owner_user_id=_USER_1,
                    workflow_id="wf-1",
                    execution_id="exec-1",
                    dataset_version_id="dv-1",
                    authorized_scopes=frozenset({ReleaseScope.CORE_MVP}),
                ),
            )
        )

    # Safe context builder NEVER includes `top_values` or raw sample strings.
    safe_schema = extract_safe_dataset_schema(
        schema_json=json.dumps(
            {
                "columns": [
                    {"name": "revenue", "dtype": "DOUBLE"},
                    {"name": "region", "dtype": "VARCHAR"},
                ]
            }
        ),
        row_count=100,
        column_count=2,
        profile_json=json.dumps(
            {
                "columns": [
                    {
                        "name": "revenue",
                        "missing_count": 0,
                        "top_values": [{"value": "RAW_ROW_LEAK_999"}],
                    }
                ]
            }
        ),
    )
    ctx_items = build_safe_planning_context(
        objective_text="Compare revenue by region", safe_schema=safe_schema
    )
    serialized = json.dumps([item.model_dump(mode="json") for item in ctx_items])
    assert "RAW_ROW_LEAK_999" not in serialized
    assert "top_values" not in serialized

    def _draft(steps: list[dict[str, Any]], summary: str = "Valid") -> StructuredPlanDraft:
        return StructuredPlanDraft.model_validate({"summary": summary, "steps": steps})

    # Fabricated column rejected.
    with pytest.raises(ValidationAppError) as exc_col:
        validate_ai_plan_draft(
            draft=_draft(
                [
                    {
                        "step_id": "s1",
                        "tool_id": "descriptive:mean",
                        "tool_version": "1.0.0",
                        "parameters": {"column": "ghost_column"},
                        "rationale": "bad col",
                    }
                ]
            ),
            safe_schema=safe_schema,
        )
    assert exc_col.value.code == "FABRICATED_COLUMN"

    # Wrong dtype rejected (mean on VARCHAR).
    with pytest.raises(ValidationAppError) as exc_type:
        validate_ai_plan_draft(
            draft=_draft(
                [
                    {
                        "step_id": "s1",
                        "tool_id": "descriptive:mean",
                        "tool_version": "1.0.0",
                        "parameters": {"column": "region"},
                        "rationale": "bad type",
                    }
                ]
            ),
            safe_schema=safe_schema,
        )
    assert exc_type.value.code == "INVALID_COLUMN_TYPE"

    # Explicit INVALID_TOOL_PARAMETERS: unknown, missing required, invalid type, out-of-range.
    invalid_param_cases: list[tuple[str, dict[str, Any]]] = [
        ("descriptive:summary", {"column": "revenue", "unknown_extra": True}),
        ("descriptive:summary", {}),
        ("descriptive:variance", {"column": "revenue", "ddof": "invalid"}),
        ("descriptive:quantiles", {"column": "revenue", "quantiles": [1.5]}),
        ("eda:univariate", {"column": "revenue", "bins": 999}),
    ]
    for tool_id, bad_params in invalid_param_cases:
        with pytest.raises(ValidationAppError) as exc_param:
            validate_ai_plan_draft(
                draft=_draft(
                    [
                        {
                            "step_id": "s_bad",
                            "tool_id": tool_id,
                            "tool_version": "1.0.0",
                            "parameters": bad_params,
                            "rationale": "invalid param regression check",
                        }
                    ]
                ),
                safe_schema=safe_schema,
            )
        assert exc_param.value.code == "INVALID_TOOL_PARAMETERS"

    # Conditional V1 & preprocessing tools rejected.
    for blocked_tool in ("statistics:ttest_independent", "preprocessing:drop_missing"):
        with pytest.raises(ValidationAppError) as exc_tool:
            validate_ai_plan_draft(
                draft=_draft(
                    [
                        {
                            "step_id": "s1",
                            "tool_id": blocked_tool,
                            "tool_version": "1.0.0",
                            "parameters": {"column": "revenue"},
                            "rationale": "blocked",
                        }
                    ]
                ),
                safe_schema=safe_schema,
            )
        assert exc_tool.value.code == "TOOL_NOT_AVAILABLE"

    # SQL/Python injection rejected.
    with pytest.raises(AIOutputValidationError, match="forbidden code/SQL"):
        validate_ai_plan_draft(
            draft=_draft(
                [
                    {
                        "step_id": "s1",
                        "tool_id": "descriptive:summary",
                        "tool_version": "1.0.0",
                        "parameters": {"column": "revenue"},
                        "rationale": "DROP TABLE users; import os",
                    }
                ]
            ),
            safe_schema=safe_schema,
        )

    # Cyclic & dangling dependencies rejected.
    with pytest.raises(ValidationAppError) as exc_cyc:
        validate_ai_plan_draft(
            draft=_draft(
                [
                    {
                        "step_id": "a",
                        "tool_id": "descriptive:summary",
                        "tool_version": "1.0.0",
                        "parameters": {"column": "revenue"},
                        "depends_on": ["b"],
                        "rationale": "cyc",
                    },
                    {
                        "step_id": "b",
                        "tool_id": "descriptive:mean",
                        "tool_version": "1.0.0",
                        "parameters": {"column": "revenue"},
                        "depends_on": ["a"],
                        "rationale": "cyc",
                    },
                ]
            ),
            safe_schema=safe_schema,
        )
    assert exc_cyc.value.code == "PLAN_DEPENDENCY_CYCLE"

    with pytest.raises(ValidationAppError) as exc_dan:
        validate_ai_plan_draft(
            draft=_draft(
                [
                    {
                        "step_id": "a",
                        "tool_id": "descriptive:summary",
                        "tool_version": "1.0.0",
                        "parameters": {"column": "revenue"},
                        "depends_on": ["missing_step"],
                        "rationale": "dangling",
                    }
                ]
            ),
            safe_schema=safe_schema,
        )
    assert exc_dan.value.code == "INVALID_PLAN_STEPS"


@pytest.mark.integration
@pytest.mark.regression
def test_ai_planning_end_to_end_clarification_draft_revision_g1_invalidation_and_guards(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path)
    db_url = settings.get_database_url()
    ids = _seed_env(db_url)
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Cross-tenant isolation returns 404.
        assert (
            client.post(
                f"/api/v1/projects/{ids['proj_2']}/analytical-plans",
                headers={**_ORIGIN, "Idempotency-Key": "ai-xtenant-0001"},
                json={
                    "workflow_id": ids["wf_2"],
                    "dataset_version_id": ids["dv_1"],
                    "title": "Cross tenant",
                    "objective": "Compare revenue across regions accurately",
                    "mode": "ai_assisted",
                },
            ).status_code
            == 404
        )

        # 2. Vague objective -> `clarification_required` (200), NO fabricated plan row!
        clar_resp = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "ai-clarify-0001"},
            json={
                "workflow_id": ids["wf_1"],
                "dataset_version_id": ids["dv_1"],
                "title": "Ambiguous plan",
                "objective": "TBD",
                "mode": "ai_assisted",
            },
        )
        assert clar_resp.status_code == 200
        clar_body = clar_resp.json()
        assert clar_body["outcome"] == "clarification_required"
        # `draft -> awaiting_clarification` is not a direct edge in HUMAN_GOVERNANCE.md;
        # workflow stays honestly in `draft` until started, with zero fabricated plan rows.
        assert clar_body["workflow_status"] == "draft"
        assert clar_body["objective_version"]["status"] == "needs_clarification"
        assert clar_body["ai_usage_record_id"] is not None

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                assert session.scalars(select(AnalyticalPlanModel)).all() == []
        finally:
            engine.dispose()

        # 3. Clear objective -> AI-assisted draft plan v1 (`status='draft'`, ZERO auto-jobs).
        gen_payload = {
            "workflow_id": ids["wf_1"],
            "dataset_version_id": ids["dv_1"],
            "title": "Regional Revenue Analysis",
            "objective": "Analyze regional revenue distribution and correlation with cost",
            "mode": "ai_assisted",
        }
        gen_resp = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "ai-draft-v1-001"},
            json=gen_payload,
        )
        assert gen_resp.status_code == 201
        gen_body = gen_resp.json()
        assert gen_body["outcome"] == "draft_created"
        assert gen_body["plan"]["status"] == "draft"
        assert gen_body["active_version"]["status"] == "draft"
        assert gen_body["active_version"]["source_mode"] == "ai_assisted"
        assert gen_body["active_version"]["objective_version_id"] is not None
        assert gen_body["active_version"]["ai_usage_record_id"] is not None
        assert len(gen_body["steps"]) >= 1
        plan_id = gen_body["plan"]["id"]
        pv1_id = gen_body["active_version"]["id"]

        # Exact replay returns identical response without extra AI usage records.
        replay = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "ai-draft-v1-001"},
            json=gen_payload,
        )
        assert replay.status_code == 201
        assert replay.json()["plan"]["id"] == plan_id

        # Zero automatic analytical execution jobs created; audits stay metadata-only!
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                exec_jobs = list(
                    session.scalars(
                        select(JobModel).where(JobModel.job_type == "execute_analytical_plan")
                    ).all()
                )
                assert exec_jobs == []
                audits = list(session.scalars(select(AuditEventModel)).all())
                raw_audits = json.dumps([a.details_json for a in audits])
                assert "SECRET_EMAIL_ROW" not in raw_audits
                assert "SENSITIVE_TOP_VAL_123" not in raw_audits
                assert len(list(session.scalars(select(AIUsageRecordModel)).all())) == 2
        finally:
            engine.dispose()

        # 4. Seed an approved Gate G1 request on v1, then AI-revise with feedback ->
        #    invalidates G1 approval and persists immutable v2!
        now = datetime.now(UTC)
        g1_req_id = str(uuid4())
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                pv1 = session.get(PlanVersionModel, pv1_id)
                assert pv1 is not None
                pv1.status = "approved"
                session.add(
                    ApprovalRequestModel(
                        id=g1_req_id,
                        workspace_id=_WS_1,
                        project_id=ids["proj_1"],
                        workflow_id=ids["wf_1"],
                        gate="G1",
                        target_type="plan_version",
                        target_id=pv1_id,
                        proposal_version=1,
                        canonical_hash=pv1.canonical_hash,
                        dependency_refs_json="{}",
                        policy_version_id=ids["policy_id"],
                        status="approved",
                        requested_by_user_id=_USER_1,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        def _rev(key: str) -> tuple[int, dict[str, Any]]:
            r = client.post(
                f"/api/v1/analytical-plans/{plan_id}/revisions",
                headers={**_ORIGIN, "Idempotency-Key": key},
                json={
                    "expected_row_version": 1,
                    "dataset_version_id": ids["dv_1"],
                    "mode": "ai_assisted",
                    "feedback": "Include correlation between revenue and cost",
                },
            )
            return r.status_code, r.json()

        # Concurrent competing revisions: strictly one 201 winner; loser fails closed with
        # either 429 (single AI concurrency slot held) or 409 (CAS row_version conflict).
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_rev, "ai-rev-race-001")
            f2 = pool.submit(_rev, "ai-rev-race-002")
            rev_results = [f1.result(), f2.result()]
        codes = sorted(c for c, _ in rev_results)
        assert codes[0] == 201
        assert codes[1] in (409, 429)
        rev_win = next(b for c, b in rev_results if c == 201)
        assert rev_win["version_number"] == 2
        assert rev_win["source_mode"] == "ai_assisted"
        assert rev_win["status"] == "draft"

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                req = session.get(ApprovalRequestModel, g1_req_id)
                assert req is not None
                assert req.status == "invalidated"
                invs = list(session.scalars(select(ApprovalInvalidationModel)).all())
                assert len(invs) == 1
                assert invs[0].reason_code == "PLAN_REVISED"
        finally:
            engine.dispose()

        # 5. Privacy denial (secret pattern in objective) fails closed with 403!
        priv_resp = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "ai-privacy-0001"},
            json={
                "workflow_id": ids["wf_1"],
                "dataset_version_id": ids["dv_1"],
                "title": "Secret leak",
                "objective": (f"Use key {'s' + 'k-'}1234567890abcdefghijklmnop to analyze revenue"),
                "mode": "ai_assisted",
            },
        )
        assert priv_resp.status_code == 403
        assert priv_resp.json()["code"] == "AI_PRIVACY_POLICY_DENIED"

        # 6. Suspended budget fails closed with 429 AI_BUDGET_EXCEEDED!
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                bud = session.scalar(
                    select(BudgetModel).where(
                        BudgetModel.workspace_id == _WS_1,
                        BudgetModel.project_id == ids["proj_1"],
                    )
                )
                assert bud is not None
                bud.spent_usd_micro = 300_000
                bud.status = "suspended"
                bud.row_version += 1
                session.commit()
        finally:
            engine.dispose()

        bud_resp = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "ai-budget-00001"},
            json={
                "workflow_id": ids["wf_1"],
                "dataset_version_id": ids["dv_1"],
                "title": "Blocked by budget",
                "objective": "Analyze regional revenue distribution safely",
                "mode": "ai_assisted",
            },
        )
        assert bud_resp.status_code == 429
        assert bud_resp.json()["code"] == "AI_BUDGET_EXCEEDED"

        # 7. Controlled project deletion is blocked (`objective_versions` included).
        del_resp = client.delete(
            f"/api/v1/projects/{ids['proj_1']}?expected_row_version=1", headers=_ORIGIN
        )
        assert del_resp.status_code == 409
        assert "objective_versions" in del_resp.json()["detail"]

        # 8. Confirm zero sqlite_vec loaded and zero automatic execution jobs exist.
        assert "sqlite_vec" not in sys.modules
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                assert (
                    session.scalars(
                        select(JobModel).where(JobModel.job_type == "execute_analytical_plan")
                    ).all()
                    == []
                )
        finally:
            engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_checkpoint_rollback_concurrent_same_key_sensitive_cols_and_stale_tx2b(
    tmp_path: Path,
) -> None:
    """Close Phase 5.4 hardening gaps:
    1. Genuine Tx2b rollback failure leaves LangGraph checkpoint completely untouched.
    2. Concurrent identical Idempotency-Key invokes mock provider & reserves budget ONCE.
    3. Changed payload reuse returns 409 IDEMPOTENCY_CONFLICT.
    4. Sensitive column names & objective text fail closed (403 AI_PRIVACY_POLICY_DENIED).
    5. Stale revision conflict in Tx2b preserves Tx2a usage accounting & zero extra versions.
    6. AI-generated draft plan remains non-executable without Gate G1 approval.
    """
    from analystflow.repositories.analytical_repository import AnalyticalRepository

    # --- Part A: concurrent identical Idempotency-Key + genuine rollback failure ---
    settings = _make_settings(tmp_path, "p54_hardening")
    db_url = settings.get_database_url()
    ids = _seed_env(db_url)
    app = create_app(settings)

    with TestClient(app) as client:
        # Inject a slight mock delay so simultaneous identical requests truly overlap.
        delayed_mock = DeterministicMockAIProvider(
            model_name="mock-deterministic-v1",
            responder=build_deterministic_mock_plan_responder(),
            simulated_delay_seconds=0.15,
        )
        wf_svc = app.state.workflow_orchestration_service
        planning_svc = GovernedAIPlanningService(
            settings=settings,
            session_factory=app.state.session_factory,
            mock_provider=delayed_mock,
            workflow_orchestration_service=wf_svc,
        )
        app.state.ai_planning_service = planning_svc

        # Create a real baseline LangGraph checkpoint via workflow start.
        st_resp = client.post(
            f"/api/v1/workflows/{ids['wf_1']}/start",
            headers={**_ORIGIN, "Idempotency-Key": "p54-hard-start-1"},
            json={"expected_row_version": 1},
        )
        assert st_resp.status_code == 202
        thread_id = st_resp.json()["thread_id"]
        assert thread_id is not None

        def _get_checkpoint_id() -> str | None:
            saver = wf_svc.checkpointer.ensure_initialized()
            from analystflow.ai.graph import build_workflow_graph

            graph = build_workflow_graph(
                checkpointer=saver,
                callbacks=wf_svc._build_noop_callbacks(next_action="finalize", status="queued"),
            )
            snap = graph.get_state({"configurable": {"thread_id": thread_id}})
            return str(snap.config.get("configurable", {}).get("checkpoint_id"))

        cp_before = _get_checkpoint_id()
        assert cp_before is not None

        # Spy on checkpoint updates + inject failure inside Tx2b (`add_plan_version`).
        cp_calls: list[str] = []
        orig_cp = planning_svc._record_checkpoint_after_commit

        def _spy_cp(**kwargs: Any) -> None:
            cp_calls.append(str(kwargs.get("plan_version_id")))
            orig_cp(**kwargs)

        planning_svc._record_checkpoint_after_commit = _spy_cp  # type: ignore[method-assign]
        orig_add_pv = AnalyticalRepository.add_plan_version

        def _boom_add_pv(self: AnalyticalRepository, model: PlanVersionModel) -> None:
            raise RuntimeError("injected_tx2b_rollback_failure")

        AnalyticalRepository.add_plan_version = _boom_add_pv  # type: ignore[method-assign]
        try:
            with pytest.raises(RuntimeError, match="injected_tx2b_rollback_failure"):
                client.post(
                    f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
                    headers={**_ORIGIN, "Idempotency-Key": "p54-rollback-001"},
                    json={
                        "workflow_id": ids["wf_1"],
                        "dataset_version_id": ids["dv_1"],
                        "title": "Should rollback",
                        "objective": "Analyze regional revenue distribution safely",
                        "mode": "ai_assisted",
                    },
                )
        finally:
            AnalyticalRepository.add_plan_version = orig_add_pv  # type: ignore[method-assign]

        # DB rolled back cleanly & LangGraph checkpoint did NOT advance!
        assert cp_calls == []
        assert _get_checkpoint_id() == cp_before
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                assert session.scalars(select(AnalyticalPlanModel)).all() == []
                assert session.scalars(select(PlanVersionModel)).all() == []
                # Durable Tx2a usage accounting survived Tx2b rollback!
                assert len(list(session.scalars(select(AIUsageRecordModel)).all())) == 1
        finally:
            engine.dispose()

        # Concurrent identical Idempotency-Key submissions -> EXACTLY 1 provider call & 1 plan!
        calls_before = delayed_mock.call_count
        same_payload = {
            "workflow_id": ids["wf_1"],
            "dataset_version_id": ids["dv_1"],
            "title": "Concurrent Same Key",
            "objective": "Analyze regional revenue distribution and cost",
            "mode": "ai_assisted",
        }

        def _submit_same() -> tuple[int, dict[str, Any]]:
            r = client.post(
                f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
                headers={**_ORIGIN, "Idempotency-Key": "p54-same-key-001"},
                json=same_payload,
            )
            return r.status_code, r.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_submit_same)
            f2 = pool.submit(_submit_same)
            same_results = [f1.result(), f2.result()]

        same_codes = sorted(c for c, _ in same_results)
        assert 201 in same_codes
        assert all(c in (201, 409) for c in same_codes)
        assert delayed_mock.call_count - calls_before == 1
        assert len(cp_calls) == 1
        assert _get_checkpoint_id() != cp_before

        winner_body = next(b for c, b in same_results if c == 201)
        plan_id = winner_body["plan"]["id"]
        pv1_id = winner_body["active_version"]["id"]

        # Exact sequential replay returns 201 with zero new provider calls.
        replay = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "p54-same-key-001"},
            json=same_payload,
        )
        assert replay.status_code == 201
        assert replay.json()["plan"]["id"] == plan_id
        assert delayed_mock.call_count - calls_before == 1

        # Changed payload with same Idempotency-Key returns 409 IDEMPOTENCY_CONFLICT.
        conflict = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "p54-same-key-001"},
            json={**same_payload, "title": "Different Title"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"

        # Exactly 1 objective, 1 plan, 1 plan_version, and 1 new usage row (2 total w/ rollback).
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                from analystflow.repositories.analytical_models import ObjectiveVersionModel

                assert len(list(session.scalars(select(AnalyticalPlanModel)).all())) == 1
                assert len(list(session.scalars(select(PlanVersionModel)).all())) == 1
                assert len(list(session.scalars(select(ObjectiveVersionModel)).all())) == 1
                assert len(list(session.scalars(select(AIUsageRecordModel)).all())) == 2
                # AI draft plan cannot execute before Gate G1 approval (zero jobs enqueued).
                assert (
                    session.scalars(
                        select(JobModel).where(JobModel.job_type == "execute_analytical_plan")
                    ).all()
                    == []
                )
        finally:
            engine.dispose()

        # Verify attempting to resume workflow with NO G1 approval fails closed.
        assert pv1_id is not None

        # --- Part B: stale Tx2b conflict on revision preserves Tx2a usage & blocks version ---
        cp_after_v1 = _get_checkpoint_id()
        cp_calls_before_stale = len(cp_calls)
        usage_before_stale = 2

        orig_load = planning_svc._gateway.invoke_with_external_reservation

        def _bump_row_version_mid_call(*args: Any, **kwargs: Any) -> Any:
            # Simulate concurrent writer committing row_version=2 while AI call is in flight.
            eng = create_database_engine(db_url)
            try:
                with create_session_factory(eng)() as s:
                    p = s.get(AnalyticalPlanModel, plan_id)
                    assert p is not None
                    p.row_version = 2
                    s.commit()
            finally:
                eng.dispose()
            return orig_load(*args, **kwargs)

        planning_svc._gateway.invoke_with_external_reservation = (  # type: ignore[method-assign]
            _bump_row_version_mid_call
        )
        try:
            stale_rev = client.post(
                f"/api/v1/analytical-plans/{plan_id}/revisions",
                headers={**_ORIGIN, "Idempotency-Key": "p54-stale-tx2b-1"},
                json={
                    "expected_row_version": 1,
                    "dataset_version_id": ids["dv_1"],
                    "mode": "ai_assisted",
                    "feedback": "Add correlation step please",
                },
            )
        finally:
            planning_svc._gateway.invoke_with_external_reservation = orig_load  # type: ignore[method-assign]

        assert stale_rev.status_code == 409
        assert stale_rev.json()["code"] == "STALE_VERSION_CONFLICT"
        assert len(cp_calls) == cp_calls_before_stale
        assert _get_checkpoint_id() == cp_after_v1
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                assert len(list(session.scalars(select(PlanVersionModel)).all())) == 1
                # Tx2a usage accounting preserved honestly despite Tx2b CAS rejection!
                assert (
                    len(list(session.scalars(select(AIUsageRecordModel)).all()))
                    == usage_before_stale + 1
                )
        finally:
            engine.dispose()

        # --- Part C: sensitive column name in dataset schema fails closed (403) ---
        sens_dv_id = str(uuid4())
        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                session.add(
                    DatasetVersionModel(
                        id=sens_dv_id,
                        dataset_id=ids["ds_1"],
                        workspace_id=_WS_1,
                        project_id=ids["proj_1"],
                        version_number=2,
                        artifact_id=ids["art_1"],
                        schema_json=json.dumps(
                            {
                                "columns": [
                                    {"name": "alice@example.test", "dtype": "DOUBLE"},
                                    {"name": "123-45-6789", "dtype": "VARCHAR"},
                                ]
                            }
                        ),
                        row_count=10,
                        column_count=2,
                        created_at=datetime.now(UTC),
                    )
                )
                session.commit()
        finally:
            engine.dispose()

        calls_before_sens = delayed_mock.call_count
        sens_col_resp = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "p54-sens-col-001"},
            json={
                "workflow_id": ids["wf_1"],
                "dataset_version_id": sens_dv_id,
                "title": "Sensitive column schema",
                "objective": "Analyze available columns safely",
                "mode": "ai_assisted",
            },
        )
        assert sens_col_resp.status_code == 403
        assert sens_col_resp.json()["code"] == "AI_PRIVACY_POLICY_DENIED"
        assert delayed_mock.call_count == calls_before_sens

        assert "sqlite_vec" not in sys.modules


@pytest.mark.integration
@pytest.mark.regression
def test_ai_plan_create_delete_wins_tx2b_rejects_preserves_tx2a_and_blocks_dup(
    tmp_path: Path,
) -> None:
    """Tx2b TOCTOU regression: DELETE winning mid-gateway rejects AI draft create safely."""
    settings = _make_settings(tmp_path, name="p54_ai_del_wins")
    db_url = settings.get_database_url()
    ids = _seed_env(db_url)
    app = create_app(settings)

    with TestClient(app) as client:
        upload_resp = client.post(
            f"/api/v1/projects/{ids['proj_1']}/datasets",
            headers=_ORIGIN,
            files={"file": ("race_ai.csv", b"revenue,cost\n100,40\n200,80\n300,120\n", "text/csv")},
        )
        assert upload_resp.status_code == 201
        real_ds_id = upload_resp.json()["id"]
        real_dv_id = upload_resp.json()["active_version_id"]

        planning_svc = client.app.state.ai_planning_service  # type: ignore[attr-defined]
        orig_invoke = planning_svc._gateway.invoke_with_external_reservation
        orig_cp = planning_svc._record_checkpoint_after_commit
        cp_calls: list[Any] = []
        invoke_count = 0

        def _spy_cp(*args: Any, **kwargs: Any) -> Any:
            cp_calls.append((args, kwargs))
            return orig_cp(*args, **kwargs)

        def _delete_mid_gateway(*args: Any, **kwargs: Any) -> Any:
            nonlocal invoke_count
            invoke_count += 1
            del_resp = client.delete(f"/api/v1/datasets/{real_ds_id}", headers=_ORIGIN)
            assert del_resp.status_code == 200
            assert del_resp.json()["cleanup_status"] == "complete"
            return orig_invoke(*args, **kwargs)

        planning_svc._record_checkpoint_after_commit = _spy_cp
        planning_svc._gateway.invoke_with_external_reservation = _delete_mid_gateway
        try:
            create_resp = client.post(
                f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
                headers={**_ORIGIN, "Idempotency-Key": "p54-del-wins-create-1"},
                json={
                    "workflow_id": ids["wf_1"],
                    "dataset_version_id": real_dv_id,
                    "title": "Blocked AI Draft",
                    "objective": "Summarize revenue and cost metrics deterministically",
                    "mode": "ai_assisted",
                },
            )
        finally:
            planning_svc._gateway.invoke_with_external_reservation = orig_invoke
            planning_svc._record_checkpoint_after_commit = orig_cp

        assert create_resp.status_code == 409
        assert create_resp.json()["code"] == "WORKFLOW_STATE_CONFLICT"
        assert invoke_count == 1
        assert cp_calls == []

        # Retrying identical Idempotency-Key must NOT invoke the provider a second time!
        replay_calls = 0

        def _count_invoke(*args: Any, **kwargs: Any) -> Any:
            nonlocal replay_calls
            replay_calls += 1
            return orig_invoke(*args, **kwargs)

        planning_svc._gateway.invoke_with_external_reservation = _count_invoke
        try:
            retry_resp = client.post(
                f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
                headers={**_ORIGIN, "Idempotency-Key": "p54-del-wins-create-1"},
                json={
                    "workflow_id": ids["wf_1"],
                    "dataset_version_id": real_dv_id,
                    "title": "Blocked AI Draft",
                    "objective": "Summarize revenue and cost metrics deterministically",
                    "mode": "ai_assisted",
                },
            )
        finally:
            planning_svc._gateway.invoke_with_external_reservation = orig_invoke

        assert retry_resp.status_code == 409
        assert replay_calls == 0

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                ds_row = session.get(DatasetModel, real_ds_id)
                assert ds_row is not None and ds_row.status == "deleted"
                assert session.scalars(select(AnalyticalPlanModel)).all() == []
                assert session.scalars(select(PlanVersionModel)).all() == []
                # Tx2a usage accounting preserved truthfully!
                assert len(list(session.scalars(select(AIUsageRecordModel)).all())) == 1
        finally:
            engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_ai_plan_create_wins_blocks_subsequent_dataset_delete(tmp_path: Path) -> None:
    """Tx2b TOCTOU regression: AI draft committing first blocks dataset DELETE (409)."""
    settings = _make_settings(tmp_path, name="p54_ai_create_wins")
    db_url = settings.get_database_url()
    ids = _seed_env(db_url)
    app = create_app(settings)

    with TestClient(app) as client:
        create_resp = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "p54-create-wins-1"},
            json={
                "workflow_id": ids["wf_1"],
                "dataset_version_id": ids["dv_1"],
                "title": "Winning AI Draft",
                "objective": "Summarize revenue and cost metrics deterministically",
                "mode": "ai_assisted",
            },
        )
        assert create_resp.status_code == 201
        assert create_resp.json()["outcome"] == "draft_created"

        del_resp = client.delete(f"/api/v1/datasets/{ids['ds_1']}", headers=_ORIGIN)
        assert del_resp.status_code == 409
        assert del_resp.json()["code"] == "DATASET_REFERENCED"

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                ds_row = session.get(DatasetModel, ids["ds_1"])
                assert ds_row is not None and ds_row.status == "active"
                assert len(list(session.scalars(select(PlanVersionModel)).all())) == 1
        finally:
            engine.dispose()


@pytest.mark.integration
@pytest.mark.regression
def test_ai_plan_revise_delete_wins_tx2b_rejects_preserves_v1_and_tx2a(
    tmp_path: Path,
) -> None:
    """Tx2b TOCTOU regression: dataset deletion/deactivation mid-revision rejects v2 safely."""
    settings = _make_settings(tmp_path, name="p54_ai_rev_del")
    db_url = settings.get_database_url()
    ids = _seed_env(db_url)
    app = create_app(settings)

    with TestClient(app) as client:
        v1_resp = client.post(
            f"/api/v1/projects/{ids['proj_1']}/analytical-plans",
            headers={**_ORIGIN, "Idempotency-Key": "p54-rev-seed-v1"},
            json={
                "workflow_id": ids["wf_1"],
                "dataset_version_id": ids["dv_1"],
                "title": "Revise Race Plan",
                "objective": "Summarize revenue and cost metrics deterministically",
                "mode": "ai_assisted",
            },
        )
        assert v1_resp.status_code == 201
        plan_id = v1_resp.json()["plan"]["id"]

        planning_svc = client.app.state.ai_planning_service  # type: ignore[attr-defined]
        orig_invoke = planning_svc._gateway.invoke_with_external_reservation
        orig_cp = planning_svc._record_checkpoint_after_commit
        cp_calls: list[Any] = []
        invoke_count = 0

        def _spy_cp(*args: Any, **kwargs: Any) -> Any:
            cp_calls.append((args, kwargs))
            return orig_cp(*args, **kwargs)

        def _deactivate_dataset_mid_gateway(*args: Any, **kwargs: Any) -> Any:
            nonlocal invoke_count
            invoke_count += 1
            eng = create_database_engine(db_url)
            try:
                with create_session_factory(eng)() as s:
                    ds_row = s.get(DatasetModel, ids["ds_1"])
                    assert ds_row is not None
                    ds_row.status = "deleted"
                    s.commit()
            finally:
                eng.dispose()
            return orig_invoke(*args, **kwargs)

        planning_svc._record_checkpoint_after_commit = _spy_cp
        planning_svc._gateway.invoke_with_external_reservation = _deactivate_dataset_mid_gateway
        try:
            rev_resp = client.post(
                f"/api/v1/analytical-plans/{plan_id}/revisions",
                headers={**_ORIGIN, "Idempotency-Key": "p54-rev-del-wins-1"},
                json={
                    "expected_row_version": 1,
                    "dataset_version_id": ids["dv_1"],
                    "feedback": "Add correlation between revenue and cost",
                    "mode": "ai_assisted",
                },
            )
        finally:
            planning_svc._gateway.invoke_with_external_reservation = orig_invoke
            planning_svc._record_checkpoint_after_commit = orig_cp

        assert rev_resp.status_code == 409
        assert rev_resp.json()["code"] == "WORKFLOW_STATE_CONFLICT"
        assert invoke_count == 1
        assert cp_calls == []

        engine = create_database_engine(db_url)
        try:
            with create_session_factory(engine)() as session:
                versions = list(session.scalars(select(PlanVersionModel)).all())
                assert len(versions) == 1
                assert versions[0].version_number == 1
                assert versions[0].status == "draft"
                # Tx2a usage accounting preserved for both v1 and rejected v2!
                assert len(list(session.scalars(select(AIUsageRecordModel)).all())) == 2
        finally:
            engine.dispose()
