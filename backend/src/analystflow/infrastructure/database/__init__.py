"""Database persistence infrastructure for AnalystFlow AI."""

from analystflow.infrastructure.database.base import NAMING_CONVENTION, Base, metadata_obj
from analystflow.infrastructure.database.engine import (
    DatabasePragmaStatus,
    create_database_engine,
    describe_database_target_redacted,
    is_postgresql_url,
    parse_and_validate_database_url,
    sanitize_database_url,
    verify_engine_connection,
)
from analystflow.infrastructure.database.migrations import (
    DatabaseReadinessResult,
    DatabaseReadinessState,
    build_alembic_config,
    check_database_readiness,
    downgrade_database,
    get_applied_revision,
    get_expected_head_revision,
    stamp_database,
    upgrade_database,
)
from analystflow.infrastructure.database.runtime import (
    RuntimePathError,
    SqliteFileInspection,
    check_minimum_free_disk,
    ensure_safe_runtime_path,
    extract_sqlite_file_path,
    initialize_local_database_runtime,
    inspect_existing_sqlite_file,
    reject_repo_runtime_path,
)
from analystflow.infrastructure.database.session import (
    create_session_factory,
    get_db_session,
    immediate_write_session_scope,
    session_scope,
)

__all__ = [
    "NAMING_CONVENTION",
    "Base",
    "DatabasePragmaStatus",
    "DatabaseReadinessResult",
    "DatabaseReadinessState",
    "RuntimePathError",
    "SqliteFileInspection",
    "build_alembic_config",
    "check_database_readiness",
    "check_minimum_free_disk",
    "create_database_engine",
    "create_session_factory",
    "describe_database_target_redacted",
    "downgrade_database",
    "ensure_safe_runtime_path",
    "extract_sqlite_file_path",
    "get_applied_revision",
    "get_db_session",
    "get_expected_head_revision",
    "immediate_write_session_scope",
    "initialize_local_database_runtime",
    "inspect_existing_sqlite_file",
    "is_postgresql_url",
    "metadata_obj",
    "parse_and_validate_database_url",
    "reject_repo_runtime_path",
    "sanitize_database_url",
    "session_scope",
    "stamp_database",
    "upgrade_database",
    "verify_engine_connection",
]
