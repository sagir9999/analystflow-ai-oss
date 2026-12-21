"""Tests for the validated local development launcher (`python -m analystflow`)."""

from __future__ import annotations

from typing import Any

import pytest

from analystflow.__main__ import run_dev_server
from analystflow.core.config import Settings

pytestmark = [pytest.mark.unit, pytest.mark.security]


def test_launcher_invokes_uvicorn_with_validated_loopback_settings() -> None:
    """Verify launcher binds loopback, disables raw access logs, and starts single process."""
    captured: dict[str, Any] = {}

    def fake_runner(app: Any, **kwargs: Any) -> None:
        captured["app"] = app
        captured["kwargs"] = kwargs

    settings = Settings(app_env="development", backend_host="127.0.0.1", backend_port=8000)
    run_dev_server(settings=settings, runner=fake_runner)

    assert captured["kwargs"] == {
        "host": "127.0.0.1",
        "port": 8000,
        "access_log": False,
        "proxy_headers": False,
        "server_header": False,
        "log_level": "info",
    }


def test_launcher_blocks_non_development_and_non_loopback_hosts() -> None:
    """Verify launcher rejects non-development modes and non-loopback host bindings."""
    with pytest.raises(RuntimeError, match="only app_env='development' is supported"):
        run_dev_server(settings=Settings(app_env="test"), runner=lambda *_a, **_k: None)

    unsafe_settings = Settings.model_construct(
        app_env="development",
        backend_host="0.0.0.0",  # noqa: S104
        backend_port=8000,
        auth_mode="development_loopback",
        dev_auth_bypass=True,
        ai_provider="mock",
    )
    with pytest.raises(RuntimeError, match="non-loopback host"):
        run_dev_server(settings=unsafe_settings, runner=lambda *_a, **_k: None)
