"""Automated unit and integration tests for SQLAlchemy base, engine, runtime, and sessions."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import ForeignKey, Integer, MetaData, String, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from analystflow.core.config import Settings
from analystflow.infrastructure.database import (
    NAMING_CONVENTION,
    Base,
    RuntimePathError,
    check_minimum_free_disk,
    create_database_engine,
    create_session_factory,
    ensure_safe_runtime_path,
    get_db_session,
    initialize_local_database_runtime,
    inspect_existing_sqlite_file,
    reject_repo_runtime_path,
    session_scope,
    verify_engine_connection,
)
from analystflow.main import create_app

pytestmark = [pytest.mark.integration]


def _create_synthetic_models() -> tuple[
    type[DeclarativeBase], type[DeclarativeBase], type[DeclarativeBase]
]:
    """Create isolated test-only ORM models without polluting production Base.metadata."""
    synthetic_metadata = MetaData(naming_convention=NAMING_CONVENTION)

    class TestBase(DeclarativeBase):
        metadata = synthetic_metadata

    class ParentItem(TestBase):
        __tablename__ = "test_parent_items"

        id: Mapped[int] = mapped_column(Integer, primary_key=True)
        name: Mapped[str] = mapped_column(String(64), unique=True)

    class ChildItem(TestBase):
        __tablename__ = "test_child_items"

        id: Mapped[int] = mapped_column(Integer, primary_key=True)
        parent_id: Mapped[int] = mapped_column(
            ForeignKey("test_parent_items.id", ondelete="RESTRICT"), nullable=False
        )

    return TestBase, ParentItem, ChildItem


def test_declarative_base_has_empty_domain_metadata_and_naming_conventions() -> None:
    """Verify Base uses approved naming conventions and excludes deferred domain tables."""
    assert set(Base.metadata.tables.keys()) <= {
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
    for key in ("ix", "uq", "ck", "fk", "pk"):
        assert key in Base.metadata.naming_convention

    test_base, _, _ = _create_synthetic_models()
    child_table = test_base.metadata.tables["test_child_items"]
    fk_names = [fk.name for fk in child_table.foreign_key_constraints]
    assert fk_names == ["fk_test_child_items_parent_id_test_parent_items"]


def test_sqlite_engine_enforces_foreign_keys_timeout_wal_and_clean_disposal(
    tmp_path: Path,
) -> None:
    """Verify PRAGMA foreign_keys, busy_timeout, WAL durability, and handle disposal."""
    db_file = tmp_path / "engine_check.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    engine = create_database_engine(db_url, busy_timeout_ms=4200, enable_wal=True)

    status = verify_engine_connection(engine)
    assert status.foreign_keys_enabled is True
    assert status.busy_timeout_ms == 4200
    assert status.journal_mode == "wal"
    # SYNCHRONOUS=FULL equals 2 in SQLite PRAGMA integer codes.
    assert status.synchronous == 2

    test_base, parent_cls, child_cls = _create_synthetic_models()
    test_base.metadata.create_all(engine)

    session_factory = create_session_factory(engine)
    with session_scope(session_factory) as session:
        parent = parent_cls(name="parent-a")  # type: ignore[call-arg]
        session.add(parent)

    # Inserting a child pointing to a missing parent MUST fail due to PRAGMA foreign_keys=ON.
    with pytest.raises(IntegrityError), session_scope(session_factory) as session:
        session.add(child_cls(parent_id=99999))  # type: ignore[call-arg]

    engine.dispose()
    # Clean disposal allows deleting/moving the SQLite file on Windows without locked handle errors.
    db_file.unlink()
    assert not db_file.exists()


def test_engine_rejects_deferred_postgres_and_invalid_timeouts() -> None:
    """Verify engine factory fails closed for PostgreSQL and invalid busy timeouts."""
    with pytest.raises(ValueError, match="busy_timeout_ms"):
        create_database_engine("sqlite:///:memory:", busy_timeout_ms=0)

    with pytest.raises(RuntimeError, match="PostgreSQL driver installation"):
        create_database_engine("postgresql+psycopg://user:pass@localhost:5432/db")


def test_session_scope_commit_rollback_and_database_isolation(tmp_path: Path) -> None:
    """Verify transaction commit, exception rollback, cleanup, and separate DB isolation."""
    db_a = tmp_path / "tenant_a.db"
    db_b = tmp_path / "tenant_b.db"
    engine_a = create_database_engine(f"sqlite:///{db_a.as_posix()}")
    engine_b = create_database_engine(f"sqlite:///{db_b.as_posix()}")

    try:
        test_base, parent_cls, _ = _create_synthetic_models()
        test_base.metadata.create_all(engine_a)
        test_base.metadata.create_all(engine_b)

        factory_a = create_session_factory(engine_a)
        factory_b = create_session_factory(engine_b)

        with session_scope(factory_a) as session_a:
            session_a.add(parent_cls(name="committed-row"))  # type: ignore[call-arg]

        with (
            pytest.raises(RuntimeError, match="force rollback"),
            session_scope(factory_a) as session_a,
        ):
            session_a.add(parent_cls(name="rolled-back-row"))  # type: ignore[call-arg]
            raise RuntimeError("force rollback")

        with session_scope(factory_a) as check_a:
            names_a = check_a.scalars(select(parent_cls.name)).all()  # type: ignore[attr-defined]
        with session_scope(factory_b) as check_b:
            names_b = check_b.scalars(select(parent_cls.name)).all()  # type: ignore[attr-defined]

        assert names_a == ["committed-row"]
        assert names_b == []
    finally:
        engine_a.dispose()
        engine_b.dispose()


def test_get_db_session_dependency_lifecycle_and_uninitialized_error(tmp_path: Path) -> None:
    """Verify `get_db_session` isolates sessions, rolls back on error, and fails cleanly."""
    app = create_app(
        Settings(
            app_env="test",
            database_url=SecretStr(f"sqlite:///{(tmp_path / 'dep.db').as_posix()}"),
        )
    )

    @app.get("/ok")
    def ok_route(session: Session = Depends(get_db_session)) -> dict[str, int]:  # noqa: B008
        val = int(session.execute(text("SELECT 42")).scalar_one())
        return {"value": val}

    @app.get("/err")
    def err_route(session: Session = Depends(get_db_session)) -> None:  # noqa: B008
        session.execute(text("SELECT 1"))
        raise RuntimeError("route failure")

    client = TestClient(app, raise_server_exceptions=False)
    uninit_resp = client.get("/ok")
    assert uninit_resp.status_code == 503

    engine = create_database_engine(f"sqlite:///{(tmp_path / 'dep.db').as_posix()}")
    try:
        app.state.session_factory = create_session_factory(engine)
        assert client.get("/ok").json() == {"value": 42}
        assert client.get("/err").status_code == 500
    finally:
        engine.dispose()


def test_runtime_directory_safety_checks_and_corrupt_file_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify repo path blocking, disk guard, symlink guard, and non-destructive inspection."""
    runtime_root = tmp_path / "AnalystFlowAI"
    db_file = runtime_root / "database" / "local.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    created = initialize_local_database_runtime(
        db_url, runtime_root=runtime_root, min_free_disk_gb=1
    )
    assert created == db_file.resolve()
    assert runtime_root.is_dir()
    assert (runtime_root / "database").is_dir()
    # Unrelated runtime subdirs (uploads, logs, backups, etc.) must NOT be created prematurely.
    assert {p.name for p in runtime_root.iterdir()} == {"database"}

    # Persistent paths outside runtime_root must be rejected unless explicitly test-authorized.
    outside_db = tmp_path / "outside_root" / "rogue.db"
    with pytest.raises(RuntimePathError, match="configured runtime root"):
        initialize_local_database_runtime(
            f"sqlite:///{outside_db.as_posix()}",
            runtime_root=runtime_root,
            min_free_disk_gb=1,
            allow_outside_runtime_root=False,
        )
    assert not outside_db.parent.exists()

    # Paths inside source repository must be rejected.
    with pytest.raises(RuntimePathError, match="outside the source-code repository"):
        reject_repo_runtime_path(Path.cwd())

    # Relative or traversal paths fail safety check.
    with pytest.raises(RuntimePathError, match="parent traversal"):
        ensure_safe_runtime_path(tmp_path / ".." / "escape.db")

    # Excessive free-disk guard raises RuntimePathError cleanly.
    with pytest.raises(RuntimePathError, match="Insufficient free disk"):
        check_minimum_free_disk(runtime_root, min_free_disk_gb=10_000_000)

    # Corrupt non-SQLite file must trigger error without modifying or deleting the file.
    corrupt_db = runtime_root / "database" / "corrupt.db"
    corrupt_bytes = b"not a sqlite database file"
    corrupt_db.write_bytes(corrupt_bytes)
    with pytest.raises(RuntimePathError, match="not a valid SQLite 3"):
        inspect_existing_sqlite_file(corrupt_db)
    assert corrupt_db.read_bytes() == corrupt_bytes

    # Symlink / junction check (create regular dir fallback when OS blocks symlinks).
    symlink_target = tmp_path / "symlink_dir"
    try:
        symlink_target.symlink_to(runtime_root, target_is_directory=True)
    except OSError:
        symlink_target.mkdir()
        monkeypatch.setattr(
            "analystflow.infrastructure.database.runtime._is_reparse_point",
            lambda p: p == symlink_target,
        )
    with pytest.raises(RuntimePathError, match="symlink or filesystem junction"):
        ensure_safe_runtime_path(symlink_target / "sub" / "app.db")
