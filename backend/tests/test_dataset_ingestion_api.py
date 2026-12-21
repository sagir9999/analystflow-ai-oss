"""Phase 4.4 dataset upload, format validation, worksheet selection, and V1 tests."""

from __future__ import annotations

import hashlib
import io
import threading
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import anyio
import duckdb
import httpx
import openpyxl
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from analystflow.core.config import Settings
from analystflow.core.errors import AuthenticationError
from analystflow.domain.identity import IdentityPrincipal, IdentityRequestContext
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.storage_models import ArtifactModel
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace
from analystflow.storage.keys import fs_path


class _TestIdentityProvider:
    """Isolated DI identity provider for multi-tenant HTTP API tests."""

    def __init__(
        self,
        *,
        issuer: str,
        subject: str,
        user_id_hint: str | None = None,
        workspace_context_id: str | None = None,
    ) -> None:
        self._issuer = issuer
        self._subject = subject
        self._user_id_hint = user_id_hint
        self._workspace_context_id = workspace_context_id

    def authenticate_request(self, request_context: IdentityRequestContext) -> IdentityPrincipal:
        if request_context.authorization_header is not None:
            raise AuthenticationError("Bearer credentials unsupported.")
        return IdentityPrincipal(
            issuer=self._issuer,
            subject=self._subject,
            auth_mode="development_loopback",
            internal_user_id_hint=self._user_id_hint,
            workspace_context_id=self._workspace_context_id,
        )


pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.regression]

_VALID_ORIGIN = {"Origin": "http://127.0.0.1:3000"}


def _make_xlsx_bytes(sheets: dict[str, list[list[object]]]) -> bytes:
    wb = openpyxl.Workbook()
    first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title=name)
        assert ws is not None
        if first:
            ws.title = name
            first = False
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _boot_app(
    tmp_path: Path,
    *,
    max_upload_size_mb: int = 25,
    max_dataset_rows: int = 100_000,
    max_dataset_columns: int = 100,
) -> tuple[str, Path, Settings]:
    rt = tmp_path / "rt"
    db_file = tmp_path / "AnalystFlowAI" / "database" / "ds_phase44.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    settings = Settings(
        app_env="test",
        local_runtime_root=str(rt),
        database_url=SecretStr(db_url),
        max_upload_size_mb=max_upload_size_mb,
        max_dataset_rows=max_dataset_rows,
        max_dataset_columns=max_dataset_columns,
    )
    upgrade_database(db_url)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        provision_development_identity(sf, settings)
        provision_development_workspace(sf, settings)
    finally:
        engine.dispose()
    return db_url, rt, settings


def _create_project(client: TestClient, name: str = "Dataset Test Proj") -> str:
    resp = client.post(
        "/api/v1/projects",
        headers=_VALID_ORIGIN,
        json={
            "name": name,
            "business_objective": "Validate tabular ingestion contracts",
            "domain": "general",
        },
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


def test_csv_upload_creates_immutable_v0_and_v1_parquet_and_reads_back(
    tmp_path: Path,
) -> None:
    """Verify CSV upload creates immutable V0 and DuckDB-backed V1 Parquet with typed schema."""
    db_url, rt, settings = _boot_app(tmp_path)
    app = create_app(settings)
    csv_payload = "\ufeffregion,units,revenue\nNorth,12,120.5\nSouth,8,80.0\n".encode()
    expected_v0_sha = hashlib.sha256(csv_payload).hexdigest()

    with TestClient(app) as client:
        project_id = _create_project(client)

        upload = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=_VALID_ORIGIN,
            files={"file": ("sales_utf8.csv", io.BytesIO(csv_payload), "text/csv")},
        )
        assert upload.status_code == 201, upload.text
        ds = upload.json()
        assert ds["source_format"] == "csv"
        assert ds["status"] == "active"
        assert ds["original_filename"] == "sales_utf8.csv"
        assert ds["active_version_id"] is not None
        assert str(tmp_path) not in upload.text

        dataset_id = ds["id"]
        listed = client.get(f"/api/v1/projects/{project_id}/datasets")
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()["items"]] == [dataset_id]

        detail = client.get(f"/api/v1/datasets/{dataset_id}")
        assert detail.status_code == 200
        assert detail.json()["active_version_id"] == ds["active_version_id"]

        versions = client.get(f"/api/v1/datasets/{dataset_id}/versions")
        assert versions.status_code == 200
        ver_items = versions.json()["items"]
        assert len(ver_items) == 1
        v1 = ver_items[0]
        assert v1["version_number"] == 1
        assert v1["row_count"] == 2
        assert v1["column_count"] == 3
        assert [c["name"] for c in v1["columns"]] == ["region", "units", "revenue"]

        ver_single = client.get(f"/api/v1/dataset-versions/{v1['id']}")
        assert ver_single.status_code == 200
        assert ver_single.json()["artifact_id"] == v1["artifact_id"]

        # Verify GET /worksheets rejects non-XLSX datasets cleanly
        ws_err = client.get(f"/api/v1/datasets/{dataset_id}/worksheets")
        assert ws_err.status_code == 422

    # Verify physical V0 bytes match SHA-256 and V1 Parquet is readable via DuckDB
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            v0_art = session.get(ArtifactModel, ds["original_artifact_id"])
            v1_art = session.get(ArtifactModel, v1["artifact_id"])
            assert v0_art is not None and v1_art is not None
            v0_path = fs_path(rt.joinpath(*v0_art.storage_key.split("/")))
            v1_path = fs_path(rt.joinpath(*v1_art.storage_key.split("/")))
            assert v0_art.sha256 == expected_v0_sha
            assert v0_path.read_bytes() == csv_payload
            assert v1_path.read_bytes().startswith(b"PAR1")

            con = duckdb.connect(":memory:")
            try:
                rows = con.execute(
                    "SELECT region, units, revenue FROM read_parquet(?) ORDER BY region",
                    [v1_path.as_posix()],
                ).fetchall()
                assert rows == [("North", 12, 120.5), ("South", 8, 80.0)]
            finally:
                con.close()
    finally:
        engine.dispose()


def test_xlsx_multisheet_inspection_selection_v1_ingestion_and_v0_immutability(
    tmp_path: Path,
) -> None:
    """Verify multi-sheet XLSX keeps V0 immutable across worksheet inspection and V1 creation."""
    db_url, rt, settings = _boot_app(tmp_path)
    xlsx_bytes = _make_xlsx_bytes(
        {
            "Overview": [["Report", "Q4"], ["Owner", "Ops"]],
            "Summary": [["Total", 999]],
            "Transactions": [
                ["Metadata banner row", None, None],
                ["sku", "qty", "price"],
                ["A100", 5, 19.5],
                ["B200", 3, 42.0],
            ],
        }
    )
    v0_sha = hashlib.sha256(xlsx_bytes).hexdigest()

    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, name="XLSX Pipeline")
        up = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=_VALID_ORIGIN,
            files={
                "file": (
                    "workbook.xlsx",
                    io.BytesIO(xlsx_bytes),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert up.status_code == 201, up.text
        ds = up.json()
        assert ds["source_format"] == "xlsx"
        assert ds["status"] == "pending"
        assert ds["active_version_id"] is None

        sheets = client.get(f"/api/v1/datasets/{ds['id']}/worksheets")
        assert sheets.status_code == 200
        sheet_names = [s["sheet_name"] for s in sheets.json()["items"]]
        assert sheet_names == ["Overview", "Summary", "Transactions"]

        # Missing sheet fails cleanly without mutating dataset state
        bad_sel = client.post(
            f"/api/v1/datasets/{ds['id']}/worksheet-selections",
            headers=_VALID_ORIGIN,
            json={"sheet_name": "DoesNotExist", "header_row_index": 0},
        )
        assert bad_sel.status_code == 422

        sel = client.post(
            f"/api/v1/datasets/{ds['id']}/worksheet-selections",
            headers=_VALID_ORIGIN,
            json={"sheet_index": 2, "header_row_index": 1},
        )
        assert sel.status_code == 201, sel.text
        body = sel.json()
        assert body["selection"]["sheet_name"] == "Transactions"
        assert body["selection"]["sheet_index"] == 2
        assert body["selection"]["header_row_index"] == 1
        assert body["dataset"]["status"] == "active"
        assert body["dataset"]["active_version_id"] == body["version"]["id"]
        assert body["version"]["row_count"] == 2
        assert [c["name"] for c in body["version"]["columns"]] == ["sku", "qty", "price"]

    # V0 original workbook remains byte-identical on disk
    engine = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine)) as session:
            v0_art = session.get(ArtifactModel, ds["original_artifact_id"])
            assert v0_art is not None
            v0_path = fs_path(rt.joinpath(*v0_art.storage_key.split("/")))
            assert hashlib.sha256(v0_path.read_bytes()).hexdigest() == v0_sha
            assert v0_path.read_bytes() == xlsx_bytes
    finally:
        engine.dispose()


def test_malicious_and_invalid_uploads_rejected_with_zero_residual_records(
    tmp_path: Path,
) -> None:
    """Verify XXE, macro, zip-bomb, disguised magic bytes, CSRF, size, and dimension guards."""
    _db_url, _rt, settings = _boot_app(
        tmp_path,
        max_upload_size_mb=1,
        max_dataset_rows=4,
        max_dataset_columns=3,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, name="Security Checks")

        # 1. Cross-origin / cross-site upload blocked cleanly (403)
        evil_origin = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers={"Origin": "https://evil.example"},
            files={"file": ("ok.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")},
        )
        assert evil_origin.status_code == 403

        # 2. Non-upload endpoints continue rejecting multipart/form-data (415)
        multipart_proj = client.post(
            "/api/v1/projects",
            headers=_VALID_ORIGIN,
            files={"name": (None, "should-fail")},
        )
        assert multipart_proj.status_code == 415

        # 3. Disallowed extensions (.xlsm, .exe) & bad media type -> 415
        for fname in ("macro.xlsm", "payload.exe", "evil.csv.xls"):
            r = client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": (fname, io.BytesIO(b"a,b\n1,2\n"), "application/octet-stream")},
            )
            assert r.status_code == 415

        # 4. Empty, NUL-byte, bad UTF-8, header-only, and binary disguised as .csv -> 422
        for payload in (
            b"",
            b"col\n",
            b"a,b\n1,\x002\n",
            b"\xff\xfe\xfd",
            b"PK\x03\x04fakezip",
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1fakeole",
        ):
            r = client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("bad.csv", io.BytesIO(payload), "text/csv")},
            )
            assert r.status_code == 422

        # 5. Row cap (max_dataset_rows=4) and Column cap (max_dataset_columns=3) -> 422
        too_many_rows = b"a,b\n1,2\n3,4\n5,6\n7,8\n9,10\n"
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("rows.csv", io.BytesIO(too_many_rows), "text/csv")},
            ).status_code
            == 422
        )
        too_many_cols = b"c1,c2,c3,c4\n1,2,3,4\n"
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("cols.csv", io.BytesIO(too_many_cols), "text/csv")},
            ).status_code
            == 422
        )

        # 6. Upload exceeding 1 MiB max_upload_size_mb -> 413
        oversized = b"a,b\n" + (b"1,2\n" * 300_000)
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("huge.csv", io.BytesIO(oversized), "text/csv")},
            ).status_code
            == 413
        )

        # 7. XLSX with VBA macro binary, external link, XXE DTD, or zip-bomb ratio -> 422
        base_xlsx = _make_xlsx_bytes({"Data": [["a", "b"], [1, 2]]})

        # Macro vbaProject.bin injection
        buf_macro = io.BytesIO(base_xlsx)
        with zipfile.ZipFile(buf_macro, "a") as zf:
            zf.writestr("xl/vbaProject.bin", b"macro-payload")
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("macro.xlsx", io.BytesIO(buf_macro.getvalue()), "application/zip")},
            ).status_code
            == 422
        )

        # XXE DOCTYPE/ENTITY inside xl/workbook.xml
        xxe_buf = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(base_xlsx), "r") as zin,
            zipfile.ZipFile(xxe_buf, "w") as zout,
        ):
            for info in zin.infolist():
                data = zin.read(info.filename)
                if info.filename == "xl/workbook.xml":
                    data = b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><workbook/>'
                zout.writestr(info.filename, data)
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("xxe.xlsx", io.BytesIO(xxe_buf.getvalue()), "application/zip")},
            ).status_code
            == 422
        )

        # Zip bomb high compression ratio (> 100:1 on > 64 KiB XML entry)
        bomb_buf = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(base_xlsx), "r") as zin,
            zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout,
        ):
            for info in zin.infolist():
                zout.writestr(info.filename, zin.read(info.filename))
            zout.writestr(
                "xl/sharedStrings.xml", b"<sst>" + (b" " * (20 * 1024 * 1024)) + b"</sst>"
            )
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("bomb.xlsx", io.BytesIO(bomb_buf.getvalue()), "application/zip")},
            ).status_code
            == 422
        )

        # Verify ZERO failed uploads left datasets behind!
        final_list = client.get(f"/api/v1/projects/{project_id}/datasets")
        assert final_list.status_code == 200
        assert final_list.json()["items"] == []


def test_cross_tenant_dataset_isolation_conceals_all_resources(tmp_path: Path) -> None:
    """Verify User B cannot access or mutate User A datasets, worksheets, or versions."""
    db_url, _rt, settings = _boot_app(tmp_path)
    app_a = create_app(settings)
    xlsx_bytes = _make_xlsx_bytes({"SheetA": [["x", "y"], [1, 2]]})

    with TestClient(app_a) as client_a:
        proj_a = _create_project(client_a, name="Tenant A Proj")
        up = client_a.post(
            f"/api/v1/projects/{proj_a}/datasets",
            headers=_VALID_ORIGIN,
            files={"file": ("tenant_a.xlsx", io.BytesIO(xlsx_bytes), "application/zip")},
        )
        assert up.status_code == 201
        ds_a_id = up.json()["id"]
        sel = client_a.post(
            f"/api/v1/datasets/{ds_a_id}/worksheet-selections",
            headers=_VALID_ORIGIN,
            json={"sheet_index": 0, "header_row_index": 0},
        )
        assert sel.status_code == 201
        ver_a_id = sel.json()["version"]["id"]

    # Provision second tenant User B + Workspace B
    u_b = str(uuid.uuid4())
    w_b = str(uuid.uuid4())
    now = datetime.now(UTC)
    engine = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine)) as session:
            session.add(
                UserModel(
                    id=u_b,
                    status="active",
                    display_name="User B",
                    email=None,
                    row_version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.add(
                UserIdentityModel(
                    id=str(uuid.uuid4()),
                    user_id=u_b,
                    issuer="local-dev",
                    subject="sub-b",
                    auth_method="development_loopback",
                    is_primary=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.add(
                WorkspaceModel(
                    id=w_b,
                    owner_user_id=u_b,
                    name="Workspace B",
                    status="active",
                    row_version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
    finally:
        engine.dispose()

    user_b_provider = _TestIdentityProvider(
        issuer="local-dev", subject="sub-b", user_id_hint=None, workspace_context_id=w_b
    )
    app_b = create_app(settings, identity_provider=user_b_provider)
    with TestClient(app_b) as client_b:
        assert (
            client_b.post(
                f"/api/v1/projects/{proj_a}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("sneak.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")},
            ).status_code
            == 404
        )
        assert client_b.get(f"/api/v1/projects/{proj_a}/datasets").status_code == 404
        assert client_b.get(f"/api/v1/datasets/{ds_a_id}").status_code == 404
        assert client_b.get(f"/api/v1/datasets/{ds_a_id}/worksheets").status_code == 404
        assert (
            client_b.post(
                f"/api/v1/datasets/{ds_a_id}/worksheet-selections",
                headers=_VALID_ORIGIN,
                json={"sheet_index": 0, "header_row_index": 0},
            ).status_code
            == 404
        )
        assert client_b.get(f"/api/v1/datasets/{ds_a_id}/versions").status_code == 404
        assert client_b.get(f"/api/v1/dataset-versions/{ver_a_id}").status_code == 404


def test_dataset_pagination_external_links_traversal_and_duplicate_columns(
    tmp_path: Path,
) -> None:
    """Verify cursor pagination, ZIP traversal/externalLinks rejection, and duplicate headers."""
    _db_url, _rt, settings = _boot_app(tmp_path)
    app = create_app(settings)
    base_xlsx = _make_xlsx_bytes({"S1": [["metric", "metric"], [10, 20]]})

    with TestClient(app) as client:
        project_id = _create_project(client, name="Edge Coverage")

        # ZIP traversal path inside XLSX rejected
        trav_buf = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(base_xlsx), "r") as zin,
            zipfile.ZipFile(trav_buf, "w") as zout,
        ):
            for info in zin.infolist():
                zout.writestr(info.filename, zin.read(info.filename))
            zout.writestr("../escape.txt", b"bad")
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("trav.xlsx", io.BytesIO(trav_buf.getvalue()), "application/zip")},
            ).status_code
            == 422
        )

        # XLSX externalLinks member rejected
        ext_buf = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(base_xlsx), "r") as zin,
            zipfile.ZipFile(ext_buf, "w") as zout,
        ):
            for info in zin.infolist():
                zout.writestr(info.filename, zin.read(info.filename))
            zout.writestr("xl/externalLinks/externalLink1.xml", b"<externalLink/>")
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/datasets",
                headers=_VALID_ORIGIN,
                files={"file": ("ext.xlsx", io.BytesIO(ext_buf.getvalue()), "application/zip")},
            ).status_code
            == 422
        )

        # Duplicate headers in CSV deterministically disambiguated (`metric`, `metric__2`)
        up_dup = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=_VALID_ORIGIN,
            files={"file": ("dup.csv", io.BytesIO(b"metric,metric\n10,20\n"), "text/csv")},
        )
        assert up_dup.status_code == 201
        ver = client.get(f"/api/v1/dataset-versions/{up_dup.json()['active_version_id']}")
        assert ver.status_code == 200
        assert [c["name"] for c in ver.json()["columns"]] == ["metric", "metric__2"]

        # Upload a second dataset to exercise cursor pagination (limit=1)
        up2 = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=_VALID_ORIGIN,
            files={"file": ("second.xlsx", io.BytesIO(base_xlsx), "application/zip")},
        )
        assert up2.status_code == 201
        # Select sheet by explicit sheet_name cleanly
        sel = client.post(
            f"/api/v1/datasets/{up2.json()['id']}/worksheet-selections",
            headers=_VALID_ORIGIN,
            json={"sheet_name": "S1", "header_row_index": 0},
        )
        assert sel.status_code == 201

        page1 = client.get(f"/api/v1/projects/{project_id}/datasets?limit=1")
        assert page1.status_code == 200
        assert page1.json()["has_more"] is True
        assert page1.json()["cursor"] is not None
        page2 = client.get(
            f"/api/v1/projects/{project_id}/datasets?limit=1&cursor={page1.json()['cursor']}"
        )
        assert page2.status_code == 200
        assert page2.json()["has_more"] is False
        assert {page1.json()["items"][0]["id"], page2.json()["items"][0]["id"]} == {
            up_dup.json()["id"],
            up2.json()["id"],
        }


def test_chunked_upload_limit_concurrent_worksheets_and_interrupted_v0_v1_cleanup(
    tmp_path: Path,
) -> None:
    """Verify chunked limits, concurrent worksheet selection, and interrupted cleanup."""
    db_url, rt, settings = _boot_app(tmp_path, max_upload_size_mb=1)
    app = create_app(settings)

    # 1. Streamed chunked upload without Content-Length exceeding cap aborts mid-stream with 413
    async def _run_chunked_overflow() -> int:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1:8000"
            ) as aclient:
                proj = await aclient.post(
                    "/api/v1/projects",
                    headers=_VALID_ORIGIN,
                    json={
                        "name": "Chunked Guard",
                        "business_objective": "Obj",
                        "domain": "general",
                    },
                )
                assert proj.status_code == 201
                pid = proj.json()["id"]

                async def _giant_multipart_stream():
                    yield (
                        b"--bound123\r\n"
                        b'Content-Disposition: form-data; name="file"; filename="big.csv"\r\n'
                        b"Content-Type: text/csv\r\n\r\na,b\n"
                    )
                    chunk = b"1,2\n" * 65536  # ~256 KiB per yield
                    for _ in range(10):
                        yield chunk
                    yield b"\r\n--bound123--\r\n"

                resp = await aclient.post(
                    f"/api/v1/projects/{pid}/datasets",
                    headers={
                        **_VALID_ORIGIN,
                        "Content-Type": "multipart/form-data; boundary=bound123",
                    },
                    content=_giant_multipart_stream(),
                )
                return resp.status_code

    assert anyio.run(_run_chunked_overflow) == 413

    # 2. Interrupted V0 -> V1 CSV ingestion (e.g. V1 commit failure) leaves ZERO DB or disk residue
    with TestClient(app) as client:
        project_id = _create_project(client, name="Cleanup & Concurrency")
        storage_svc = app.state.storage_lifecycle_service

        def _fail_commit(*_args: object, **_kwargs: object) -> object:
            raise RuntimeError("Simulated interruption before V0/V1 DB commit")

        orig_commit = storage_svc.commit_csv_v0_and_v1
        storage_svc.commit_csv_v0_and_v1 = _fail_commit
        try:
            with pytest.raises(RuntimeError, match="Simulated interruption"):
                client.post(
                    f"/api/v1/projects/{project_id}/datasets",
                    headers=_VALID_ORIGIN,
                    files={"file": ("interrupted.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")},
                )
        finally:
            storage_svc.commit_csv_v0_and_v1 = orig_commit

        assert client.get(f"/api/v1/projects/{project_id}/datasets").json()["items"] == []

        # 3. Concurrent XLSX worksheet selection requests serialize cleanly without conflicts
        xlsx_bytes = _make_xlsx_bytes(
            {
                "SheetOne": [["col1", "col2"], [1, 2]],
                "SheetTwo": [["colA", "colB"], ["x", "y"]],
            }
        )
        up_xlsx = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=_VALID_ORIGIN,
            files={"file": ("concurrent.xlsx", io.BytesIO(xlsx_bytes), "application/zip")},
        )
        assert up_xlsx.status_code == 201
        ds_id = up_xlsx.json()["id"]

        barrier = threading.Barrier(2)
        results: list[int] = []
        r_lock = threading.Lock()

        def _select_sheet(idx: int) -> None:
            barrier.wait(timeout=5.0)
            resp = client.post(
                f"/api/v1/datasets/{ds_id}/worksheet-selections",
                headers=_VALID_ORIGIN,
                json={"sheet_index": idx, "header_row_index": 0},
            )
            with r_lock:
                results.append(resp.status_code)

        t0 = threading.Thread(target=_select_sheet, args=(0,))
        t1 = threading.Thread(target=_select_sheet, args=(1,))
        t0.start()
        t1.start()
        t0.join(timeout=10.0)
        t1.join(timeout=10.0)
        assert results == [201, 201]

        vers = client.get(f"/api/v1/datasets/{ds_id}/versions").json()["items"]
        assert [v["version_number"] for v in vers] == [1, 2]
        detail = client.get(f"/api/v1/datasets/{ds_id}").json()
        assert detail["row_version"] == 3
        assert detail["status"] == "active"

    # Verify interrupted V0/V1 left zero artifacts on disk
    from analystflow.repositories.storage_models import CreationIntentModel

    engine = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine)) as session:
            aborted_or_orphaned = (
                session.query(CreationIntentModel)
                .filter(CreationIntentModel.state.in_(("orphaned", "aborted")))
                .all()
            )
            assert len(aborted_or_orphaned) == 2
            for row in aborted_or_orphaned:
                assert not (rt.joinpath(*row.target_storage_key.split("/"))).exists()
    finally:
        engine.dispose()
