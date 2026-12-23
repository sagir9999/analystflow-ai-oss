"""Phase 4.5 dataset profiling, data quality, PII redaction, durable jobs, and 0005 tests."""

from __future__ import annotations

import hashlib
import io
import json
import math
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import inspect, select, update

from analystflow.core.config import Settings, get_repo_root
from analystflow.domain.identity import IdentityPrincipal, IdentityRequestContext
from analystflow.infrastructure.database import (
    Base,
    create_database_engine,
    create_session_factory,
    downgrade_database,
    get_applied_revision,
    session_scope,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.profiling_models import DatasetProfileModel, JobModel
from analystflow.repositories.profiling_repository import ProfilingRepository
from analystflow.repositories.storage_models import ArtifactModel
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.tabular_profiler import profile_parquet_file
from analystflow.services.workspace_bootstrap import provision_development_workspace
from analystflow.storage.keys import fs_path

pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.regression]

_VALID_ORIGIN = {"Origin": "http://127.0.0.1:3000"}


class _TestIdentityProvider:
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
            raise PermissionError("Unexpected auth header.")
        return IdentityPrincipal(
            issuer=self._issuer,
            subject=self._subject,
            auth_mode="development_loopback",
            internal_user_id_hint=self._user_id_hint,
            workspace_context_id=self._workspace_context_id,
        )


def _boot_app(tmp_path: Path) -> tuple[str, Path, Settings]:
    rt = tmp_path / "rt"
    db_file = tmp_path / "AnalystFlowAI" / "database" / "prof_phase45.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    settings = Settings(
        app_env="test",
        local_runtime_root=str(rt),
        database_url=SecretStr(db_url),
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


def _create_project_and_upload_csv(
    client: TestClient, *, csv_bytes: bytes, filename: str
) -> tuple[str, str, str, str]:
    proj = client.post(
        "/api/v1/projects",
        headers=_VALID_ORIGIN,
        json={
            "name": f"Profile Proj {filename}",
            "business_objective": "Verify dataset profiling & quality",
            "domain": "general",
        },
    )
    assert proj.status_code == 201
    project_id = str(proj.json()["id"])

    up = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=_VALID_ORIGIN,
        files={"file": (filename, io.BytesIO(csv_bytes), "text/csv")},
    )
    assert up.status_code == 201, up.text
    ds = up.json()
    return project_id, str(ds["id"]), str(ds["active_version_id"]), str(ds["original_artifact_id"])


def test_bench_001_clean_numerical_profile_parity_and_immutability(tmp_path: Path) -> None:
    """Verify exact BENCH-001 statistical parity, durable jobs, and V0/V1 immutability."""
    repo_root = get_repo_root()
    bench_csv = (
        repo_root / "benchmarks" / "fixtures" / "bench_001_clean_numerical.csv"
    ).read_bytes()
    ref = json.loads(
        (repo_root / "benchmarks" / "reference_results" / "bench_001_reference.json").read_text(
            encoding="utf-8"
        )
    )
    expected_v0_sha = hashlib.sha256(bench_csv).hexdigest()

    db_url, rt, settings = _boot_app(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        _pid, _ds_id, v1_id, v0_art_id = _create_project_and_upload_csv(
            client, csv_bytes=bench_csv, filename="bench_001.csv"
        )

        # Before profiling, /profile and /quality fail cleanly with 404
        assert client.get(f"/api/v1/dataset-versions/{v1_id}/profile").status_code == 404
        assert client.get(f"/api/v1/dataset-versions/{v1_id}/quality").status_code == 404
        pre_schema = client.get(f"/api/v1/dataset-versions/{v1_id}/schema")
        assert pre_schema.status_code == 200
        assert pre_schema.json()["profiled"] is False

        accepted = client.post(
            f"/api/v1/dataset-versions/{v1_id}/profile-jobs",
            headers=_VALID_ORIGIN,
            json={},
        )
        assert accepted.status_code == 202, accepted.text
        job = accepted.json()["job"]
        job_id = job["id"]
        assert job["workflow_id"] is None
        assert job["dataset_version_id"] == v1_id
        assert job["status"] == "queued"

        job_status = client.get(f"/api/v1/jobs/{job_id}")
        assert job_status.status_code == 200
        assert job_status.json()["status"] == "succeeded"
        assert job_status.json()["fencing_token"] == 2
        assert job_status.json()["attempt_count"] == 1

        attempts = client.get(f"/api/v1/jobs/{job_id}/attempts")
        assert attempts.status_code == 200
        assert len(attempts.json()["items"]) == 1
        assert attempts.json()["items"][0]["status"] == "succeeded"
        assert attempts.json()["items"][0]["fencing_token"] == 2

        prof_resp = client.get(f"/api/v1/dataset-versions/{v1_id}/profile")
        assert prof_resp.status_code == 200
        prof = prof_resp.json()
        assert prof["row_count"] == 5
        assert prof["column_count"] == 4
        assert prof["exact_duplicate_rows"] == 0
        assert prof["quality_status"] == "good"

        cols_by_name = {c["name"]: c for c in prof["columns"]}
        mx = cols_by_name["metric_x"]
        ref_mx = ref["metric_x"]
        assert mx["count"] == ref_mx["count"]
        assert mx["sum"] == pytest.approx(ref_mx["sum"])
        assert mx["mean"] == pytest.approx(ref_mx["mean"])
        assert mx["median"] == pytest.approx(ref_mx["median"])
        assert mx["min_value"] == pytest.approx(ref_mx["min"])
        assert mx["max_value"] == pytest.approx(ref_mx["max"])
        assert mx["range"] == pytest.approx(ref_mx["range"])
        assert mx["population_variance"] == pytest.approx(ref_mx["population_variance"])
        assert mx["sample_variance"] == pytest.approx(ref_mx["sample_variance"])
        assert mx["population_std_dev"] == pytest.approx(ref_mx["population_std_dev"])
        assert mx["sample_std_dev"] == pytest.approx(ref_mx["sample_std_dev"])
        assert mx["outlier_count_iqr"] == 0
        assert len(mx["histogram"]) == 10

        post_schema = client.get(f"/api/v1/dataset-versions/{v1_id}/schema")
        assert post_schema.status_code == 200
        assert post_schema.json()["profiled"] is True

        qual = client.get(f"/api/v1/dataset-versions/{v1_id}/quality")
        assert qual.status_code == 200
        assert qual.json()["quality_status"] == "good"

    # Original V0 bytes remain 100% immutable
    engine = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine)) as session:
            v0_art = session.get(ArtifactModel, v0_art_id)
            assert v0_art is not None
            v0_path = fs_path(rt.joinpath(*v0_art.storage_key.split("/")))
            assert hashlib.sha256(v0_path.read_bytes()).hexdigest() == expected_v0_sha
            assert v0_path.read_bytes() == bench_csv
    finally:
        engine.dispose()


def test_bench_002_quality_edge_cases_duplicates_constants_missing_and_outliers(
    tmp_path: Path,
) -> None:
    """Verify BENCH-002 duplicates, constant-column null skewness, missingness, and IQR flags."""
    repo_root = get_repo_root()
    bench2_csv = (
        repo_root / "benchmarks" / "fixtures" / "bench_002_quality_edge_cases.csv"
    ).read_bytes()

    _db_url, _rt, settings = _boot_app(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        _pid, _ds_id, v1_id, _v0 = _create_project_and_upload_csv(
            client, csv_bytes=bench2_csv, filename="bench_002.csv"
        )
        accepted = client.post(
            f"/api/v1/dataset-versions/{v1_id}/profile-jobs", headers=_VALID_ORIGIN, json={}
        )
        assert accepted.status_code == 202

        prof = client.get(f"/api/v1/dataset-versions/{v1_id}/profile").json()
        assert prof["row_count"] == 6
        assert prof["exact_duplicate_rows"] == 1
        assert prof["duplicate_row_rate"] == pytest.approx(1 / 6)
        assert prof["rows_with_missing_count"] == 1
        assert prof["total_missing_cells"] == 1
        assert prof["constant_column_count"] == 1

        cols = {c["name"]: c for c in prof["columns"]}
        const_col = cols["constant_flag"]
        assert const_col["is_constant"] is True
        assert const_col["skewness"] is None
        assert "skewness" in const_col["undefined_explanations"]

        rev = cols["revenue_usd"]
        assert rev["missing_count"] == 1
        assert rev["outlier_count_iqr"] == 1
        assert cols["units_sold"]["outlier_count_iqr"] == 1

        qual = client.get(f"/api/v1/dataset-versions/{v1_id}/quality").json()
        assert qual["constant_columns"] == ["constant_flag"]
        assert qual["any_missingness_columns"] == ["revenue_usd"]
        assert qual["outlier_iqr_columns"] == ["revenue_usd", "units_sold"]
        assert qual["exact_duplicate_rows"] == 1
        assert qual["quality_status"] == "warnings"
        # Strict JSON finite guarantee: no NaN/Infinity strings
        raw_text = json.dumps(prof)
        assert "NaN" not in raw_text and "Infinity" not in raw_text


def test_pii_redaction_empty_ambiguity_temporal_n1_and_10k_benchmark(
    tmp_path: Path,
) -> None:
    """Verify PII masking, empty/ambiguity/temporal/n=1 edge cases, and 10k x 20 SLA."""
    # Build rich edge-case Parquet directly for fast isolated profiler check + upload check
    rows = []
    for i in range(25):
        rows.append(
            {
                "contact_email": f"analyst{i}@example.test",
                "pan_col": "4111111111111111",
                "numeric_text": str(100 + i),
                "all_null": None,
                "mostly_null": None if i < 20 else "ok",
                "high_card": f"code_{i:04d}",
                "event_date": pd.Timestamp("2026-12-01T00:00:00Z") + pd.Timedelta(days=i),
                "flag": (i % 2 == 0),
                "extreme_metric": 10.0 if i < 24 else 10000.0,
            }
        )
    df = pd.DataFrame(rows)
    pq_path = tmp_path / "edge_cases.parquet"
    import duckdb

    con = duckdb.connect(":memory:")
    try:
        con.register("df", df)
        copy_sql = "COPY df TO '" + pq_path.as_posix() + "' (FORMAT PARQUET)"
        con.execute(copy_sql)
    finally:
        con.close()

    computed = profile_parquet_file(pq_path)
    cols = {c.name: c for c in computed.columns}
    assert cols["contact_email"].potential_pii is True
    assert "email" in cols["contact_email"].pii_categories
    assert cols["contact_email"].top_values_redacted is True
    assert cols["contact_email"].top_values == []

    assert cols["pan_col"].potential_pii is True
    assert "payment_card" in cols["pan_col"].pii_categories
    assert cols["pan_col"].top_values_redacted is True

    assert cols["numeric_text"].type_ambiguity_flag is True
    assert cols["all_null"].is_empty is True
    assert cols["mostly_null"].name in computed.high_missingness_columns
    assert cols["high_card"].is_high_cardinality is True
    assert cols["event_date"].min_timestamp is not None
    assert cols["extreme_metric"].outlier_count_zscore == 1
    assert computed.quality_status == "issues_detected"

    # Single-observation numeric n=1 -> sample_variance/std_dev/skewness safely None
    n1_pq = tmp_path / "n1.parquet"
    con = duckdb.connect(":memory:")
    try:
        n1_sql = "COPY (SELECT 42 AS only_val) TO '" + n1_pq.as_posix() + "' (FORMAT PARQUET)"
        con.execute(n1_sql)
    finally:
        con.close()
    n1_prof = profile_parquet_file(n1_pq)
    c1 = n1_prof.columns[0]
    assert c1.sample_variance is None
    assert c1.sample_std_dev is None
    assert c1.skewness is None
    assert math.isclose(c1.mean or 0.0, 42.0)

    # NFR-PER-001 benchmark: 10,000 x 20 profiling completes <= 5.0s
    large_pq = tmp_path / "bench_10k_20.parquet"
    con = duckdb.connect(":memory:")
    try:
        select_cols = ", ".join(
            [f"(i % {10 + idx})::DOUBLE AS num_{idx}" for idx in range(15)]
            + [f"'cat_' || (i % {5 + idx}) AS cat_{idx}" for idx in range(5)]
        )
        large_sql = (
            f"COPY (SELECT {select_cols} FROM range(10000) AS tbl(i)) "  # noqa: S608
            f"TO '{large_pq.as_posix()}' (FORMAT PARQUET)"
        )
        con.execute(large_sql)
    finally:
        con.close()

    started = time.perf_counter()
    prof_10k = profile_parquet_file(large_pq)
    elapsed = time.perf_counter() - started
    assert prof_10k.row_count == 10000
    assert prof_10k.column_count == 20
    assert elapsed <= 5.0, f"10k x 20 profiling exceeded 5.0s SLA: {elapsed:.2f}s"


def test_migration_0005_failure_fencing_and_cross_tenant_isolation(tmp_path: Path) -> None:
    """Verify 0004<->0005 migration, failed job/fencing safety, and tenant isolation."""
    # 1. Sequential upgrade 0004 -> 0005 -> 0004 -> 0005 + ORM metadata parity
    mig_db = tmp_path / "mig0005.db"
    mig_url = f"sqlite:///{mig_db.as_posix()}"
    upgrade_database(mig_url, "0004_storage_metadata_foundation")
    upgrade_database(mig_url)
    eng = create_database_engine(mig_url)
    try:
        assert get_applied_revision(eng) == "0009_ai_usage_budget_conversation_foundation"
        with eng.connect() as conn:
            assert {"jobs", "job_attempts", "dataset_profiles"}.issubset(
                set(inspect(conn).get_table_names())
            )
            assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
    finally:
        eng.dispose()
    downgrade_database(mig_url, "0004_storage_metadata_foundation")
    eng = create_database_engine(mig_url)
    try:
        with eng.connect() as conn:
            assert "dataset_profiles" not in set(inspect(conn).get_table_names())
    finally:
        eng.dispose()

    # 2. Failed profiling job (deleted physical V1 file) fails safely without leaking host paths
    db_url, rt, settings = _boot_app(tmp_path)
    app_a = create_app(settings)
    with TestClient(app_a) as client_a:
        _pid, _ds_id, v1_id, _v0 = _create_project_and_upload_csv(
            client_a, csv_bytes=b"x,y\n1,2\n3,4\n", filename="ok.csv"
        )
        ok_acc = client_a.post(
            f"/api/v1/dataset-versions/{v1_id}/profile-jobs", headers=_VALID_ORIGIN, json={}
        )
        assert ok_acc.status_code == 202
        ok_job_id = ok_acc.json()["job"]["id"]

        # Stale fencing token check directly at repository boundary
        engine = create_database_engine(db_url)
        try:
            with session_scope(create_session_factory(engine)) as session:
                stale = ProfilingRepository(session).mark_job_succeeded(
                    job_id=ok_job_id,
                    workspace_id=settings.dev_workspace_id,
                    expected_fencing_token=999,
                    now=datetime.now(UTC),
                )
                assert stale is False
        finally:
            engine.dispose()

        # Upload a second CSV, remove its V1 parquet file cleanly to force runtime job failure
        _p2, _d2, fail_v1_id, _v02 = _create_project_and_upload_csv(
            client_a, csv_bytes=b"a,b\n5,6\n", filename="missing_pq.csv"
        )
        v1_art_id = client_a.get(f"/api/v1/dataset-versions/{fail_v1_id}").json()["artifact_id"]
        engine = create_database_engine(db_url)
        try:
            with session_scope(create_session_factory(engine)) as session:
                art = session.get(ArtifactModel, v1_art_id)
                assert art is not None
                fs_path(rt.joinpath(*art.storage_key.split("/"))).unlink()
        finally:
            engine.dispose()

        fail_acc = client_a.post(
            f"/api/v1/dataset-versions/{fail_v1_id}/profile-jobs", headers=_VALID_ORIGIN, json={}
        )
        assert fail_acc.status_code == 202
        fail_job = client_a.get(f"/api/v1/jobs/{fail_acc.json()['job']['id']}")
        assert fail_job.status_code == 200
        assert fail_job.json()["status"] == "failed"
        assert fail_job.json()["error_code"] == "STORAGE_OBJECT_NOT_FOUND"
        assert str(tmp_path) not in fail_job.text

    # 3. Cross-tenant User B cannot read or enqueue profiling on User A resources (404)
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

    app_b = create_app(
        settings,
        identity_provider=_TestIdentityProvider(
            issuer="local-dev", subject="sub-b", workspace_context_id=w_b
        ),
    )
    with TestClient(app_b) as client_b:
        assert client_b.get(f"/api/v1/dataset-versions/{v1_id}/schema").status_code == 404
        assert (
            client_b.post(
                f"/api/v1/dataset-versions/{v1_id}/profile-jobs", headers=_VALID_ORIGIN, json={}
            ).status_code
            == 404
        )
        assert client_b.get(f"/api/v1/dataset-versions/{v1_id}/profile").status_code == 404
        assert client_b.get(f"/api/v1/dataset-versions/{v1_id}/quality").status_code == 404
        assert client_b.get(f"/api/v1/jobs/{ok_job_id}").status_code == 404
        assert client_b.get(f"/api/v1/jobs/{ok_job_id}/attempts").status_code == 404


def test_reprofile_updates_existing_profile_and_preserves_prior_job(tmp_path: Path) -> None:
    """Verify upsert_profile updates existing row cleanly when a version is re-profiled."""
    db_url, _rt, settings = _boot_app(tmp_path)
    fixture_csv = (
        get_repo_root() / "benchmarks" / "fixtures" / "bench_001_clean_numerical.csv"
    ).read_bytes()

    with TestClient(create_app(settings)) as client:
        _pid, _ds_id, v1_id, _orig_id = _create_project_and_upload_csv(
            client, csv_bytes=fixture_csv, filename="reprofile.csv"
        )

        first_acc = client.post(
            f"/api/v1/dataset-versions/{v1_id}/profile-jobs", headers=_VALID_ORIGIN, json={}
        )
        assert first_acc.status_code == 202
        first_job_id = str(first_acc.json()["job"]["id"])
        first_profile = client.get(f"/api/v1/dataset-versions/{v1_id}/profile")
        assert first_profile.status_code == 200
        first_profile_id = str(first_profile.json()["id"])
        assert first_profile.json()["job_id"] == first_job_id

        second_acc = client.post(
            f"/api/v1/dataset-versions/{v1_id}/profile-jobs", headers=_VALID_ORIGIN, json={}
        )
        assert second_acc.status_code == 202
        second_job_id = str(second_acc.json()["job"]["id"])
        assert second_job_id != first_job_id

        second_profile = client.get(f"/api/v1/dataset-versions/{v1_id}/profile")
        assert second_profile.status_code == 200
        assert second_profile.json()["id"] == first_profile_id
        assert second_profile.json()["job_id"] == second_job_id

        first_job = client.get(f"/api/v1/jobs/{first_job_id}")
        second_job = client.get(f"/api/v1/jobs/{second_job_id}")
        assert first_job.status_code == 200 and first_job.json()["status"] == "succeeded"
        assert second_job.status_code == 200 and second_job.json()["status"] == "succeeded"

    engine = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine)) as session:
            rows = list(
                session.scalars(
                    select(DatasetProfileModel).where(
                        DatasetProfileModel.dataset_version_id == v1_id
                    )
                ).all()
            )
            assert len(rows) == 1
            assert rows[0].id == first_profile_id
            assert rows[0].job_id == second_job_id
    finally:
        engine.dispose()


def test_stale_fencing_token_blocks_success_and_failure_overwrites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify stale workers cannot overwrite job state or attempt error codes on either path."""
    import analystflow.services.profiling_service as profiling_service_mod

    db_url, _rt, settings = _boot_app(tmp_path)
    fixture_csv = (
        get_repo_root() / "benchmarks" / "fixtures" / "bench_001_clean_numerical.csv"
    ).read_bytes()

    real_profile_parquet = profiling_service_mod.profile_parquet_file

    def _bump_fencing_token(job_id: str) -> None:
        eng = create_database_engine(db_url)
        try:
            with session_scope(create_session_factory(eng)) as session:
                session.execute(
                    update(JobModel)
                    .where(JobModel.id == job_id)
                    .values(fencing_token=JobModel.fencing_token + 1)
                )
        finally:
            eng.dispose()

    app = create_app(settings)
    with TestClient(app) as client:
        _pid, _ds_id, v1_id, _orig_id = _create_project_and_upload_csv(
            client, csv_bytes=fixture_csv, filename="fencing.csv"
        )

        # 1. Stale worker finishes profiling cleanly but loses fencing ownership before commit.
        active_job_id: dict[str, str] = {}

        def _fenced_success(parquet_path: Path):
            _bump_fencing_token(active_job_id["id"])
            return real_profile_parquet(parquet_path)

        monkeypatch.setattr(profiling_service_mod, "profile_parquet_file", _fenced_success)
        service = app.state.profiling_service
        ok_accepted = service.enqueue_profile_job(
            _dev_user(db_url),
            dataset_version_id=v1_id,
        )
        ok_job_id = ok_accepted.job.id
        active_job_id["id"] = ok_job_id
        service.execute_profile_job(
            job_id=ok_job_id,
            workspace_id=ok_accepted.job.workspace_id,
        )

        ok_job = client.get(f"/api/v1/jobs/{ok_job_id}")
        assert ok_job.status_code == 200
        assert ok_job.json()["status"] == "running"
        assert ok_job.json()["fencing_token"] == 3
        assert client.get(f"/api/v1/dataset-versions/{v1_id}/profile").status_code == 404

        ok_attempts = client.get(f"/api/v1/jobs/{ok_job_id}/attempts")
        assert ok_attempts.status_code == 200
        assert ok_attempts.json()["items"][0]["status"] == "failed"
        assert ok_attempts.json()["items"][0]["error_code"] == "STALE_FENCING_TOKEN"

        # 2. Stale worker hits an error after losing fencing ownership before failure commit.
        def _fenced_failure(_parquet_path: Path):
            _bump_fencing_token(active_job_id["id"])
            raise RuntimeError("boom after fencing loss")

        monkeypatch.setattr(profiling_service_mod, "profile_parquet_file", _fenced_failure)
        fail_accepted = service.enqueue_profile_job(
            _dev_user(db_url),
            dataset_version_id=v1_id,
        )
        fail_job_id = fail_accepted.job.id
        active_job_id["id"] = fail_job_id
        service.execute_profile_job(
            job_id=fail_job_id,
            workspace_id=fail_accepted.job.workspace_id,
        )

        fail_job = client.get(f"/api/v1/jobs/{fail_job_id}")
        assert fail_job.status_code == 200
        assert fail_job.json()["status"] == "running"
        assert fail_job.json()["fencing_token"] == 3
        assert fail_job.json()["error_code"] is None

        fail_attempts = client.get(f"/api/v1/jobs/{fail_job_id}/attempts")
        assert fail_attempts.status_code == 200
        assert fail_attempts.json()["items"][0]["status"] == "failed"
        assert fail_attempts.json()["items"][0]["error_code"] == "STALE_FENCING_TOKEN"
        assert "fencing ownership" in fail_attempts.json()["items"][0]["error_detail"]


def _dev_user(db_url: str):
    from analystflow.domain.identity import AuthenticatedUser

    engine = create_database_engine(db_url)
    try:
        with session_scope(create_session_factory(engine)) as session:
            ws = session.scalars(select(WorkspaceModel)).first()
            assert ws is not None
            return AuthenticatedUser(
                user_id=ws.owner_user_id,
                issuer="local-dev",
                subject="local-dev-analyst",
                display_name="Local Development Analyst",
                status="active",
                auth_mode="development_loopback",
                configured_workspace_id=ws.id,
            )
    finally:
        engine.dispose()
