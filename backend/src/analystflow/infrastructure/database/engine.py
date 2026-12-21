"""Controlled SQLAlchemy engine construction, URL validation, and SQLite PRAGMA enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url

from analystflow.core.config import (
    DEFERRED_POSTGRES_DRIVERS,
    SUPPORTED_SQLITE_DRIVERS,
    UNINSTALLED_ASYNC_SQLITE_DRIVERS,
    describe_database_target_redacted,
    extract_sqlite_file_path,
    is_postgresql_url,
    parse_and_validate_database_url,
)

__all__ = [
    "DEFERRED_POSTGRES_DRIVERS",
    "SUPPORTED_SQLITE_DRIVERS",
    "UNINSTALLED_ASYNC_SQLITE_DRIVERS",
    "DatabasePragmaStatus",
    "create_database_engine",
    "describe_database_target_redacted",
    "is_postgresql_url",
    "parse_and_validate_database_url",
    "sanitize_database_url",
    "verify_engine_connection",
]


@dataclass(frozen=True, slots=True)
class DatabasePragmaStatus:
    """Observed SQLite connection PRAGMA settings."""

    foreign_keys_enabled: bool
    busy_timeout_ms: int
    journal_mode: str
    synchronous: int


def sanitize_database_url(database_url: str) -> str:
    """Return SQLAlchemy's password-masked URL string for diagnostic tooling."""
    url = parse_and_validate_database_url(database_url)
    return url.render_as_string(hide_password=True)


def create_database_engine(
    database_url: str,
    *,
    busy_timeout_ms: int = 5000,
    enable_wal: bool = True,
    echo: bool = False,
) -> Engine:
    """Create a lightweight SQLAlchemy Engine configured for Phase 3.5 local SQLite."""
    if busy_timeout_ms <= 0:
        raise ValueError("busy_timeout_ms must be > 0.")

    url = parse_and_validate_database_url(database_url)
    driver = url.drivername.lower()
    if driver in DEFERRED_POSTGRES_DRIVERS:
        raise RuntimeError(
            "PostgreSQL driver installation and live connectivity are deferred beyond Phase 3.5."
        )

    sqlite_file = extract_sqlite_file_path(url)
    is_memory = sqlite_file is None

    engine_kwargs: dict[str, Any] = {
        "echo": echo,
        "future": True,
        "connect_args": {
            "timeout": busy_timeout_ms / 1000.0,
            "check_same_thread": False,
        },
    }
    if not is_memory:
        # Keep the local SQLite pool small; shutdown disposal closes open handles cleanly.
        engine_kwargs["pool_size"] = 2
        engine_kwargs["max_overflow"] = 2

    engine = create_engine(make_url(url.render_as_string(hide_password=False)), **engine_kwargs)
    validated_timeout_ms = int(busy_timeout_ms)

    @event.listens_for(engine, "connect")
    def _configure_sqlite_connection(dbapi_conn: Any, _connection_record: Any) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute(f"PRAGMA busy_timeout = {validated_timeout_ms}")
            if not is_memory and enable_wal:
                # WAL improves concurrent local reads while SYNCHRONOUS=FULL preserves durability.
                cursor.execute("PRAGMA journal_mode = WAL")
                cursor.execute("PRAGMA synchronous = FULL")
        finally:
            cursor.close()

    return engine


def verify_engine_connection(engine: Engine) -> DatabasePragmaStatus:
    """Execute a lightweight connectivity query and inspect enforced SQLite PRAGMAs."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1")).scalar_one()
        fk = int(conn.execute(text("PRAGMA foreign_keys")).scalar_one())
        timeout_ms = int(conn.execute(text("PRAGMA busy_timeout")).scalar_one())
        journal_mode = str(conn.execute(text("PRAGMA journal_mode")).scalar_one()).lower()
        synchronous = int(conn.execute(text("PRAGMA synchronous")).scalar_one())

    return DatabasePragmaStatus(
        foreign_keys_enabled=(fk == 1),
        busy_timeout_ms=timeout_ms,
        journal_mode=journal_mode,
        synchronous=synchronous,
    )
