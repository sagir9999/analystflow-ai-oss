"""Phase 4.3 Alembic 0004 storage metadata migration and constraint integrity tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from analystflow.infrastructure.database import (
    Base,
    create_database_engine,
    downgrade_database,
    get_applied_revision,
    upgrade_database,
)

pytestmark = [pytest.mark.integration, pytest.mark.migration, pytest.mark.regression]


def test_storage_metadata_migration_0004_upgrade_constraints_and_downgrade(
    tmp_path: Path,
) -> None:
    """Verify 0003 -> 0004 preserves data, enforces FKs/checks, matches ORM, and downgrades."""
    db_file = tmp_path / "AnalystFlowAI" / "database" / "storage_mig.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    upgrade_database(db_url, "0003_workspace_project_foundation")
    now_iso = datetime.now(UTC).isoformat()
    uid = str(uuid.uuid4())
    wid = str(uuid.uuid4())
    pid = str(uuid.uuid4())

    engine = create_database_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, status, display_name, email, row_version, "
                    "created_at, updated_at) VALUES (:id, 'active', 'Storage Owner', NULL, 1, "
                    ":ts, :ts)"
                ),
                {"id": uid, "ts": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO workspaces (id, owner_user_id, name, status, row_version, "
                    "created_at, updated_at) VALUES (:id, :uid, 'WS', 'active', 1, :ts, :ts)"
                ),
                {"id": wid, "uid": uid, "ts": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO projects (id, workspace_id, name, business_objective, "
                    "description, domain, status, row_version, created_at, updated_at) "
                    "VALUES (:id, :wid, 'Proj', 'Test', NULL, 'general', 'draft', 1, :ts, :ts)"
                ),
                {"id": pid, "wid": wid, "ts": now_iso},
            )
    finally:
        engine.dispose()

    upgrade_database(db_url, "0004_storage_metadata_foundation")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0004_storage_metadata_foundation"
        with engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert {
                "artifacts",
                "datasets",
                "worksheet_selections",
                "dataset_versions",
                "creation_intents",
                "artifact_references",
            }.issubset(tables)
            later_tables = {
                "jobs",
                "job_attempts",
                "dataset_profiles",
                "workflows",
                "approval_policy_versions",
                "transformation_proposals",
                "approval_requests",
                "approval_decisions",
                "approval_invalidations",
                "transformation_executions",
                "idempotency_records",
                "audit_events",
                "analytical_plans",
                "plan_versions",
                "plan_steps",
                "tool_executions",
                "analytical_results",
                "validation_reports",
                "validation_checks",
                "budgets",
                "ai_usage_records",
                "conversations",
                "messages",
                "workflow_steps",
                "objective_versions",
            }
            mig_ctx = MigrationContext.configure(
                conn,
                opts={
                    "include_object": (
                        lambda obj, name, _type, _reflected, _compare_to: (
                            name not in later_tables
                            and getattr(getattr(obj, "table", None), "name", None)
                            not in later_tables
                        )
                    )
                },
            )
            assert compare_metadata(mig_ctx, Base.metadata) == []
            preserved_proj = conn.execute(
                text("SELECT name FROM projects WHERE id = :pid"), {"pid": pid}
            ).scalar_one()
            assert preserved_proj == "Proj"

        # DB check constraint: AVAILABLE artifact without available_at fails even via raw SQL.
        aid = str(uuid.uuid4())
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO artifacts (id, workspace_id, project_id, created_by_user_id, "
                    "storage_key, category, display_filename, content_type, size_bytes, sha256, "
                    "lifecycle_state, created_at, available_at) VALUES (:id, :wid, :pid, :uid, "
                    ":key, 'chart_artifact', NULL, NULL, 10, :sha, 'available', :ts, NULL)"
                ),
                {
                    "id": aid,
                    "wid": wid,
                    "pid": pid,
                    "uid": uid,
                    "key": f"workspaces/{wid}/projects/{pid}/artifacts/charts/{aid}",
                    "sha": "a" * 64,
                    "ts": now_iso,
                },
            )

        # Foreign-key integrity: unknown project_id rejected.
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO creation_intents (id, workspace_id, project_id, actor_user_id, "
                    "target_storage_key, category, staging_id, reserved_bytes, actual_bytes, "
                    "expected_sha256, actual_sha256, pool, state, lease_expires_at, error_code, "
                    "created_at, updated_at) VALUES (:id, :wid, :bad_pid, :uid, :key, "
                    "'chart_artifact', NULL, 10, NULL, NULL, NULL, 'permanent', 'reserved', "
                    ":ts, NULL, :ts, :ts)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "wid": wid,
                    "bad_pid": str(uuid.uuid4()),
                    "uid": uid,
                    "key": f"workspaces/{wid}/projects/{pid}/artifacts/charts/{uuid.uuid4()}",
                    "ts": now_iso,
                },
            )
    finally:
        engine.dispose()

    downgrade_database(db_url, "0003_workspace_project_foundation")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0003_workspace_project_foundation"
        with engine.connect() as conn:
            remaining = set(inspect(conn).get_table_names())
            assert "artifacts" not in remaining
            assert "dataset_versions" not in remaining
            assert (
                conn.execute(
                    text("SELECT name FROM projects WHERE id = :pid"), {"pid": pid}
                ).scalar_one()
                == "Proj"
            )
    finally:
        engine.dispose()
