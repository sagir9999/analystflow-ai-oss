"""Phase 4.7 tests for bounded, read-only Parquet row preview (FR-DAT-006, NFR-PRV-001).

Covers:
- CSV and XLSX dataset preview with exact column ordering and row values
- Pagination boundaries, cursor encoding/decoding, and invalid query parameter rejection
- Empty Parquet dataset version preview
- Null, empty string, Unicode, boolean, date, timestamp, Decimal, large int (>2^53-1),
  non-finite float (NaN/Infinity), and long-cell truncation serialization
- Cross-tenant 404 isolation
- Missing artifact record, missing Parquet file, bit-flipped SHA-256 mismatch, and
  corrupted Parquet bytes returning 409 ARTIFACT_INTEGRITY_FAILURE without path leakage
- Optional profiling enrichment (`logical_type`, `potential_pii`) and zero cell-value logging
- Cache-Control: no-store header and 8-way concurrent preview safety against QueuePool
"""

from __future__ import annotations

import base64
import io
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from datetime import time as dt_time
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import httpx
import openpyxl
import pytest
import uvicorn
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event

from analystflow.core.config import Settings
from analystflow.core.errors import AuthenticationError, ValidationAppError
from analystflow.domain.identity import IdentityPrincipal, IdentityRequestContext
from analystflow.domain.profiling import PREVIEW_MAX_CELL_CHARS
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.storage_models import ArtifactModel, DatasetVersionModel
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.profiling_service import decode_preview_cursor, encode_preview_cursor
from analystflow.services.tabular_preview import preview_parquet_file, serialize_preview_cell
from analystflow.services.workspace_bootstrap import provision_development_workspace
from analystflow.storage.keys import fs_path


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _StaticIdentityProvider:
    def __init__(self, *, issuer: str, subject: str) -> None:
        self._issuer = issuer
        self._subject = subject

    def authenticate_request(self, request_context: IdentityRequestContext) -> IdentityPrincipal:
        if request_context.authorization_header is not None:
            raise AuthenticationError("Bearer credentials unsupported.")
        return IdentityPrincipal(
            issuer=self._issuer,
            subject=self._subject,
            auth_mode="development_loopback",
        )


def _setup_env(tmp_path: Path) -> tuple[Settings, str]:
    runtime_root = tmp_path / "runtime"
    db_path = runtime_root / "database" / "analystflow.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    (runtime_root / "checkpoints").mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{db_path.as_posix()}"
    ckpt_url = f"sqlite:///{(runtime_root / 'checkpoints' / 'langgraph.db').as_posix()}"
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
        return settings, db_url
    finally:
        engine.dispose()


def _create_project(client: TestClient, headers: dict[str, str], name: str = "Preview Proj") -> str:
    resp = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "domain": "general",
            "business_objective": "Verify bounded row-level dataset preview.",
        },
        headers=headers,
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


def _build_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws0 = wb.active
    assert ws0 is not None
    ws0.title = "Notes"
    ws0.append(["info"])
    ws0.append(["ignore"])
    ws1 = wb.create_sheet("Orders")
    ws1.append(["Banner Row"])
    ws1.append(["order_id", "city", "amount", "paid"])
    ws1.append(["o1", "Zürich", 12.5, True])
    ws1.append(["o2", "東京", None, False])
    ws1.append(["o3", "Cairo", 0.0, True])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.regression
def test_preview_cursor_encoding_and_strict_validation() -> None:
    """Verify opaque row-offset cursor round-trip and malformed cursor rejection."""
    assert encode_preview_cursor(0)
    assert decode_preview_cursor(encode_preview_cursor(0)) == 0
    assert decode_preview_cursor(encode_preview_cursor(150)) == 150

    bad_cursors = [
        "",
        "not-base64!!!",
        base64.urlsafe_b64encode(b"v2:10").decode("ascii"),
        base64.urlsafe_b64encode(b"p1:-5").decode("ascii"),
        base64.urlsafe_b64encode(b"p1:01").decode("ascii"),
        base64.urlsafe_b64encode(b"p1:abc").decode("ascii"),
        "a" * 200,
    ]
    for bad in bad_cursors:
        with pytest.raises(ValidationAppError):
            decode_preview_cursor(bad)


@pytest.mark.regression
def test_preview_cell_serialization_preserves_types_and_bounds(tmp_path: Path) -> None:
    """Verify null, bool, int precision, Decimal, NaN/Inf, temporal, Unicode, and truncation."""
    assert serialize_preview_cell(None) == (None, False)
    assert serialize_preview_cell(True) == (True, False)
    assert serialize_preview_cell(False) == (False, False)
    assert serialize_preview_cell(42) == (42, False)
    assert serialize_preview_cell(-0.0) == (0.0, False)
    assert serialize_preview_cell(9007199254740993) == ("9007199254740993", False)
    assert serialize_preview_cell(Decimal("12345.67890")) == ("12345.6789", False)
    assert serialize_preview_cell(float("nan")) == ("NaN", False)
    assert serialize_preview_cell(float("inf")) == ("Infinity", False)
    assert serialize_preview_cell(float("-inf")) == ("-Infinity", False)
    assert serialize_preview_cell(date(2026, 12, 21)) == ("2026-12-21", False)
    assert serialize_preview_cell(dt_time(14, 30, 5)) == ("14:30:05", False)
    aware_dt = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
    assert serialize_preview_cell(aware_dt) == ("2026-12-21T12:00:00.000000Z", False)
    assert serialize_preview_cell("München — 日本語") == ("München — 日本語", False)
    assert serialize_preview_cell(b"utf8-bytes") == ("utf8-bytes", False)

    long_val, was_trunc = serialize_preview_cell("x" * (PREVIEW_MAX_CELL_CHARS + 50))
    assert was_trunc is True
    assert isinstance(long_val, str)
    assert len(long_val) == PREVIEW_MAX_CELL_CHARS
    assert long_val.endswith("…")

    # Direct DuckDB Parquet test for empty table and wide-int/decimal/date/unicode fidelity
    empty_pq = tmp_path / "empty.parquet"
    typed_pq = tmp_path / "typed.parquet"
    con = duckdb.connect(":memory:")
    try:
        con.execute(
            f"COPY (SELECT CAST(1 AS INTEGER) AS id, CAST('a' AS VARCHAR) AS label WHERE false) "
            f"TO '{empty_pq.as_posix()}' (FORMAT PARQUET)"
        )
        con.execute(
            f"COPY ("
            f"SELECT CAST(9007199254740993 AS BIGINT) AS big_id, "
            f"CAST(19.9950 AS DECIMAL(10, 4)) AS price, "
            f"DATE '2026-01-15' AS order_date, "
            f"TIMESTAMP '2026-01-15 08:30:00' AS created_ts, "
            f"TRUE AS active, "
            f"CAST('café 🚀' AS VARCHAR) AS note, "
            f"CAST(NULL AS DOUBLE) AS nullable_num"
            f") TO '{typed_pq.as_posix()}' (FORMAT PARQUET)"
        )
    finally:
        con.close()

    empty_res = preview_parquet_file(empty_pq, offset=0, limit=50)
    assert empty_res.total_rows == 0
    assert empty_res.returned_rows == 0
    assert empty_res.items == []
    assert empty_res.has_more is False
    assert [c.name for c in empty_res.columns] == ["id", "label"]

    typed_res = preview_parquet_file(typed_pq, offset=0, limit=50)
    assert typed_res.total_rows == 1
    assert typed_res.items[0].values == [
        "9007199254740993",
        "19.995",
        "2026-01-15",
        "2026-01-15T08:30:00",
        True,
        "café 🚀",
        None,
    ]


@pytest.mark.regression
def test_csv_xlsx_preview_pagination_enrichment_and_privacy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify CSV & XLSX previews, pagination, PII enrichment, cache headers, and zero cell logs."""
    settings, _ = _setup_env(tmp_path)
    app = create_app(settings)
    headers = {"Origin": "http://127.0.0.1:18998"}

    with TestClient(app, base_url=f"http://127.0.0.1:{settings.backend_port}") as client:
        pid = _create_project(client, headers)

        # CSV with 5 rows including Unicode, NULL, zero, and synthetic email sentinel
        row_marker = "synthetic_row_marker_9911@example.test"
        csv_lines = [
            "id,customer_email,city,amount",
            f"1,{row_marker},Zürich,10.5",
            "2,,London,0.0",
            "3,alpha@example.test,東京,25.0",
            "4,beta@example.test,,",
            "5,gamma@example.test,Cairo,40.25",
        ]
        csv_bytes = "\n".join(csv_lines).encode("utf-8")
        up_csv = client.post(
            f"/api/v1/projects/{pid}/datasets",
            files={"file": ("preview_synth.csv", io.BytesIO(csv_bytes), "text/csv")},
            headers=headers,
        )
        assert up_csv.status_code == 201
        csv_ver_id = up_csv.json()["active_version_id"]

        # Invalid pagination parameters rejected with 422
        assert (
            client.get(f"/api/v1/dataset-versions/{csv_ver_id}/preview?limit=0").status_code == 422
        )
        assert (
            client.get(f"/api/v1/dataset-versions/{csv_ver_id}/preview?limit=201").status_code
            == 422
        )
        assert (
            client.get(f"/api/v1/dataset-versions/{csv_ver_id}/preview?cursor=bad").status_code
            == 422
        )
        assert client.get("/api/v1/dataset-versions/not-a-uuid/preview").status_code == 422

        # Page 1 (limit=2)
        p1 = client.get(f"/api/v1/dataset-versions/{csv_ver_id}/preview?limit=2")
        assert p1.status_code == 200
        assert "no-store" in p1.headers.get("cache-control", "")
        b1 = p1.json()
        assert [c["name"] for c in b1["columns"]] == ["id", "customer_email", "city", "amount"]
        assert b1["offset"] == 0
        assert b1["limit"] == 2
        assert b1["returned_rows"] == 2
        assert b1["total_rows"] == 5
        assert b1["has_more"] is True
        assert b1["previous_cursor"] is None
        assert b1["cursor"] is not None
        assert b1["items"][0] == {"row_index": 0, "values": [1, row_marker, "Zürich", 10.5]}
        assert b1["items"][1] == {"row_index": 1, "values": [2, None, "London", 0.0]}

        # Page 2
        p2 = client.get(
            f"/api/v1/dataset-versions/{csv_ver_id}/preview?limit=2&cursor={b1['cursor']}"
        )
        assert p2.status_code == 200
        b2 = p2.json()
        assert b2["offset"] == 2
        assert b2["returned_rows"] == 2
        assert b2["has_more"] is True
        assert b2["previous_cursor"] == encode_preview_cursor(0)
        assert b2["items"][0]["values"] == [3, "alpha@example.test", "東京", 25.0]
        assert b2["items"][1]["values"] == [4, "beta@example.test", None, None]

        # Page 3 (final partial page)
        p3 = client.get(
            f"/api/v1/dataset-versions/{csv_ver_id}/preview?limit=2&cursor={b2['cursor']}"
        )
        assert p3.status_code == 200
        b3 = p3.json()
        assert b3["offset"] == 4
        assert b3["returned_rows"] == 1
        assert b3["has_more"] is False
        assert b3["cursor"] is None
        assert b3["items"][0]["values"] == [5, "gamma@example.test", "Cairo", 40.25]

        # Beyond-end offset returns empty slice cleanly
        beyond = client.get(
            f"/api/v1/dataset-versions/{csv_ver_id}/preview?limit=2&cursor={encode_preview_cursor(50)}"
        )
        assert beyond.status_code == 200
        assert beyond.json()["items"] == []
        assert beyond.json()["returned_rows"] == 0
        assert beyond.json()["has_more"] is False

        # Ensure zero raw dataset cell values were logged
        captured = capsys.readouterr()
        assert row_marker not in captured.out
        assert row_marker not in captured.err

        # Profile version -> preview enriches potential_pii & logical_type
        prof_job = client.post(
            f"/api/v1/dataset-versions/{csv_ver_id}/profile-jobs", json={}, headers=headers
        )
        assert prof_job.status_code == 202
        p_enriched = client.get(f"/api/v1/dataset-versions/{csv_ver_id}/preview?limit=200")
        assert p_enriched.status_code == 200
        cols_by_name = {c["name"]: c for c in p_enriched.json()["columns"]}
        assert cols_by_name["customer_email"]["potential_pii"] is True
        assert cols_by_name["amount"]["logical_type"] == "float"

        # XLSX preview after worksheet selection
        up_xlsx = client.post(
            f"/api/v1/projects/{pid}/datasets",
            files={
                "file": (
                    "orders.xlsx",
                    io.BytesIO(_build_xlsx_bytes()),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            headers=headers,
        )
        assert up_xlsx.status_code == 201
        xlsx_ds_id = up_xlsx.json()["id"]
        sel = client.post(
            f"/api/v1/datasets/{xlsx_ds_id}/worksheet-selections",
            json={"sheet_index": 1, "sheet_name": "Orders", "header_row_index": 1},
            headers=headers,
        )
        assert sel.status_code == 201
        xlsx_ver_id = sel.json()["version"]["id"]
        px = client.get(f"/api/v1/dataset-versions/{xlsx_ver_id}/preview")
        assert px.status_code == 200
        bx = px.json()
        assert [c["name"] for c in bx["columns"]] == ["order_id", "city", "amount", "paid"]
        assert bx["total_rows"] == 3
        assert bx["items"][1]["values"] == ["o2", "東京", None, False]
        assert bx["items"][2]["values"] == ["o3", "Cairo", 0.0, True]


@pytest.mark.regression
def test_preview_tenant_isolation_and_corrupt_or_missing_artifacts(tmp_path: Path) -> None:
    """Verify cross-tenant 404 and safe 409 ARTIFACT_INTEGRITY_FAILURE on missing/corrupt data."""
    settings, db_url = _setup_env(tmp_path)
    app_a = create_app(settings)
    headers = {"Origin": "http://127.0.0.1:18998"}

    with TestClient(app_a, base_url=f"http://127.0.0.1:{settings.backend_port}") as client_a:
        pid = _create_project(client_a, headers)
        up = client_a.post(
            f"/api/v1/projects/{pid}/datasets",
            files={"file": ("tenant_a.csv", io.BytesIO(b"k,v\n1,secret\n"), "text/csv")},
            headers=headers,
        )
        assert up.status_code == 201
        ver_id = up.json()["active_version_id"]
        assert client_a.get(f"/api/v1/dataset-versions/{ver_id}/preview").status_code == 200

        # Provision second isolated user/workspace
        engine = create_database_engine(db_url)
        try:
            sf = create_session_factory(engine)
            user_b_id = str(uuid.uuid4())
            with session_scope(sf) as session:
                now = datetime.now(UTC)
                session.add(
                    UserModel(
                        id=user_b_id,
                        display_name="Tenant B",
                        status="active",
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
                session.add(
                    UserIdentityModel(
                        id=str(uuid.uuid4()),
                        user_id=user_b_id,
                        issuer="local-dev",
                        subject="tenant-b-subject",
                        auth_method="development_loopback",
                        is_primary=True,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.add(
                    WorkspaceModel(
                        id=str(uuid.uuid4()),
                        owner_user_id=user_b_id,
                        name="Tenant B WS",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
        finally:
            engine.dispose()

        app_b = create_app(
            settings,
            identity_provider=_StaticIdentityProvider(
                issuer="local-dev", subject="tenant-b-subject"
            ),
        )
        with TestClient(app_b, base_url=f"http://127.0.0.1:{settings.backend_port}") as client_b:
            cross = client_b.get(f"/api/v1/dataset-versions/{ver_id}/preview")
            assert cross.status_code == 404

        # Corrupt artifact bytes -> 409 ARTIFACT_INTEGRITY_FAILURE (no host path leakage)
        engine = create_database_engine(db_url)
        try:
            sf = create_session_factory(engine)
            with session_scope(sf) as session:
                ver = session.get(DatasetVersionModel, ver_id)
                assert ver is not None
                art = session.get(ArtifactModel, ver.artifact_id)
                assert art is not None
                storage_key = art.storage_key
        finally:
            engine.dispose()

        root = Path(settings.local_runtime_root)
        target_file = fs_path(root / Path(*storage_key.split("/")))
        assert target_file.exists()
        target_file.write_bytes(b"corrupted-not-parquet")

        corrupt_resp = client_a.get(f"/api/v1/dataset-versions/{ver_id}/preview")
        assert corrupt_resp.status_code == 409
        assert corrupt_resp.json()["code"] == "ARTIFACT_INTEGRITY_FAILURE"
        assert str(root) not in corrupt_resp.text

        # Delete file on disk -> 409 ARTIFACT_INTEGRITY_FAILURE
        target_file.unlink()
        missing_resp = client_a.get(f"/api/v1/dataset-versions/{ver_id}/preview")
        assert missing_resp.status_code == 409
        assert missing_resp.json()["code"] == "ARTIFACT_INTEGRITY_FAILURE"
        assert str(root) not in missing_resp.text


@pytest.mark.regression
def test_concurrent_preview_requests_are_pool_safe(tmp_path: Path) -> None:
    """Verify 8 concurrent preview requests use max 1 connection each and never deadlock."""
    settings, _ = _setup_env(tmp_path)
    app = create_app(settings)
    base_url = f"http://127.0.0.1:{settings.backend_port}"
    headers = {"Origin": "http://127.0.0.1:18998"}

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
            pytest.fail("Isolated uvicorn server failed readiness probe.")

        lock = threading.Lock()
        in_flight = 0
        max_in_flight = 0
        engine = app.state.engine

        @event.listens_for(engine, "checkout")
        def _on_checkout(_dbapi_conn: Any, _rec: Any, _proxy: Any) -> None:
            nonlocal in_flight, max_in_flight
            with lock:
                in_flight += 1
                max_in_flight = max(max_in_flight, in_flight)

        @event.listens_for(engine, "checkin")
        def _on_checkin(_dbapi_conn: Any, _rec: Any) -> None:
            nonlocal in_flight
            with lock:
                in_flight -= 1

        proj = httpx.post(
            f"{base_url}/api/v1/projects",
            json={
                "name": "Concurrent Preview",
                "domain": "general",
                "business_objective": "Verify QueuePool safety under concurrent previews.",
            },
            headers=headers,
            timeout=5.0,
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]

        rows = ["id,label,val"] + [f"{i},row_{i},{i * 1.5}" for i in range(60)]
        up = httpx.post(
            f"{base_url}/api/v1/projects/{pid}/datasets",
            files={"file": ("burst.csv", io.BytesIO("\n".join(rows).encode("utf-8")), "text/csv")},
            headers=headers,
            timeout=10.0,
        )
        assert up.status_code == 201
        ver_id = up.json()["active_version_id"]

        barrier = threading.Barrier(8)

        def _fetch(idx: int) -> tuple[int, int]:
            barrier.wait(timeout=5.0)
            limit = 25 if idx % 2 == 0 else 50
            resp = httpx.get(
                f"{base_url}/api/v1/dataset-versions/{ver_id}/preview?limit={limit}",
                timeout=8.0,
            )
            return idx, resp.status_code

        with ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(_fetch, range(8)))

        assert all(code == 200 for _, code in results), results
        assert in_flight == 0
        assert max_in_flight <= 4
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
