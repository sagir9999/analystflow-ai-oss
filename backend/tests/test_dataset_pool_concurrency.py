"""Regression tests preventing nested DB session pool deadlocks (CI #2 remediation).

Covers:
- Single-connection-per-request enforcement across auth + dataset + profiling routes
- Zero DB pool checkout for rejected unauthenticated (401) requests
- 503 response when `app.state.session_factory` is uninitialized
- Concurrent burst safety against SQLite QueuePool(pool_size=2, max_overflow=2)
  aligned with NFR-REL-001, FR-DAT-002, FR-DAT-003, FR-DAT-007, FR-DAT-008, FR-DAT-009.
"""

from __future__ import annotations

import io
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import openpyxl
import pytest
import uvicorn
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event

from analystflow.core.config import Settings
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _build_synthetic_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws0 = wb.active
    assert ws0 is not None
    ws0.title = "Summary"
    ws0.append(["note", "value"])
    ws0.append(["synthetic_only", 1])
    ws1 = wb.create_sheet("Orders")
    ws1.append(["Synthetic Orders Export"])
    ws1.append(["order_id", "region", "amount_usd"])
    ws1.append(["ord_001", "north", 120.5])
    ws1.append(["ord_002", "south", 250.0])
    ws1.append(["ord_002", "south", 250.0])
    ws1.append(["ord_003", "north", 9900.0])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _bootstrap_isolated_db(tmp_path: Path) -> Settings:
    runtime_root = tmp_path / "runtime"
    db_path = runtime_root / "database" / "analystflow.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{db_path.as_posix()}"
    ckpt_url = f"sqlite:///{(runtime_root / 'checkpoints' / 'langgraph.db').as_posix()}"
    (runtime_root / "checkpoints").mkdir(parents=True, exist_ok=True)
    upgrade_database(db_url, revision="head")
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        settings = Settings(
            app_env="development",
            local_runtime_root=str(runtime_root),
            database_url=SecretStr(db_url),
            checkpoint_database_url=SecretStr(ckpt_url),
            backend_host="127.0.0.1",
            backend_port=_find_free_port(),
            frontend_url="http://127.0.0.1:18998",
            cors_allowed_origins=["http://127.0.0.1:18998"],
        )
        provision_development_identity(sf, settings)
        provision_development_workspace(sf, settings)
        return settings
    finally:
        engine.dispose()


@pytest.mark.regression
def test_get_current_user_does_not_hold_nested_pool_connections_or_touch_db_on_401(
    tmp_path: Path,
) -> None:
    """Verify max 1 concurrent DB connection per request and 0 checkouts on 401."""
    settings = _bootstrap_isolated_db(tmp_path)
    app = create_app(settings)
    headers = {"Origin": "http://127.0.0.1:18998"}

    lock = threading.Lock()
    in_flight = 0
    max_in_flight = 0
    total_checkouts = 0

    with TestClient(app, base_url=f"http://127.0.0.1:{settings.backend_port}") as client:
        engine = app.state.engine

        @event.listens_for(engine, "checkout")
        def _on_checkout(_dbapi_conn: Any, _rec: Any, _proxy: Any) -> None:
            nonlocal in_flight, max_in_flight, total_checkouts
            with lock:
                in_flight += 1
                total_checkouts += 1
                if in_flight > max_in_flight:
                    max_in_flight = in_flight

        @event.listens_for(engine, "checkin")
        def _on_checkin(_dbapi_conn: Any, _rec: Any) -> None:
            nonlocal in_flight
            with lock:
                in_flight -= 1

        # Rejected Authorization header must not acquire any DB pool connection.
        total_checkouts = 0
        unauth = client.get("/api/v1/me", headers={"Authorization": "Bearer invalid"})
        assert unauth.status_code == 401
        assert total_checkouts == 0
        assert in_flight == 0

        # Project creation + XLSX upload + worksheets + selection + versions + list + profile.
        proj = client.post(
            "/api/v1/projects",
            json={
                "name": "Pool Guard Project",
                "domain": "general",
                "business_objective": "Verify no nested QueuePool connection checkouts.",
            },
            headers=headers,
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]
        assert max_in_flight == 1
        assert in_flight == 0

        xlsx_bytes = _build_synthetic_xlsx_bytes()
        upload = client.post(
            f"/api/v1/projects/{pid}/datasets",
            files={
                "file": (
                    "synthetic_orders.xlsx",
                    io.BytesIO(xlsx_bytes),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            headers=headers,
        )
        assert upload.status_code == 201
        ds_id = upload.json()["id"]
        assert max_in_flight == 1
        assert in_flight == 0

        assert client.get(f"/api/v1/datasets/{ds_id}/worksheets").status_code == 200
        assert max_in_flight == 1
        assert in_flight == 0

        sel = client.post(
            f"/api/v1/datasets/{ds_id}/worksheet-selections",
            json={"sheet_index": 1, "sheet_name": "Orders", "header_row_index": 1},
            headers=headers,
        )
        assert sel.status_code == 201
        ver_id = sel.json()["version"]["id"]
        assert max_in_flight == 1
        assert in_flight == 0

        assert client.get(f"/api/v1/datasets/{ds_id}/versions").status_code == 200
        assert client.get(f"/api/v1/projects/{pid}/datasets").status_code == 200
        assert max_in_flight == 1
        assert in_flight == 0

        job = client.post(
            f"/api/v1/dataset-versions/{ver_id}/profile-jobs", json={}, headers=headers
        )
        assert job.status_code == 202
        job_id = job.json()["job"]["id"]
        assert client.get(f"/api/v1/jobs/{job_id}").status_code == 200
        assert max_in_flight == 1
        assert in_flight == 0


@pytest.mark.regression
def test_get_current_user_fails_503_when_session_factory_uninitialized(tmp_path: Path) -> None:
    """Verify clean 503 if `app.state.session_factory` is missing during request handling."""
    app = create_app(
        Settings(
            app_env="test",
            database_url=SecretStr(f"sqlite:///{(tmp_path / 'uninit.db').as_posix()}"),
        )
    )
    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/api/v1/me")
    assert resp.status_code == 503


@pytest.mark.regression
def test_concurrent_dataset_and_project_requests_never_deadlock_sqlite_queue_pool(
    tmp_path: Path,
) -> None:
    """Regression for CI #2: 8 concurrent requests against pool_size=2/max_overflow=2 succeed."""
    settings = _bootstrap_isolated_db(tmp_path)
    app = create_app(settings)
    base_url = f"http://127.0.0.1:{settings.backend_port}"
    origin_headers = {"Origin": "http://127.0.0.1:18998"}

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=settings.backend_port,
        log_level="error",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{base_url}/health/ready", timeout=1.0).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.05)
        else:
            pytest.fail("Isolated uvicorn server did not become ready within 10s.")

        proj = httpx.post(
            f"{base_url}/api/v1/projects",
            json={
                "name": "Concurrent Seed",
                "domain": "general",
                "business_objective": "Seed dataset for 8-way concurrency regression.",
            },
            headers=origin_headers,
            timeout=5.0,
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]

        upload = httpx.post(
            f"{base_url}/api/v1/projects/{pid}/datasets",
            files={
                "file": (
                    "synthetic_orders.xlsx",
                    io.BytesIO(_build_synthetic_xlsx_bytes()),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            headers=origin_headers,
            timeout=10.0,
        )
        assert upload.status_code == 201
        ds_id = upload.json()["id"]

        sel = httpx.post(
            f"{base_url}/api/v1/datasets/{ds_id}/worksheet-selections",
            json={"sheet_index": 1, "sheet_name": "Orders", "header_row_index": 1},
            headers=origin_headers,
            timeout=10.0,
        )
        assert sel.status_code == 201

        barrier = threading.Barrier(8)

        def _worker(idx: int) -> tuple[int, int]:
            barrier.wait(timeout=5.0)
            if idx % 3 == 0:
                resp = httpx.get(f"{base_url}/api/v1/datasets/{ds_id}/versions", timeout=8.0)
            elif idx % 3 == 1:
                resp = httpx.get(f"{base_url}/api/v1/projects/{pid}/datasets", timeout=8.0)
            else:
                resp = httpx.post(
                    f"{base_url}/api/v1/projects",
                    json={
                        "name": f"Burst Project {idx}",
                        "domain": "sales",
                        "business_objective": "Concurrent write during dataset refetches.",
                    },
                    headers=origin_headers,
                    timeout=8.0,
                )
            return idx, resp.status_code

        with ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(_worker, range(8)))

        for idx, code in results:
            expected = 201 if idx % 3 == 2 else 200
            assert code == expected, f"Worker {idx} returned {code} (expected {expected})"
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
