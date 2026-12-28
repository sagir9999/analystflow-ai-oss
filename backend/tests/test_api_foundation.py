"""Tests for OpenAPI docs, problem-details error handling, request IDs, and CORS."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from analystflow.core.config import Settings
from analystflow.core.errors import ResourceNotFoundError, ServiceUnavailableError
from analystflow.main import create_app

pytestmark = [pytest.mark.integration, pytest.mark.security]


def test_development_openapi_docs_and_route_scope() -> None:
    """Verify `/docs`, `/redoc`, and `/openapi.json` exist and advertise only implemented routes."""
    app = create_app(Settings(app_env="development"))

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        openapi_resp = client.get("/openapi.json")
        docs_resp = client.get("/docs")
        redoc_resp = client.get("/redoc")

    assert openapi_resp.status_code == 200
    assert docs_resp.status_code == 200
    assert redoc_resp.status_code == 200

    schema = openapi_resp.json()
    assert schema["info"]["title"] == "AnalystFlow AI"
    assert schema["info"]["version"] == "0.1.0"
    assert set(schema["paths"].keys()) == {
        "/health/live",
        "/health/ready",
        "/api/v1/me",
        "/api/v1/workspaces",
        "/api/v1/workspaces/{workspace_id}",
        "/api/v1/projects",
        "/api/v1/projects/{project_id}",
        "/api/v1/projects/{project_id}/datasets",
        "/api/v1/datasets/{dataset_id}",
        "/api/v1/datasets/{dataset_id}/restorations",
        "/api/v1/datasets/{dataset_id}/worksheets",
        "/api/v1/datasets/{dataset_id}/worksheet-selections",
        "/api/v1/datasets/{dataset_id}/versions",
        "/api/v1/dataset-versions/{version_id}",
        "/api/v1/dataset-versions/{version_id}/preview",
        "/api/v1/dataset-versions/{version_id}/schema",
        "/api/v1/dataset-versions/{version_id}/profile-jobs",
        "/api/v1/dataset-versions/{version_id}/profile",
        "/api/v1/dataset-versions/{version_id}/quality",
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/{job_id}/attempts",
        "/api/v1/projects/{project_id}/workflows",
        "/api/v1/workflows/{workflow_id}",
        "/api/v1/workflows/{workflow_id}/transformations",
        "/api/v1/transformations/{proposal_id}",
        "/api/v1/transformations/{proposal_id}/preview",
        "/api/v1/transformations/{proposal_id}/review-requests",
        "/api/v1/transformations/{proposal_id}/executions",
        "/api/v1/transformations/{proposal_id}/result",
        "/api/v1/approval-requests",
        "/api/v1/approval-requests/{request_id}",
        "/api/v1/approval-requests/{request_id}/decisions",
        "/api/v1/approval-requests/{request_id}/invalidations",
        "/api/v1/analytical-tools",
        "/api/v1/analytical-tools/{tool_id}",
        "/api/v1/analytical-tools/{tool_id}/schema",
        "/api/v1/projects/{project_id}/analytical-plans",
        "/api/v1/analytical-plans/{plan_id}",
        "/api/v1/analytical-plans/{plan_id}/versions",
        "/api/v1/plan-versions/{plan_version_id}",
        "/api/v1/plan-versions/{plan_version_id}/steps",
        "/api/v1/analytical-plans/{plan_id}/revisions",
        "/api/v1/plan-versions/{plan_version_id}/review-requests",
        "/api/v1/workflows/{workflow_id}/executions",
        "/api/v1/tool-executions/{execution_id}",
        "/api/v1/workflows/{workflow_id}/results",
        "/api/v1/analytical-results/{result_id}",
        "/api/v1/analytical-results/{result_id}/methodology",
        "/api/v1/analytical-results/{result_id}/download",
        "/api/v1/workflows/{workflow_id}/validation-reports",
        "/api/v1/validation-reports/{report_id}",
        "/api/v1/validation-reports/{report_id}/checks",
        "/api/v1/projects/{project_id}/conversations",
        "/api/v1/conversations/{conversation_id}",
        "/api/v1/conversations/{conversation_id}/messages",
        "/api/v1/workspaces/{workspace_id}/usage",
        "/api/v1/projects/{project_id}/usage",
        "/api/v1/workspaces/{workspace_id}/budgets",
        "/api/v1/workflows/{workflow_id}/usage",
        "/api/v1/workflows/{workflow_id}/start",
        "/api/v1/workflows/{workflow_id}/pause",
        "/api/v1/workflows/{workflow_id}/resume",
        "/api/v1/workflows/{workflow_id}/cancel",
        "/api/v1/workflows/{workflow_id}/retry",
        "/api/v1/workflows/{workflow_id}/steps",
        "/api/v1/workflows/{workflow_id}/events",
        "/api/v1/workflows/{workflow_id}/progress",
        "/api/v1/workflows/{workflow_id}/jobs",
        "/api/v1/jobs/{job_id}/cancel",
    }


def test_unknown_route_and_method_not_allowed_error_contracts() -> None:
    """Verify 404 and 405 return ProblemDetails and preserve Allow headers."""
    app = create_app(Settings(app_env="test"))

    with TestClient(app) as client:
        not_found = client.get("/api/v1/nonexistent")
        bad_method = client.post("/health/live", json={})

    assert not_found.status_code == 404
    nf_body = not_found.json()
    assert nf_body["code"] == "RESOURCE_NOT_FOUND"
    assert nf_body["retryable"] is False
    assert nf_body["request_id"] == not_found.headers["X-Request-ID"]

    assert bad_method.status_code == 405
    assert "Allow" in bad_method.headers
    assert bad_method.json()["code"] == "METHOD_NOT_ALLOWED"
    assert bad_method.json()["request_id"] == bad_method.headers["X-Request-ID"]


def test_request_id_generation_validation_and_isolation() -> None:
    """Verify server generates UUIDs for missing/invalid IDs and isolates requests."""
    app = create_app(Settings(app_env="test"))

    with TestClient(app) as client:
        resp_auto_1 = client.get("/health/live")
        resp_auto_2 = client.get("/health/live")
        resp_custom = client.get("/health/live", headers={"X-Request-ID": "trace-abc_123"})
        resp_invalid = client.get("/health/live", headers={"X-Request-ID": "bad header value!@#"})

    id1 = resp_auto_1.headers["X-Request-ID"]
    id2 = resp_auto_2.headers["X-Request-ID"]
    assert uuid.UUID(id1).version == 4
    assert uuid.UUID(id2).version == 4
    assert id1 != id2
    assert resp_custom.headers["X-Request-ID"] == "trace-abc_123"
    assert uuid.UUID(resp_invalid.headers["X-Request-ID"]).version == 4


def test_cors_allows_configured_origins_and_blocks_unknown_origins() -> None:
    """Verify CORS allows dev loopback origins and omits headers for disallowed origins."""
    app = create_app(Settings(app_env="development"))

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        allowed_localhost = client.get("/health/live", headers={"Origin": "http://localhost:3000"})
        allowed_loopback = client.get("/health/live", headers={"Origin": "http://127.0.0.1:3000"})
        disallowed = client.get("/health/live", headers={"Origin": "https://evil.example.com"})

    assert allowed_localhost.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert allowed_loopback.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
    assert "access-control-allow-origin" not in disallowed.headers


def test_error_handlers_sanitize_validation_app_and_internal_errors() -> None:
    """Verify AppError, RequestValidationError, and unhandled exceptions never leak tracebacks."""
    app = create_app(Settings(app_env="test"))

    class SampleBody(BaseModel):
        count: int

    @app.post("/_test/validate")
    async def _validate_route(payload: SampleBody) -> dict[str, int]:
        return {"count": payload.count}

    @app.get("/_test/app-error")
    async def _app_error_route() -> None:
        raise ResourceNotFoundError("Missing item.")

    @app.get("/_test/unavailable")
    async def _unavailable_route() -> None:
        raise ServiceUnavailableError()

    @app.get("/_test/crash")
    async def _crash_route() -> None:
        raise RuntimeError("sensitive_secret_string C:\\private\\path")

    with TestClient(app, raise_server_exceptions=False) as client:
        val_resp = client.post("/_test/validate", json={"count": "raw_sensitive_input_token_xyz"})
        app_resp = client.get("/_test/app-error")
        unavail_resp = client.get("/_test/unavailable")
        crash_resp = client.get("/_test/crash")

    assert val_resp.status_code == 422
    assert val_resp.json()["code"] == "VALIDATION_ERROR"
    assert "raw_sensitive_input_token_xyz" not in val_resp.text

    assert app_resp.status_code == 404
    assert app_resp.json()["code"] == "RESOURCE_NOT_FOUND"

    assert unavail_resp.status_code == 503
    assert unavail_resp.json()["retryable"] is True

    assert crash_resp.status_code == 500
    crash_body = crash_resp.json()
    assert crash_body["code"] == "INTERNAL_SERVER_ERROR"
    assert crash_body["detail"] == "An unexpected internal error occurred."
    assert crash_body["request_id"] == crash_resp.headers["X-Request-ID"]
    assert "Traceback" not in crash_resp.text
    assert "sensitive_secret_string" not in crash_resp.text
    assert "C:\\private\\path" not in crash_resp.text


def test_lifespan_fails_closed_if_settings_tampered_after_creation() -> None:
    """Verify lifespan re-validates startup policy on startup."""
    app = create_app(Settings(app_env="test"))
    app.state.settings = Settings(app_env="development", ai_provider="openai")

    with pytest.raises(RuntimeError, match="only 'mock' is authorized"), TestClient(app):
        pass
    assert app.state.lifespan_ready is False
    assert app.state.startup_error == "RuntimeError"


def test_logging_uses_safe_route_template_and_omits_query_or_unmatched_secrets(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify raw unmatched paths and sensitive query strings are not emitted in request logs."""
    app = create_app(Settings(app_env="test"))

    with TestClient(app) as client:
        r_live = client.get("/health/live?token=secret-query-value-abc")
        r_404 = client.get("/api/v1/secret-path-token-xyz")

    captured = capsys.readouterr().out
    assert r_live.status_code == 200
    assert r_404.status_code == 404
    assert "secret-query-value-abc" not in captured
    assert "secret-path-token-xyz" not in captured
    assert "secret-path-token-xyz" not in r_404.text
    assert "/health/live" in captured
    assert "<unmatched_route>" in captured
