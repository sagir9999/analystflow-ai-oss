"""Alembic migration environment resolving configuration safely via application settings."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context

from analystflow.core.config import Settings, load_settings
from analystflow.infrastructure.database.base import Base
from analystflow.infrastructure.database.engine import (
    create_database_engine,
    parse_and_validate_database_url,
)
from analystflow.infrastructure.database.runtime import initialize_local_database_runtime
from analystflow.repositories import ai_models as _ai_models  # noqa: F401
from analystflow.repositories import analytical_models as _analytical_models  # noqa: F401
from analystflow.repositories import identity_models as _identity_models  # noqa: F401
from analystflow.repositories import preprocessing_models as _preprocessing_models  # noqa: F401
from analystflow.repositories import profiling_models as _profiling_models  # noqa: F401
from analystflow.repositories import storage_models as _storage_models  # noqa: F401
from analystflow.repositories import (  # noqa: F401
    workspace_project_models as _workspace_project_models,
)

config = context.config

if config.config_file_name is not None and not config.attributes.get("skip_logging_config", False):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _resolve_database_url() -> tuple[str, Settings]:
    """Resolve DB URL from programmatic attributes, `-x db_url=...`, or `load_settings()`."""
    settings = load_settings()
    attr_url = config.attributes.get("database_url")
    x_args = context.get_x_argument(as_dictionary=True)
    x_url = x_args.get("db_url")
    raw_url = str(attr_url or x_url or settings.get_database_url())
    parse_and_validate_database_url(raw_url)
    return raw_url, settings


def run_migrations_offline() -> None:
    """Run migrations without an active DBAPI connection using validated URL settings."""
    database_url, _ = _resolve_database_url()
    url_obj = parse_and_validate_database_url(database_url)
    is_sqlite = url_obj.drivername.lower().startswith("sqlite")

    context.configure(
        url=url_obj.render_as_string(hide_password=False),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=is_sqlite,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations inside an isolated transaction with foreign-key enforcement."""
    existing_connection = config.attributes.get("connection")
    if existing_connection is not None:
        is_sqlite = existing_connection.dialect.name == "sqlite"
        context.configure(
            connection=existing_connection,
            target_metadata=target_metadata,
            render_as_batch=is_sqlite,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    database_url, settings = _resolve_database_url()
    allow_test_db_path = bool(config.attributes.get("_allow_test_db_path", False))
    initialize_local_database_runtime(
        database_url,
        runtime_root=settings.resolved_runtime_root,
        min_free_disk_gb=settings.min_free_disk_guard_gb,
        allow_outside_runtime_root=allow_test_db_path,
    )
    connectable = create_database_engine(database_url)
    try:
        with connectable.connect() as connection:
            is_sqlite = connection.dialect.name == "sqlite"
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=is_sqlite,
                compare_type=True,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
