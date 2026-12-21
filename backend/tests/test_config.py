"""Tests for centralized typed configuration and fail-closed startup policies."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from analystflow.core.config import (
    Settings,
    expand_runtime_placeholders,
    get_repo_root,
    load_settings,
)
from analystflow.core.logging import _redact_mapping
from analystflow.main import create_app

pytestmark = [pytest.mark.unit, pytest.mark.security]


def test_valid_default_development_settings() -> None:
    """Verify default configuration uses development, mock AI, loopback, and approved limits."""
    settings = Settings()
    assert settings.app_env == "development"
    assert settings.app_name == "AnalystFlow AI"
    assert settings.app_version == "0.1.0"
    assert settings.backend_host == "127.0.0.1"
    assert settings.backend_port == 8000
    assert settings.auth_mode == "development_loopback"
    assert settings.dev_auth_bypass is True
    assert settings.ai_provider == "mock"
    assert settings.ai_monthly_dev_budget_usd == Decimal("10.00")
    assert settings.ai_per_project_budget_usd == Decimal("0.25")
    assert settings.max_upload_size_mb == 25
    assert settings.max_dataset_rows == 100000
    assert settings.max_dataset_columns == 100
    assert settings.max_concurrent_analytical_jobs == 1
    assert settings.worker_memory_budget_mib == 1024
    assert settings.standard_operation_timeout_seconds == 120
    assert settings.model_training_timeout_seconds == 300
    assert settings.max_automatic_recoverable_retries == 2
    assert settings.runtime_storage_soft_quota_gb == 4
    assert settings.runtime_storage_hard_quota_gb == 5
    assert settings.project_storage_quota_mb == 500
    assert settings.temp_storage_budget_mb == 500
    assert settings.min_free_disk_guard_gb == 10
    assert settings.openapi_enabled is True


def test_environment_variable_overrides_and_cwd_independence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify env overrides apply deterministically regardless of working directory."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("BACKEND_PORT", "8123")
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "15")
    monkeypatch.setenv("AI_PER_PROJECT_BUDGET_USD", "0.15")

    settings = load_settings()
    assert settings.app_env == "test"
    assert settings.backend_port == 8123
    assert settings.max_upload_size_mb == 15
    assert settings.ai_per_project_budget_usd == Decimal("0.15")
    assert (get_repo_root() / ".env.example").is_file()


def test_refuses_loading_env_example_and_expands_localappdata_without_mkdir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify `.env.example` cannot be loaded and path expansion avoids disk writes."""
    with pytest.raises(ValueError, match=r"\.env\.example"):
        load_settings(env_file=Path(".env.example"))

    fake_local = tmp_path / "nonexistent_appdata"
    monkeypatch.setenv("LOCALAPPDATA", str(fake_local))
    expanded_dollar = expand_runtime_placeholders("${LOCALAPPDATA}/AnalystFlowAI")
    expanded_pct = expand_runtime_placeholders("%LOCALAPPDATA%/AnalystFlowAI")
    assert expanded_dollar == str(fake_local) + "/AnalystFlowAI"
    assert expanded_pct == expanded_dollar
    assert not fake_local.exists()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"app_env": "unknown_env"},
        {"backend_port": 0},
        {"backend_port": 70000},
        {"frontend_url": "ftp://invalid"},
        {"cors_allowed_origins": ["*"]},
        {"runtime_storage_soft_quota_gb": 6, "runtime_storage_hard_quota_gb": 5},
        {"temp_storage_budget_mb": 5000, "runtime_storage_soft_quota_gb": 4},
        {"project_storage_quota_mb": 6000, "runtime_storage_hard_quota_gb": 5},
        {
            "session_idle_timeout_seconds": 3600,
            "session_absolute_timeout_seconds": 1800,
        },
        {
            "standard_operation_timeout_seconds": 400,
            "model_training_timeout_seconds": 300,
        },
        {"ai_monthly_dev_budget_usd": Decimal("-1.00")},
        {"ai_per_project_budget_usd": Decimal("-0.01")},
        {
            "ai_monthly_dev_budget_usd": Decimal("1.00"),
            "ai_per_project_budget_usd": Decimal("2.00"),
        },
        {"standard_operation_timeout_seconds": 0},
        {"max_automatic_recoverable_retries": -1},
    ],
)
def test_invalid_configuration_values_rejected(kwargs: dict[str, object]) -> None:
    """Verify invalid fields, quota relations, budgets, timeouts, and retries fail validation."""
    with pytest.raises(ValidationError):
        Settings(**kwargs)  # type: ignore[arg-type]


def test_secrets_excluded_from_representations_and_logs() -> None:
    """Verify SecretStr values are masked in repr, str, summary, and logging redactor."""
    secret_val = "super-secret-value-12345"  # noqa: S105
    settings = Settings(
        oidc_client_secret=SecretStr(secret_val),
        session_secret=SecretStr(secret_val),
        ai_api_key=SecretStr(secret_val),
    )

    assert secret_val not in repr(settings)
    assert secret_val not in str(settings)
    summary_text = str(settings.redacted_summary())
    assert secret_val not in summary_text
    assert "ai_api_key" not in summary_text

    log_payload = {"event": "test", "ai_api_key": secret_val, "nested": {"token": secret_val}}
    redacted = _redact_mapping(log_payload)
    assert redacted["ai_api_key"] == "[REDACTED]"
    assert redacted["nested"]["token"] == "[REDACTED]"  # noqa: S105


def test_localappdata_fallback_runtime_root_and_oidc_blocked_in_dev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify fallback runtime path when LOCALAPPDATA is unset and OIDC rejection in Phase 3.3."""
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    settings = Settings(app_env="test")
    assert "AnalystFlowAI" in str(settings.resolved_runtime_root)

    oidc_dev = Settings(app_env="development", auth_mode="oidc_bff", dev_auth_bypass=False)
    with pytest.raises(RuntimeError, match="not implemented"):
        create_app(oidc_dev)

    staging_oidc = Settings(app_env="staging", auth_mode="oidc_bff", dev_auth_bypass=False)
    with pytest.raises(RuntimeError, match="Startup blocked"):
        create_app(staging_oidc)


def test_explicit_env_file_loading_precedence_and_secret_masking(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify explicit env file loading, env-var precedence, CWD independence, and masking."""
    env_file = tmp_path / "synthetic.env"
    other_dir = tmp_path / "other_cwd"
    other_dir.mkdir()
    synthetic_secret = "synthetic-dev-only-token-000"  # noqa: S105
    env_file.write_text(
        "\n".join(
            [
                "APP_ENV=development",
                "BACKEND_PORT=8222",
                "MAX_UPLOAD_SIZE_MB=20",
                f"SESSION_SECRET={synthetic_secret}",
            ]
        ),
        encoding="utf-8",
    )

    monkeypatch.chdir(other_dir)
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "12")
    loaded = load_settings(env_file=env_file)
    assert loaded.backend_port == 8222
    assert loaded.max_upload_size_mb == 12
    assert synthetic_secret not in repr(loaded)
    assert synthetic_secret not in str(loaded.redacted_summary())

    bad_env = tmp_path / "invalid.env"
    bad_env.write_text("APP_ENV=production\nDEV_AUTH_BYPASS=true\n", encoding="utf-8")
    with pytest.raises(ValidationError, match="forbidden in staging/production"):
        load_settings(env_file=bad_env)


def test_production_rejects_dev_auth_and_blocks_unsupported_startup() -> None:
    """Verify production rejects dev auth and fails closed at app creation."""
    with pytest.raises(ValidationError, match="forbidden in staging/production"):
        Settings(app_env="production", auth_mode="development_loopback", dev_auth_bypass=True)

    prod_oidc = Settings(
        app_env="production",
        auth_mode="oidc_bff",
        dev_auth_bypass=False,
    )
    assert prod_oidc.openapi_enabled is False
    with pytest.raises(RuntimeError, match="Startup blocked"):
        create_app(prod_oidc)


def test_non_loopback_dev_auth_and_live_ai_rejected() -> None:
    """Verify non-loopback dev identity binding and live AI providers fail closed."""
    with pytest.raises(ValidationError, match="loopback hosts"):
        Settings(
            app_env="development",
            auth_mode="development_loopback",
            dev_auth_bypass=True,
            backend_host="0.0.0.0",  # noqa: S104
        )

    live_ai = Settings(ai_provider="openai")
    with pytest.raises(RuntimeError, match="only 'mock' is authorized"):
        create_app(live_ai)


def test_database_url_validation_redaction_and_phase_35_guards(tmp_path: Path) -> None:
    """Verify SQLite URL defaults, invalid driver rejection, and masking (MNT-CFG-01)."""
    default_settings = Settings(app_env="test")
    assert default_settings.get_database_url().startswith("sqlite:///")
    assert default_settings.get_database_url().endswith("AnalystFlowAI/database/analystflow.db")
    assert default_settings.database_busy_timeout_ms == 5000
    assert default_settings.database_enable_wal is True

    summary_text = str(default_settings.redacted_summary())
    assert "sqlite://<local_file>" in summary_text
    assert "analystflow.db" not in summary_text
    assert "analystflow.db" not in repr(default_settings)
    assert "analystflow.db" not in str(default_settings)
    assert "analystflow.db" not in str(default_settings.model_dump())
    assert "analystflow.db" not in default_settings.model_dump_json()

    # Malformed, uninstalled async driver, unsupported dialect, and relative/traversal reject.
    for bad_url in (
        "",
        "not_a_url",
        "sqlite+aiosqlite:///" + (tmp_path / "async.db").as_posix(),
        "mysql://user:secret@localhost/analystflow",
        "sqlite:///relative_local.db",
        "sqlite://",
        "sqlite:///" + (tmp_path / ".." / "escape.db").as_posix(),
    ):
        with pytest.raises(ValidationError):
            Settings(app_env="test", database_url=SecretStr(bad_url))

    # SQLite in staging/production and PostgreSQL in Phase 3.5 both fail closed at startup.
    prod_sqlite = Settings(
        app_env="production",
        auth_mode="oidc_bff",
        dev_auth_bypass=False,
    )
    with pytest.raises(RuntimeError, match=r"Local SQLite|local SQLite database_url is forbidden"):
        create_app(prod_sqlite)

    pg_dev = Settings(
        app_env="development",
        database_url=SecretStr(
            "postgresql+psycopg://"
            "app:pg-secret-pass@db.example.com:5432/analystflow"  # gitleaks:allow
        ),
    )
    assert "pg-secret-pass" not in repr(pg_dev)
    assert "pg-secret-pass" not in str(pg_dev)
    assert "pg-secret-pass" not in str(pg_dev.model_dump())
    assert "pg-secret-pass" not in pg_dev.model_dump_json()
    assert "pg-secret-pass" not in str(pg_dev.redacted_summary())
    assert "postgresql+psycopg://<redacted_host>" in pg_dev.model_dump_json()
    assert "postgresql+psycopg://<redacted_host>" in str(pg_dev.redacted_summary())

    with pytest.raises(RuntimeError, match="PostgreSQL driver installation"):
        create_app(pg_dev)

    log_payload = _redact_mapping(
        {
            "database_url": "postgresql://u:secretpass@host/db",  # gitleaks:allow
            "dsn": "secret-dsn",
            "nested": {"connection_string": "secret-conn"},
        }
    )
    assert log_payload["database_url"] == "[REDACTED]"
    assert log_payload["dsn"] == "[REDACTED]"
    assert log_payload["nested"]["connection_string"] == "[REDACTED]"
