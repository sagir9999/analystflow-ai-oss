"""Typed centralized configuration for the AnalystFlow AI backend."""

from __future__ import annotations

import os
import re
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_serializer, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

AppEnvironment = Literal["development", "test", "staging", "production"]
AuthMode = Literal["development_loopback", "oidc_bff"]
AIProvider = Literal["mock", "openai"]
StorageAdapter = Literal["local_filesystem", "object_storage"]

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
SUPPORTED_SQLITE_DRIVERS = frozenset({"sqlite", "sqlite+pysqlite"})
DEFERRED_POSTGRES_DRIVERS = frozenset(
    {
        "postgresql",
        "postgresql+psycopg",
        "postgresql+psycopg2",
        "postgresql+asyncpg",
    }
)
UNINSTALLED_ASYNC_SQLITE_DRIVERS = frozenset({"sqlite+aiosqlite"})
_ORIGIN_PATTERN = re.compile(r"^https?://[A-Za-z0-9.-]+(?::\d{1,5})?$")


def _default_local_appdata() -> str:
    """Resolve Windows LOCALAPPDATA or a portable user data fallback without creating dirs."""
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        return local_appdata
    return str(Path.home() / ".local" / "share")


def expand_runtime_placeholders(raw_value: str) -> str:
    """Expand ${LOCALAPPDATA} and %LOCALAPPDATA% safely without relying on shell expansion."""
    base = _default_local_appdata()
    expanded = raw_value.replace("${LOCALAPPDATA}", base).replace("%LOCALAPPDATA%", base)
    return expanded


def get_repo_root() -> Path:
    """Return the repository root deterministically regardless of current working directory."""
    return Path(__file__).resolve().parents[4]


def extract_sqlite_file_path(url: URL) -> Path | None:
    """Return filesystem Path for file-backed SQLite URL, or None for `:memory:`."""
    db_name = url.database
    if not db_name or db_name == ":memory:":
        return None
    if db_name.startswith("/") and len(db_name) >= 3 and db_name[2] == ":":
        db_name = db_name.lstrip("/")
    return Path(db_name)


def parse_and_validate_database_url(database_url: str) -> URL:
    """Validate database URL syntax, dialect support, and SQLite path safety."""
    raw = database_url.strip()
    if not raw:
        raise ValueError("database_url must not be empty.")

    try:
        url = make_url(raw)
    except (ArgumentError, ValueError) as exc:
        raise ValueError("database_url is malformed or could not be parsed.") from exc

    driver = url.drivername.lower()
    if driver in UNINSTALLED_ASYNC_SQLITE_DRIVERS:
        raise ValueError(
            "Async driver 'sqlite+aiosqlite' is not installed in the locked environment; "
            "use synchronous 'sqlite:///' instead."
        )

    if driver in SUPPORTED_SQLITE_DRIVERS:
        if not url.database:
            raise ValueError(
                "SQLite database_url must specify an explicit ':memory:' or absolute file path."
            )
        file_path = extract_sqlite_file_path(url)
        if file_path is not None:
            if ".." in file_path.parts:
                raise ValueError("SQLite database_url must not contain '..' traversal segments.")
            if not file_path.is_absolute():
                raise ValueError("File-backed SQLite database_url must use an absolute path.")
        return url

    if driver in DEFERRED_POSTGRES_DRIVERS:
        return url

    raise ValueError(f"Unsupported database dialect/driver: {driver!r}.")


def is_postgresql_url(database_url: str) -> bool:
    """Return True when a validated database URL targets PostgreSQL."""
    driver = parse_and_validate_database_url(database_url).drivername.lower()
    return driver in DEFERRED_POSTGRES_DRIVERS


def describe_database_target_redacted(database_url: str) -> str:
    """Return a credential-free, host-path-free database summary for logs/readiness."""
    try:
        url = make_url(database_url.strip())
    except (ArgumentError, ValueError):
        return "<invalid_database_url>"

    driver = url.drivername.lower()
    if driver in SUPPORTED_SQLITE_DRIVERS | UNINSTALLED_ASYNC_SQLITE_DRIVERS:
        if url.database == ":memory:":
            return f"{driver}:///:memory:"
        return f"{driver}://<local_file>"
    if driver in DEFERRED_POSTGRES_DRIVERS:
        return f"{driver}://<redacted_host>"
    return f"{driver}://<redacted>"


class Settings(BaseSettings):
    """Centralized application settings preserving approved `.env.example` variable names.

    Note: Validating limits and quotas here establishes configuration integrity only;
    runtime resource enforcement is implemented in subsequent backend/worker phases.
    """

    model_config = SettingsConfigDict(
        env_file=None,
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application Environment & Endpoints ---
    app_env: AppEnvironment = "development"
    app_name: str = "AnalystFlow AI"
    app_version: str = "0.1.0"
    backend_host: str = "127.0.0.1"
    backend_port: int = Field(default=8000, ge=1, le=65535)
    frontend_url: str = "http://127.0.0.1:3000"
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # --- Local Runtime Storage Root ---
    local_runtime_root: str = "${LOCALAPPDATA}/AnalystFlowAI"
    storage_adapter: StorageAdapter = "local_filesystem"

    # --- Database & Checkpointer Configuration ---
    database_url: SecretStr = Field(
        default=SecretStr("sqlite:///${LOCALAPPDATA}/AnalystFlowAI/database/analystflow.db"),
    )
    database_busy_timeout_ms: int = Field(default=5000, gt=0)
    database_enable_wal: bool = True
    checkpoint_database_url: SecretStr = Field(
        default=SecretStr("${LOCALAPPDATA}/AnalystFlowAI/checkpoints/langgraph.db"),
    )

    # --- Authentication & Session Configuration ---
    auth_mode: AuthMode = "development_loopback"
    dev_auth_bypass: bool = True
    dev_user_id: str = "00000000-0000-0000-0000-000000000001"
    dev_workspace_id: str = "00000000-0000-0000-0000-000000000001"

    oidc_issuer_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: SecretStr | None = None
    oidc_audience: str = ""
    session_secret: SecretStr | None = None
    access_token_ttl_seconds: int = Field(default=600, gt=0)
    session_idle_timeout_seconds: int = Field(default=1800, gt=0)
    session_absolute_timeout_seconds: int = Field(default=43200, gt=0)

    # --- AI Provider & Expenditure Budgets ---
    ai_provider: AIProvider = "mock"
    ai_model: str = ""
    ai_api_key: SecretStr | None = None
    ai_monthly_dev_budget_usd: Decimal = Field(default=Decimal("10.00"), ge=Decimal("0"))
    ai_per_project_budget_usd: Decimal = Field(default=Decimal("0.25"), ge=Decimal("0"))
    ai_max_calls_per_workflow: int = Field(default=30, ge=0)
    ai_max_input_tokens_per_workflow: int = Field(default=150000, ge=0)
    ai_max_output_tokens_per_workflow: int = Field(default=30000, ge=0)

    # --- Dataset, Worker, Retry & Storage Limits (Proposed Configurable Defaults) ---
    max_upload_size_mb: int = Field(default=25, gt=0)
    max_dataset_rows: int = Field(default=100000, gt=0)
    max_dataset_columns: int = Field(default=100, gt=0)
    max_concurrent_analytical_jobs: int = Field(default=1, ge=1)
    worker_memory_budget_mib: int = Field(default=1024, ge=128)
    standard_operation_timeout_seconds: int = Field(default=120, gt=0)
    model_training_timeout_seconds: int = Field(default=300, gt=0)
    max_automatic_recoverable_retries: int = Field(default=2, ge=0)

    runtime_storage_soft_quota_gb: int = Field(default=4, gt=0)
    runtime_storage_hard_quota_gb: int = Field(default=5, gt=0)
    project_storage_quota_mb: int = Field(default=500, gt=0)
    temp_storage_budget_mb: int = Field(default=500, gt=0)
    min_free_disk_guard_gb: int = Field(default=10, ge=1)

    @field_validator("dev_user_id", "dev_workspace_id")
    @classmethod
    def _validate_dev_uuids(cls, value: str) -> str:
        try:
            parsed = uuid.UUID(value.strip())
        except ValueError as exc:
            raise ValueError("Development identity IDs must be valid UUID strings.") from exc
        return str(parsed)

    @field_validator("frontend_url")
    @classmethod
    def _validate_frontend_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not _ORIGIN_PATTERN.match(normalized):
            raise ValueError("frontend_url must be a valid http/https origin without path/wildcard")
        return normalized

    @field_validator("cors_allowed_origins")
    @classmethod
    def _validate_cors_origins(cls, origins: list[str]) -> list[str]:
        cleaned: list[str] = []
        for origin in origins:
            norm = origin.strip().rstrip("/")
            if norm == "*" or not _ORIGIN_PATTERN.match(norm):
                raise ValueError(
                    "cors_allowed_origins must contain explicit http/https origins; "
                    "wildcard '*' is forbidden"
                )
            if norm not in cleaned:
                cleaned.append(norm)
        return cleaned

    @field_validator("local_runtime_root")
    @classmethod
    def _expand_runtime_root(cls, value: str) -> str:
        return expand_runtime_placeholders(value)

    @field_validator("checkpoint_database_url", mode="before")
    @classmethod
    def _expand_checkpoint_url(cls, value: str | SecretStr) -> SecretStr:
        raw = value.get_secret_value() if isinstance(value, SecretStr) else str(value)
        return SecretStr(expand_runtime_placeholders(raw))

    @field_validator("database_url", mode="before")
    @classmethod
    def _validate_database_url(cls, value: str | SecretStr) -> SecretStr:
        raw = value.get_secret_value() if isinstance(value, SecretStr) else str(value)
        expanded = expand_runtime_placeholders(raw)
        parse_and_validate_database_url(expanded)
        return SecretStr(expanded)

    @field_serializer("database_url")
    def _serialize_database_url(self, value: SecretStr) -> str:
        return describe_database_target_redacted(value.get_secret_value())

    @field_serializer("checkpoint_database_url")
    def _serialize_checkpoint_url(self, _value: SecretStr) -> str:
        return "<redacted_checkpoint_path>"

    @model_validator(mode="after")
    def _validate_cross_field_relationships(self) -> Settings:
        if self.session_absolute_timeout_seconds < self.session_idle_timeout_seconds:
            raise ValueError(
                "session_absolute_timeout_seconds must be >= session_idle_timeout_seconds"
            )

        if self.model_training_timeout_seconds < self.standard_operation_timeout_seconds:
            raise ValueError(
                "model_training_timeout_seconds must be >= standard_operation_timeout_seconds"
            )

        if self.runtime_storage_soft_quota_gb > self.runtime_storage_hard_quota_gb:
            raise ValueError(
                "runtime_storage_soft_quota_gb must be <= runtime_storage_hard_quota_gb"
            )

        soft_quota_mb = self.runtime_storage_soft_quota_gb * 1024
        hard_quota_mb = self.runtime_storage_hard_quota_gb * 1024

        if self.temp_storage_budget_mb > soft_quota_mb:
            raise ValueError("temp_storage_budget_mb must not exceed runtime_storage_soft_quota_gb")

        if self.project_storage_quota_mb > hard_quota_mb:
            raise ValueError(
                "project_storage_quota_mb must not exceed runtime_storage_hard_quota_gb"
            )

        if self.ai_per_project_budget_usd > self.ai_monthly_dev_budget_usd:
            raise ValueError("ai_per_project_budget_usd must not exceed ai_monthly_dev_budget_usd")

        if self.app_env in ("staging", "production") and (
            self.auth_mode == "development_loopback" or self.dev_auth_bypass
        ):
            raise ValueError(
                "Development loopback auth and dev_auth_bypass are forbidden in staging/production"
            )

        if (
            self.auth_mode == "development_loopback" or self.dev_auth_bypass
        ) and self.backend_host.strip().lower() not in LOOPBACK_HOSTS:
            raise ValueError(
                "Development loopback auth may only bind to loopback hosts "
                "(127.0.0.1, localhost, ::1)"
            )

        return self

    def get_database_url(self) -> str:
        """Explicit accessor for internal DB engine/migration use only (never log or serialize)."""
        return expand_runtime_placeholders(self.database_url.get_secret_value())

    def validate_startup_policy(self) -> None:
        """Fail closed for unsupported hosted modes, live AI, or deferred DB drivers."""
        resolved_db_url = self.get_database_url()
        if self.app_env in ("staging", "production"):
            if not is_postgresql_url(resolved_db_url):
                raise RuntimeError(
                    "Startup blocked: local SQLite database_url is forbidden in staging/production."
                )
            raise RuntimeError(
                f"Startup blocked: app_env={self.app_env!r} is unsupported in Phase 3.5 until "
                "hosted OIDC, session revocation, and hosted DB connectivity are implemented."
            )
        if self.auth_mode != "development_loopback":
            raise RuntimeError(
                f"Startup blocked: auth_mode={self.auth_mode!r} is not implemented in Phase 3.5."
            )
        if self.ai_provider != "mock":
            raise RuntimeError(
                f"Startup blocked: ai_provider={self.ai_provider!r} is not permitted in Phase 3.5; "
                "only 'mock' is authorized."
            )
        if is_postgresql_url(resolved_db_url):
            raise RuntimeError(
                "Startup blocked: PostgreSQL driver installation and live connectivity are "
                "deferred beyond Phase 3.5."
            )

    @property
    def resolved_runtime_root(self) -> Path:
        """Return the resolved runtime root path without creating it on disk."""
        return Path(self.local_runtime_root)

    @property
    def openapi_enabled(self) -> bool:
        """Expose interactive OpenAPI docs only in local development/test modes."""
        return self.app_env in ("development", "test")

    def redacted_summary(self) -> dict[str, object]:
        """Return a safe non-secret summary suitable for diagnostics/startup logs."""
        return {
            "app_env": self.app_env,
            "app_name": self.app_name,
            "app_version": self.app_version,
            "backend_host": self.backend_host,
            "backend_port": self.backend_port,
            "auth_mode": self.auth_mode,
            "ai_provider": self.ai_provider,
            "storage_adapter": self.storage_adapter,
            "database_target": describe_database_target_redacted(self.get_database_url()),
            "database_busy_timeout_ms": self.database_busy_timeout_ms,
            "database_enable_wal": self.database_enable_wal,
            "max_upload_size_mb": self.max_upload_size_mb,
            "max_dataset_rows": self.max_dataset_rows,
            "max_dataset_columns": self.max_dataset_columns,
            "max_concurrent_analytical_jobs": self.max_concurrent_analytical_jobs,
            "worker_memory_budget_mib": self.worker_memory_budget_mib,
        }


def load_settings(env_file: Path | None = None) -> Settings:
    """Load settings deterministically from env vars and an optional explicit `.env` file.

    Never reads `.env.example` automatically and never assumes CWD equals repository root.
    """
    if env_file is not None:
        if env_file.name == ".env.example":
            raise ValueError("Refusing to load .env.example as an active runtime environment file")
        return Settings(_env_file=env_file)  # type: ignore[call-arg]
    return Settings()
