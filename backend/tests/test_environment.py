"""Environment smoke tests verifying Python 3.13 and locked backend dependencies."""

import importlib
import importlib.metadata
import sqlite3
import sys

import pytest
from pydantic import BaseModel, ValidationError

pytestmark = [pytest.mark.unit]


def test_python_supported_version() -> None:
    """Verify the backend runs on the supported Python 3.13 minor-version family."""
    assert sys.version_info[:2] == (3, 13)


def test_analystflow_package_importable() -> None:
    """Verify the analystflow src package is importable."""
    package = importlib.import_module("analystflow")
    assert package.__name__ == "analystflow"


@pytest.mark.parametrize(
    ("distribution", "module_name"),
    [
        ("fastapi", "fastapi"),
        ("uvicorn", "uvicorn"),
        ("pydantic", "pydantic"),
        ("pydantic-settings", "pydantic_settings"),
        ("sqlalchemy", "sqlalchemy"),
        ("alembic", "alembic"),
        ("httpx", "httpx"),
        ("structlog", "structlog"),
        ("python-multipart", "python_multipart"),
        ("duckdb", "duckdb"),
        ("pandas", "pandas"),
        ("numpy", "numpy"),
        ("openpyxl", "openpyxl"),
        ("defusedxml", "defusedxml"),
    ],
)
def test_runtime_dependencies_importable(distribution: str, module_name: str) -> None:
    """Verify each authorized direct runtime dependency is installed and importable."""
    version = importlib.metadata.version(distribution)
    module = importlib.import_module(module_name)
    assert version
    assert module.__name__ == module_name


def test_pydantic_basic_validation() -> None:
    """Verify Pydantic model validation succeeds for valid input and fails on invalid input."""

    class HealthCheckPayload(BaseModel):
        service: str
        ok: bool

    valid = HealthCheckPayload(service="analystflow-ai", ok=True)
    assert valid.service == "analystflow-ai"
    assert valid.ok is True

    with pytest.raises(ValidationError):
        HealthCheckPayload.model_validate({"service": "analystflow-ai", "ok": "invalid_bool"})


def test_sqlite_builtin_available() -> None:
    """Verify Python's built-in SQLite support works cleanly in memory without disk writes."""
    conn = sqlite3.connect(":memory:")
    try:
        row = conn.execute("SELECT 1").fetchone()
        assert row == (1,)
    finally:
        conn.close()
