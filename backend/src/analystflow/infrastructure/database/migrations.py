"""Alembic migration configuration, revision inspection, and readiness checks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from analystflow.infrastructure.database.engine import (
    create_database_engine,
    parse_and_validate_database_url,
)
from analystflow.infrastructure.database.runtime import extract_sqlite_file_path

DatabaseReadinessState = Literal[
    "ready",
    "migration_required",
    "unavailable",
    "not_initialized",
    "error",
]


@dataclass(frozen=True, slots=True)
class DatabaseReadinessResult:
    """Sanitized outcome of live DB connectivity, PRAGMA, and Alembic revision verification."""

    status: DatabaseReadinessState
    connected: bool
    foreign_keys_enabled: bool | None
    applied_revision: str | None
    expected_revision: str | None
    migration_current: bool
    error_category: str | None = None


def get_backend_root() -> Path:
    """Return `backend/` deterministically regardless of current working directory."""
    return Path(__file__).resolve().parents[4]


def build_alembic_config(
    database_url: str | None = None,
    *,
    skip_logging_config: bool = True,
    allow_test_db_path: bool = False,
) -> Config:
    """Construct an Alembic Config bound to `backend/alembic.ini` and `backend/alembic`."""
    backend_root = get_backend_root()
    ini_path = backend_root / "alembic.ini"
    script_location = backend_root / "alembic"

    config = Config(str(ini_path))
    config.set_main_option("script_location", str(script_location))
    config.attributes["skip_logging_config"] = skip_logging_config
    config.attributes["_allow_test_db_path"] = allow_test_db_path
    if database_url is not None:
        validated = parse_and_validate_database_url(database_url)
        config.attributes["database_url"] = validated.render_as_string(hide_password=False)
    return config


def get_expected_head_revision(alembic_config: Config | None = None) -> str:
    """Return the single expected Alembic head revision from committed migration scripts."""
    cfg = alembic_config or build_alembic_config()
    script_dir = ScriptDirectory.from_config(cfg)
    heads = script_dir.get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"Expected exactly 1 Alembic head revision, found {len(heads)}.")
    return heads[0]


def get_applied_revision(engine: Engine) -> str | None:
    """Read the currently applied Alembic revision from an open database engine."""
    with engine.connect() as conn:
        context = MigrationContext.configure(conn)
        return context.get_current_revision()


def upgrade_database(
    database_url: str, revision: str = "head", *, allow_test_db_path: bool = True
) -> None:
    """Run controlled Alembic upgrade against a validated database URL."""
    cfg = build_alembic_config(
        database_url=database_url,
        skip_logging_config=True,
        allow_test_db_path=allow_test_db_path,
    )
    command.upgrade(cfg, revision)


def downgrade_database(
    database_url: str, revision: str = "base", *, allow_test_db_path: bool = True
) -> None:
    """Run controlled Alembic downgrade against an explicit disposable test database URL."""
    cfg = build_alembic_config(
        database_url=database_url,
        skip_logging_config=True,
        allow_test_db_path=allow_test_db_path,
    )
    command.downgrade(cfg, revision)


def stamp_database(database_url: str, revision: str, *, allow_test_db_path: bool = True) -> None:
    """Stamp an Alembic revision strictly for test verification scenarios."""
    cfg = build_alembic_config(
        database_url=database_url,
        skip_logging_config=True,
        allow_test_db_path=allow_test_db_path,
    )
    command.stamp(cfg, revision)


def check_database_readiness(
    engine: Engine,
    *,
    expected_revision: str | None = None,
) -> DatabaseReadinessResult:
    """Verify live DB connection, SQLite foreign keys, and expected Alembic schema revision."""
    target_rev = expected_revision or get_expected_head_revision()
    sqlite_file = extract_sqlite_file_path(engine.url)
    if sqlite_file is not None and not sqlite_file.exists():
        # Avoid silently creating a blank 0-byte SQLite file during health probing.
        return DatabaseReadinessResult(
            status="unavailable",
            connected=False,
            foreign_keys_enabled=None,
            applied_revision=None,
            expected_revision=target_rev,
            migration_current=False,
            error_category="DatabaseFileMissing",
        )

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1")).scalar_one()
            fk_enabled: bool | None = None
            if engine.dialect.name == "sqlite":
                fk_val = int(conn.execute(text("PRAGMA foreign_keys")).scalar_one())
                fk_enabled = fk_val == 1
            migration_ctx = MigrationContext.configure(conn)
            applied_rev = migration_ctx.get_current_revision()
    except (SQLAlchemyError, OSError) as exc:
        return DatabaseReadinessResult(
            status="unavailable",
            connected=False,
            foreign_keys_enabled=None,
            applied_revision=None,
            expected_revision=target_rev,
            migration_current=False,
            error_category=type(exc).__name__,
        )

    if engine.dialect.name == "sqlite" and fk_enabled is False:
        return DatabaseReadinessResult(
            status="error",
            connected=True,
            foreign_keys_enabled=False,
            applied_revision=applied_rev,
            expected_revision=target_rev,
            migration_current=(applied_rev == target_rev),
            error_category="ForeignKeysDisabled",
        )

    if applied_rev != target_rev:
        return DatabaseReadinessResult(
            status="migration_required",
            connected=True,
            foreign_keys_enabled=fk_enabled,
            applied_revision=applied_rev,
            expected_revision=target_rev,
            migration_current=False,
            error_category=None,
        )

    return DatabaseReadinessResult(
        status="ready",
        connected=True,
        foreign_keys_enabled=fk_enabled,
        applied_revision=applied_rev,
        expected_revision=target_rev,
        migration_current=True,
        error_category=None,
    )


def verify_migration_engine(database_url: str) -> Engine:
    """Construct and return a validated Engine for Alembic online migrations."""
    return create_database_engine(database_url)
