"""Phase 4.8 final review verification: numerical edge cases, bounds, races, 0005->0006, JCS."""

from __future__ import annotations

import io
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import duckdb
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import inspect, text

from analystflow.core.config import Settings
from analystflow.core.errors import DatasetValidationError, ValidationAppError
from analystflow.domain.preprocessing import (
    CastTypeStep,
    EncodeCategoricalStep,
    ImputeMeanStep,
    ImputeMedianStep,
    ImputeModeStep,
    MaterialityTier,
    NormalizeCategoriesStep,
    NormalizeDatesStep,
    OutlierIqrStep,
    OutlierTreatmentStep,
    OutlierZscoreStep,
)
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    downgrade_database,
    get_applied_revision,
    session_scope,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.preprocessing_models import (
    ApprovalDecisionModel,
    TransformationExecutionModel,
)
from analystflow.repositories.profiling_models import JobModel
from analystflow.repositories.profiling_repository import ProfilingRepository
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.preprocessing_engine import (
    dataframe_to_parquet_bytes,
    evaluate_preprocessing_recipe,
)
from analystflow.services.workspace_bootstrap import provision_development_workspace

pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.regression]

_ORIGIN = {"Origin": "http://127.0.0.1:3000"}


def _write_pq(tmp_path: Path, df: pd.DataFrame, name: str = "fx.parquet") -> Path:
    path = tmp_path / name
    con = duckdb.connect(":memory:")
    try:
        con.register("t", df)
        con.execute(f"COPY t TO '{path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()
    return path


def _boot_db(tmp_path: Path) -> tuple[str, Settings]:
    db_file = tmp_path / "AnalystFlowAI" / "database" / "rev48.db"
    rt = tmp_path / "rt"
    db_url = f"sqlite:///{db_file.as_posix()}"
    settings = Settings(
        app_env="test",
        local_runtime_root=str(rt),
        database_url=SecretStr(db_url),
    )
    upgrade_database(db_url)
    eng = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine=eng)
        provision_development_identity(sf, settings)
        provision_development_workspace(sf, settings)
    finally:
        eng.dispose()
    return db_url, settings


def test_numerical_edge_cases_all_null_zero_var_mixed_types_and_collision_guard(
    tmp_path: Path,
) -> None:
    """Cover all-null, zero-variance, fractional casts, flag collisions, and category ops."""
    df = pd.DataFrame(
        {
            "all_null_num": pd.Series([None, None, None, None], dtype="float64"),
            "all_null_cat": pd.Series([None, None, None, None], dtype="object"),
            "const_num": [7.0, 7.0, 7.0, 7.0],
            "mixed_int": ["1.9", "2.0", "oops", "4.0"],
            "mixed_bool": ["yes", "NO", "maybe", "1"],
            "iso_ts": ["2026-01-01 12:30:00Z", "bad", "2026-01-03 08:00:00Z", None],
            "cat_norm": [" Alpha ", "BETA", "alpha", "Gamma"],
            "x": [1.0, 2.0, 3.0, 4.0],
            "x__outlier_iqr": [99, 98, 97, 96],
        }
    )
    pq = _write_pq(tmp_path, df)

    res = evaluate_preprocessing_recipe(
        pq,
        steps=[
            ImputeMeanStep(column="all_null_num"),
            ImputeMedianStep(column="all_null_num"),
            ImputeModeStep(column="all_null_cat"),
            OutlierIqrStep(column="const_num"),
            OutlierZscoreStep(column="const_num"),
            OutlierTreatmentStep(column="const_num", method="drop_iqr"),
            CastTypeStep(column="mixed_int", target_type="integer"),
            CastTypeStep(column="mixed_int", target_type="string"),
            CastTypeStep(column="mixed_bool", target_type="boolean"),
            NormalizeDatesStep(column="iso_ts", output_format="iso_timestamp"),
            NormalizeCategoriesStep(column="cat_norm", operation="uppercase"),
            NormalizeCategoriesStep(
                column="cat_norm",
                operation="synonym_map",
                synonym_map={" ALPHA ": "A", "BETA": "B"},
            ),
        ],
        max_rows=100_000,
        max_columns=100,
    )
    assert res.rows_before == 4 and res.rows_after == 4
    assert bool(cast(Any, res.output_df["all_null_num"].isna().all()))
    assert bool(cast(Any, res.output_df["all_null_cat"].isna().all()))
    assert res.output_df["const_num__outlier_iqr"].tolist() == [False] * 4
    assert res.output_df["const_num__outlier_zscore"].tolist() == [False] * 4
    assert res.output_df["mixed_int"].iloc[0] == "1"
    assert pd.isna(res.output_df["mixed_int"].iloc[2])
    assert res.output_df["mixed_bool"].tolist()[0] is True
    assert res.output_df["mixed_bool"].tolist()[1] is False
    assert pd.isna(res.output_df["mixed_bool"].iloc[2])
    assert res.output_df["iso_ts"].iloc[0] == "2026-01-01T12:30:00Z"
    assert res.output_df["cat_norm"].iloc[0] == "A"
    assert res.materiality_tier == MaterialityTier.R3
    assert res.requires_g2 is True
    assert len(res.step_impacts) == 12
    assert any("entirely missing" in w.lower() for w in res.warnings)
    assert any("zero iqr" in w.lower() for w in res.warnings)
    assert any("zero sample sd" in w.lower() for w in res.warnings)
    assert any("truncates fractional" in w.lower() for w in res.warnings)

    # Flag-only outlier tool must refuse to overwrite existing column named `x__outlier_iqr`
    with pytest.raises(ValidationAppError, match="already exists"):
        evaluate_preprocessing_recipe(
            pq,
            steps=[OutlierIqrStep(column="x")],
            max_rows=100_000,
            max_columns=100,
        )


def test_resource_bounds_input_bytes_encoding_expansion_and_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enforce input byte cap, column expansion cap before allocation, and timeout safely."""
    df = pd.DataFrame({"c1": ["a", "b", "c", "d"], "c2": [1.0, 2.0, 3.0, 4.0]})
    pq = _write_pq(tmp_path, df)

    with pytest.raises(DatasetValidationError, match="exceeds preprocessing limit"):
        evaluate_preprocessing_recipe(
            pq,
            steps=[OutlierIqrStep(column="c2")],
            max_rows=100_000,
            max_columns=100,
            max_input_bytes=16,
        )

    with pytest.raises(DatasetValidationError, match="expand dataset beyond maximum column"):
        evaluate_preprocessing_recipe(
            pq,
            steps=[EncodeCategoricalStep(column="c1", method="one_hot", max_categories=10)],
            max_rows=100_000,
            max_columns=5,
        )

    # Deterministic cooperative timeout verification
    import analystflow.services.preprocessing_engine as eng_mod

    ticks = iter([100.0, 102.0, 102.0])
    monkeypatch.setattr(eng_mod.time, "monotonic", lambda: next(ticks))
    with pytest.raises(ValidationAppError, match="maximum allowed execution time"):
        evaluate_preprocessing_recipe(
            pq,
            steps=[OutlierIqrStep(column="c2")],
            max_rows=100_000,
            max_columns=100,
            timeout_seconds=1.0,
        )
    monkeypatch.undo()
    with pytest.raises(DatasetValidationError, match="exceeds preprocessing bounds"):
        evaluate_preprocessing_recipe(
            pq,
            steps=[OutlierIqrStep(column="c2")],
            max_rows=2,
            max_columns=100,
        )

    raw_pq = dataframe_to_parquet_bytes(df, max_rows=100_000, max_columns=100)
    assert raw_pq.startswith(b"PAR1")


def test_strict_canonical_json_middleware_rejects_duplicate_and_nfc_collisions(
    tmp_path: Path,
) -> None:
    """Actual HTTP POST bodies cannot bypass duplicate-key, NaN, or NFC collision checks."""
    _db_url, settings = _boot_db(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            headers=_ORIGIN,
            json={"name": "JCS API Guard", "business_objective": "Test strict JSON"},
        ).json()
        pid = proj["id"]

        # Duplicate JSON object key rejected at HTTP boundary
        dup_resp = client.post(
            f"/api/v1/projects/{pid}/workflows",
            headers={
                **_ORIGIN,
                "Content-Type": "application/json",
                "Idempotency-Key": f"dup-{uuid.uuid4()}",
            },
            content='{"stage": "planning_g1", "stage": "preparation_g2"}',
        )
        assert dup_resp.status_code == 422
        assert dup_resp.json()["code"] == "VALIDATION_ERROR"
        assert "Duplicate" in dup_resp.json()["detail"]

        # NaN constant rejected at HTTP boundary
        nan_resp = client.post(
            f"/api/v1/projects/{pid}/workflows",
            headers={
                **_ORIGIN,
                "Content-Type": "application/json",
                "Idempotency-Key": f"nan-{uuid.uuid4()}",
            },
            content='{"stage": "preparation_g2", "extra": NaN}',
        )
        assert nan_resp.status_code == 422
        assert nan_resp.json()["code"] == "VALIDATION_ERROR"

        wf = client.post(
            f"/api/v1/projects/{pid}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": f"wf-ok-{uuid.uuid4()}"},
            json={"stage": "preparation_g2"},
        ).json()

        # NFC normalization collision inside synonym_map rejected at HTTP boundary
        nfc_body = json.dumps(
            {
                "dataset_version_id": str(uuid.uuid4()),
                "steps": [
                    {
                        "tool_id": "preprocessing:normalize_categories",
                        "column": "region",
                        "operation": "synonym_map",
                        "synonym_map": {"cafe\u0301": "A", "caf\u00e9": "B"},
                    }
                ],
            }
        )
        nfc_resp = client.post(
            f"/api/v1/workflows/{wf['id']}/transformations",
            headers={**_ORIGIN, "Content-Type": "application/json"},
            content=nfc_body,
        )
        assert nfc_resp.status_code == 422
        assert "collision" in nfc_resp.json()["detail"].lower()


def test_concurrent_duplicate_execution_and_decision_races_independent_connections(
    tmp_path: Path,
) -> None:
    """Simultaneous executions from independent DB engines allow exactly one durable job."""
    db_url, settings = _boot_db(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            headers=_ORIGIN,
            json={"name": "Race Test", "business_objective": "Verify BEGIN IMMEDIATE races"},
        ).json()
        ds = client.post(
            f"/api/v1/projects/{proj['id']}/datasets",
            headers=_ORIGIN,
            files={"file": ("race.csv", io.BytesIO(b"x\n1\n2\n3\n4\n"), "text/csv")},
        ).json()
        wf = client.post(
            f"/api/v1/projects/{proj['id']}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": f"rwf-{uuid.uuid4()}"},
            json={"stage": "preparation_g2"},
        ).json()
        prop = client.post(
            f"/api/v1/workflows/{wf['id']}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": ds["active_version_id"],
                "steps": [{"tool_id": "preprocessing:outlier_iqr", "column": "x"}],
            },
        ).json()

        # Two simultaneous requests with DIFFERENT Idempotency-Keys: exactly one 202, one 409
        def _exec_new_key(_i: int) -> int:
            r = client.post(
                f"/api/v1/transformations/{prop['id']}/executions",
                headers={**_ORIGIN, "Idempotency-Key": f"race-k-{uuid.uuid4()}"},
                json={
                    "expected_canonical_hash": prop["canonical_hash"],
                    "expected_proposal_version": prop["proposal_version"],
                },
            )
            return r.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = sorted(pool.map(_exec_new_key, range(2)))
        assert codes == [202, 409]

        # Test all remaining G2 decision outcomes (modify_proposal, defer, cancel)
        p2 = client.post(
            f"/api/v1/workflows/{wf['id']}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": ds["active_version_id"],
                "steps": [{"tool_id": "preprocessing:drop_duplicates"}],
            },
        ).json()
        r2 = client.post(
            f"/api/v1/transformations/{p2['id']}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": f"r2-{uuid.uuid4()}"},
            json={"rationale": "Test defer and modify"},
        ).json()
        d_def = client.post(
            f"/api/v1/approval-requests/{r2['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": f"ddef-{uuid.uuid4()}"},
            json={
                "decision": "defer",
                "proposal_version": p2["proposal_version"],
                "canonical_hash": p2["canonical_hash"],
                "expected_row_version": r2["row_version"],
            },
        )
        assert d_def.status_code == 201
        r2_after = client.get(f"/api/v1/approval-requests/{r2['id']}").json()
        assert r2_after["status"] == "pending"

        d_mod = client.post(
            f"/api/v1/approval-requests/{r2['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": f"dmod-{uuid.uuid4()}"},
            json={
                "decision": "modify_proposal",
                "proposal_version": p2["proposal_version"],
                "canonical_hash": p2["canonical_hash"],
                "expected_row_version": r2_after["row_version"],
            },
        )
        assert d_mod.status_code == 201
        assert client.get(f"/api/v1/approval-requests/{r2['id']}").json()["status"] == "superseded"

        # Cancel path
        p3 = client.post(
            f"/api/v1/workflows/{wf['id']}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": ds["active_version_id"],
                "steps": [{"tool_id": "preprocessing:drop_duplicates", "keep": "last"}],
            },
        ).json()
        r3 = client.post(
            f"/api/v1/transformations/{p3['id']}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": f"r3-{uuid.uuid4()}"},
            json={},
        ).json()
        d_can = client.post(
            f"/api/v1/approval-requests/{r3['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": f"dcan-{uuid.uuid4()}"},
            json={
                "decision": "cancel",
                "proposal_version": p3["proposal_version"],
                "canonical_hash": p3["canonical_hash"],
                "expected_row_version": r3["row_version"],
            },
        )
        assert d_can.status_code == 201
        assert client.get(f"/api/v1/approval-requests/{r3['id']}").json()["status"] == "cancelled"

    # Verify DB holds exactly 1 execution row and 3 append-only decision rows
    eng = create_database_engine(db_url)
    try:
        sf = create_session_factory(eng)
        with session_scope(sf) as session:
            assert session.query(TransformationExecutionModel).count() == 1
            assert session.query(ApprovalDecisionModel).count() == 3
            job = session.query(JobModel).one()
            # Verify stale fencing token cannot overwrite succeeded job
            ok = ProfilingRepository(session).mark_job_failed(
                job_id=job.id,
                workspace_id=job.workspace_id,
                expected_fencing_token=job.fencing_token - 1,
                error_code="STALE",
                error_detail="Must not apply",
                now=datetime.now(UTC),
            )
            assert ok is False
    finally:
        eng.dispose()


def test_seeded_0005_to_0006_upgrade_preserves_profile_jobs_and_downgrades(tmp_path: Path) -> None:
    """Upgrading a seeded 0005 DB preserves existing profile_dataset_version jobs cleanly."""
    db_file = tmp_path / "AnalystFlowAI" / "database" / "seed_0005.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    upgrade_database(db_url, "0005_dataset_profiling_foundation")

    now = datetime.now(UTC).isoformat()
    uid = str(uuid.uuid4())
    wid = str(uuid.uuid4())
    pid = str(uuid.uuid4())
    aid = str(uuid.uuid4())
    dsid = str(uuid.uuid4())
    vid = str(uuid.uuid4())
    jid = str(uuid.uuid4())

    eng = create_database_engine(db_url)
    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, status, display_name, email, row_version, "
                    "created_at, updated_at) VALUES (:id, 'active', 'Seeded', NULL, 1, :t, :t)"
                ),
                {"id": uid, "t": now},
            )
            conn.execute(
                text(
                    "INSERT INTO workspaces (id, owner_user_id, name, status, row_version, "
                    "created_at, updated_at) VALUES (:id, :uid, 'WS', 'active', 1, :t, :t)"
                ),
                {"id": wid, "uid": uid, "t": now},
            )
            conn.execute(
                text(
                    "INSERT INTO projects (id, workspace_id, name, business_objective, "
                    "description, domain, status, row_version, created_at, updated_at) "
                    "VALUES (:id, :wid, 'P', 'Obj', NULL, 'general', 'active', 1, :t, :t)"
                ),
                {"id": pid, "wid": wid, "t": now},
            )
            conn.execute(
                text(
                    "INSERT INTO artifacts (id, workspace_id, project_id, created_by_user_id, "
                    "storage_key, category, display_filename, content_type, size_bytes, sha256, "
                    "lifecycle_state, created_at, available_at) VALUES (:id, :wid, :pid, :uid, "
                    ":k, 'dataset_version', 'd.parquet', 'application/vnd.apache.parquet', 100, "
                    ":s, 'available', :t, :t)"
                ),
                {
                    "id": aid,
                    "wid": wid,
                    "pid": pid,
                    "uid": uid,
                    "k": f"workspaces/{wid}/projects/{pid}/datasets/{dsid}/versions/{aid}",
                    "s": "a" * 64,
                    "t": now,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO datasets (id, workspace_id, project_id, original_artifact_id, "
                    "active_version_id, original_filename, source_format, status, row_version, "
                    "created_at, updated_at) VALUES (:id, :wid, :pid, :aid, NULL, 'd.csv', 'csv', "
                    "'active', 1, :t, :t)"
                ),
                {"id": dsid, "wid": wid, "pid": pid, "aid": aid, "t": now},
            )
            conn.execute(
                text(
                    "INSERT INTO dataset_versions (id, dataset_id, workspace_id, project_id, "
                    "version_number, parent_version_id, worksheet_selection_id, artifact_id, "
                    "schema_json, row_count, column_count, is_restoration, created_at) "
                    "VALUES (:id, :dsid, :wid, :pid, 1, NULL, NULL, :aid, '[]', 10, 2, 0, :t)"
                ),
                {"id": vid, "dsid": dsid, "wid": wid, "pid": pid, "aid": aid, "t": now},
            )
            conn.execute(
                text(
                    "INSERT INTO jobs (id, workspace_id, project_id, workflow_id, "
                    "dataset_version_id, created_by_user_id, job_type, status, fencing_token, "
                    "attempt_count, max_attempts, lease_owner, lease_expires_at, heartbeat_at, "
                    "error_code, error_detail, row_version, created_at, started_at, completed_at, "
                    "updated_at) VALUES (:id, :wid, :pid, NULL, :vid, :uid, "
                    "'profile_dataset_version', 'succeeded', 2, 1, 3, NULL, NULL, :t, NULL, NULL, "
                    "2, :t, :t, :t, :t)"
                ),
                {"id": jid, "wid": wid, "pid": pid, "vid": vid, "uid": uid, "t": now},
            )
    finally:
        eng.dispose()

    upgrade_database(db_url, "0006_preprocessing_governance_foundation")
    eng = create_database_engine(db_url)
    try:
        assert get_applied_revision(eng) == "0006_preprocessing_governance_foundation"
        with eng.connect() as conn:
            job_type = conn.execute(
                text("SELECT job_type FROM jobs WHERE id = :id"), {"id": jid}
            ).scalar_one()
            assert job_type == "profile_dataset_version"
            tables = set(inspect(conn).get_table_names())
            assert {"workflows", "approval_requests", "audit_events"}.issubset(tables)
    finally:
        eng.dispose()

    downgrade_database(db_url, "0005_dataset_profiling_foundation")
    eng = create_database_engine(db_url)
    try:
        assert get_applied_revision(eng) == "0005_dataset_profiling_foundation"
        with eng.connect() as conn:
            job_type = conn.execute(
                text("SELECT job_type FROM jobs WHERE id = :id"), {"id": jid}
            ).scalar_one()
            assert job_type == "profile_dataset_version"
            assert "workflows" not in set(inspect(conn).get_table_names())
            assert cast(Any, conn.execute(text("PRAGMA foreign_key_check")).fetchall()) == []
    finally:
        eng.dispose()
