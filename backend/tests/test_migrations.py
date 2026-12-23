"""Automated Alembic migration tests for disposable SQLite DBs (DB-MIG-01 SQLite scope)."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError

from analystflow.core.config import get_repo_root
from analystflow.infrastructure.database import (
    Base,
    RuntimePathError,
    build_alembic_config,
    check_database_readiness,
    create_database_engine,
    downgrade_database,
    get_applied_revision,
    get_expected_head_revision,
    upgrade_database,
)

pytestmark = [pytest.mark.integration, pytest.mark.migration, pytest.mark.regression]


def test_alembic_upgrade_idempotency_downgrade_and_reupgrade_sqlite(tmp_path: Path) -> None:
    """Verify Alembic upgrade, revision check, repeatability, downgrade, and ORM parity."""
    db_file = tmp_path / "AnalystFlowAI" / "database" / "mig_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    expected_head = get_expected_head_revision()
    assert expected_head == "0009_ai_usage_budget_conversation_foundation"

    # Seed pre-existing identity data at revision 0002 to verify preservation across 0002 -> 0003.
    upgrade_database(db_url, "0002_identity_foundation")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0002_identity_foundation"
        assert check_database_readiness(engine).status == "migration_required"
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, status, display_name, email, row_version, "
                    "created_at, updated_at) VALUES ('00000000-0000-0000-0000-000000000099', "
                    "'active', 'Seed User', NULL, 1, '2026-12-08T10:00:00+00:00', "
                    "'2026-12-08T10:00:00+00:00')"
                )
            )
    finally:
        engine.dispose()

    # Upgrade to head creates workspaces & projects cleanly while preserving users rows.
    upgrade_database(db_url)
    assert db_file.exists()

    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == expected_head
        readiness = check_database_readiness(engine, expected_revision=expected_head)
        assert readiness.status == "ready"
        assert readiness.connected is True
        assert readiness.foreign_keys_enabled is True
        assert readiness.migration_current is True

        with engine.connect() as conn:
            table_names = set(inspect(conn).get_table_names())
            assert {
                "alembic_version",
                "users",
                "user_identities",
                "workspaces",
                "projects",
                "artifacts",
                "datasets",
                "worksheet_selections",
                "dataset_versions",
                "creation_intents",
                "artifact_references",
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
            }.issubset(table_names)
            preserved = conn.execute(
                text(
                    "SELECT display_name FROM users "
                    "WHERE id = '00000000-0000-0000-0000-000000000099'"
                )
            ).scalar_one()
            assert preserved == "Seed User"
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
            assert diff == []
    finally:
        engine.dispose()

    # Repeated upgrade to head succeeds idempotently without duplicate effects.
    upgrade_database(db_url)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == expected_head
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        assert rows == [expected_head]
    finally:
        engine.dispose()

    # Controlled downgrade 0006 -> 0005 -> 0004 -> 0003 -> 0002 -> 0001 -> base.
    downgrade_database(db_url, "0005_dataset_profiling_foundation")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0005_dataset_profiling_foundation"
        with engine.connect() as conn:
            names = set(inspect(conn).get_table_names())
            assert "workflows" not in names
            assert "transformation_proposals" not in names
            assert "approval_requests" not in names
            assert "audit_events" not in names
            assert "idempotency_records" not in names
            assert {"jobs", "job_attempts", "dataset_profiles"}.issubset(names)
    finally:
        engine.dispose()

    downgrade_database(db_url, "0004_storage_metadata_foundation")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0004_storage_metadata_foundation"
        with engine.connect() as conn:
            names = set(inspect(conn).get_table_names())
            assert "dataset_profiles" not in names
            assert "jobs" not in names
            assert {"artifacts", "datasets", "dataset_versions"}.issubset(names)
    finally:
        engine.dispose()

    downgrade_database(db_url, "0003_workspace_project_foundation")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0003_workspace_project_foundation"
        with engine.connect() as conn:
            names = set(inspect(conn).get_table_names())
            assert "artifacts" not in names
            assert "creation_intents" not in names
            assert {"users", "user_identities", "workspaces", "projects"}.issubset(names)
    finally:
        engine.dispose()

    downgrade_database(db_url, "0002_identity_foundation")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0002_identity_foundation"
        with engine.connect() as conn:
            names = set(inspect(conn).get_table_names())
            assert "workspaces" not in names
            assert "projects" not in names
            assert {"users", "user_identities"}.issubset(names)
    finally:
        engine.dispose()

    downgrade_database(db_url, "0001_initial_schema")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == "0001_initial_schema"
        with engine.connect() as conn:
            assert "users" not in inspect(conn).get_table_names()
            assert "user_identities" not in inspect(conn).get_table_names()
    finally:
        engine.dispose()

    downgrade_database(db_url, "base")
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) is None
        after_downgrade = check_database_readiness(engine, expected_revision=expected_head)
        assert after_downgrade.status == "migration_required"
        assert after_downgrade.migration_current is False
    finally:
        engine.dispose()

    # Re-upgrade cleanly from empty DB directly to 0003 head.
    upgrade_database(db_url)
    engine = create_database_engine(db_url)
    try:
        assert get_applied_revision(engine) == expected_head
        assert check_database_readiness(engine).status == "ready"
        with engine.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
    finally:
        engine.dispose()


def test_alembic_offline_sql_generation_and_repo_path_rejection(tmp_path: Path) -> None:
    """Verify offline SQL mode uses configured URL and unsafe repo paths fail cleanly."""
    disposable_db = tmp_path / "offline.db"
    sql_buffer = io.StringIO()
    cfg = build_alembic_config(database_url=f"sqlite:///{disposable_db.as_posix()}")
    cfg.output_buffer = sql_buffer  # type: ignore[attr-defined]
    command.upgrade(cfg, "head", sql=True)
    rendered_sql = sql_buffer.getvalue()
    assert "alembic_version" in rendered_sql
    assert "0001_initial_schema" in rendered_sql

    repo_db = get_repo_root() / "forbidden_in_repo.db"
    with pytest.raises(RuntimePathError, match="outside the source-code repository"):
        upgrade_database(f"sqlite:///{repo_db.as_posix()}")
    assert not repo_db.exists()


def test_migration_fails_safely_on_corrupt_target_without_mutating_file(tmp_path: Path) -> None:
    """Verify migration refuses to run against an existing corrupt non-SQLite file."""
    corrupt_file = tmp_path / "corrupt_target.db"
    original_bytes = b"corrupt non sqlite payload"
    corrupt_file.write_bytes(original_bytes)

    with pytest.raises(RuntimePathError, match="not a valid SQLite 3"):
        upgrade_database(f"sqlite:///{corrupt_file.as_posix()}")

    assert corrupt_file.read_bytes() == original_bytes


def test_migration_and_readiness_failure_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify multi-head rejection, CLI path bypass blocking, DB/FS errors, and disabled FK."""

    class _TwoHeadScripts:
        def get_heads(self) -> list[str]:
            return ["head_a", "head_b"]

    monkeypatch.setattr(
        "analystflow.infrastructure.database.migrations.ScriptDirectory.from_config",
        lambda _cfg: _TwoHeadScripts(),
    )
    with pytest.raises(RuntimeError, match="Expected exactly 1 Alembic head revision"):
        get_expected_head_revision()
    monkeypatch.undo()

    # Non-test Alembic config (simulating CLI -x db_url=...) stays inside runtime root.
    outside_cli_db = tmp_path / "outside_cli" / "bypass.db"
    strict_cfg = build_alembic_config(
        database_url=f"sqlite:///{outside_cli_db.as_posix()}",
        allow_test_db_path=False,
    )
    with pytest.raises(RuntimePathError, match="configured runtime root"):
        command.upgrade(strict_cfg, "head")
    assert not outside_cli_db.exists()

    # Create migrated DB for connection/filesystem/FK error checks.
    db_file = tmp_path / "fail_modes.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    upgrade_database(db_url)
    expected_head = get_expected_head_revision()

    engine = create_database_engine(db_url)
    try:
        # Disabled foreign keys reported as error state cleanly.
        with engine.connect() as conn:
            conn.execute(text("PRAGMA foreign_keys = OFF"))

            # Simulate readiness check on a connection with foreign keys disabled.
            class _NoFkEngine:
                url = engine.url
                dialect = engine.dialect

                def connect(self) -> object:
                    class _Ctx:
                        def __enter__(self) -> object:
                            return conn

                        def __exit__(self, *_args: object) -> None:
                            return None

                    return _Ctx()

            fk_disabled = check_database_readiness(
                _NoFkEngine(),  # type: ignore[arg-type]
                expected_revision=expected_head,
            )
            assert fk_disabled.status == "error"
            assert fk_disabled.error_category == "ForeignKeysDisabled"

        # SQLAlchemy OperationalError and filesystem OSError map to sanitized unavailable state.
        class _FailingConnEngine:
            url = engine.url
            dialect = engine.dialect

            def __init__(self, exc: Exception) -> None:
                self._exc = exc

            def connect(self) -> object:
                raise self._exc

        sql_err = check_database_readiness(
            _FailingConnEngine(OperationalError("SELECT 1", {}, Exception("disk I/O failed"))),  # type: ignore[arg-type]
            expected_revision=expected_head,
        )
        assert sql_err.status == "unavailable"
        assert sql_err.connected is False
        assert sql_err.error_category == "OperationalError"

        os_err = check_database_readiness(
            _FailingConnEngine(OSError("permission denied")),  # type: ignore[arg-type]
            expected_revision=expected_head,
        )
        assert os_err.status == "unavailable"
        assert os_err.connected is False
        assert os_err.error_category == "OSError"
    finally:
        engine.dispose()
