"""Phase 4.13 tests: immutable dataset restoration, metadata edits, and controlled deletion.

Covers FR-DAT-012, FR-PRE-014, FR-WFL-014, FR-PRJ-003, FR-PRJ-009, NFR-PRV-002,
and planned verification checks UAT-023 / UAT-029 / BENCH-010.
"""

from __future__ import annotations

import hashlib
import io
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from analystflow.core.config import Settings
from analystflow.domain.identity import AuthenticatedUser
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.analytical_models import AnalyticalResultModel
from analystflow.repositories.identity_models import UserModel
from analystflow.repositories.preprocessing_models import (
    ApprovalInvalidationModel,
    ApprovalRequestModel,
    AuditEventModel,
    TransformationProposalModel,
)
from analystflow.repositories.profiling_models import JobModel
from analystflow.repositories.storage_metadata_repository import StorageMetadataRepository
from analystflow.repositories.storage_models import (
    ArtifactModel,
    ArtifactReferenceModel,
    DatasetModel,
    DatasetVersionModel,
)
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace
from analystflow.storage import StorageScope, parse_and_validate_storage_key
from analystflow.storage.keys import fs_path

pytestmark = [pytest.mark.integration, pytest.mark.regression]

_ORIGIN = {"Origin": "http://127.0.0.1:18998"}


def _make_settings(tmp_path: Path, name: str = "p413") -> Settings:
    runtime_root = tmp_path / name
    db_file = runtime_root / "database" / "analystflow.db"
    ckpt_file = runtime_root / "checkpoints" / "langgraph.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    ckpt_file.parent.mkdir(parents=True, exist_ok=True)
    return Settings(
        app_env="development",
        local_runtime_root=str(runtime_root),
        database_url=SecretStr(f"sqlite:///{db_file.as_posix()}"),
        checkpoint_database_url=SecretStr(f"sqlite:///{ckpt_file.as_posix()}"),
        backend_host="127.0.0.1",
        backend_port=18991,
        frontend_url="http://127.0.0.1:18998",
        cors_allowed_origins=["http://127.0.0.1:18998"],
    )


def _setup_app(tmp_path: Path) -> tuple[TestClient, Settings, str, str]:
    settings = _make_settings(tmp_path)
    upgrade_database(settings.get_database_url(), "head", allow_test_db_path=True)
    engine = create_database_engine(settings.get_database_url())
    try:
        sf = create_session_factory(engine)
        provision_development_identity(sf, settings)
        provision_development_workspace(sf, settings)
    finally:
        engine.dispose()

    app = create_app(settings=settings)
    client = TestClient(app, base_url=f"http://127.0.0.1:{settings.backend_port}")
    client.__enter__()

    proj_resp = client.post(
        "/api/v1/projects",
        headers=_ORIGIN,
        json={"name": "P413 Lifecycle Project", "business_objective": "Test dataset lifecycle"},
    )
    assert proj_resp.status_code == 201, proj_resp.text
    project_id = proj_resp.json()["id"]

    wf_resp = client.post(
        f"/api/v1/projects/{project_id}/workflows",
        headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
        json={},
    )
    assert wf_resp.status_code == 201, wf_resp.text
    workflow_id = wf_resp.json()["id"]
    return client, settings, project_id, workflow_id


def _upload_csv(client: TestClient, project_id: str, filename: str = "sales.csv") -> dict:
    df = pd.DataFrame(
        {
            "metric_x": [10.0, 20.0, 30.0, None, 50.0],
            "metric_y": [2.0, 4.0, 6.0, 8.0, 10.0],
            "region": ["north", "south", "north", "south", "north"],
        }
    )
    buf = io.BytesIO()
    df.to_csv(buf, index=False)
    resp = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=_ORIGIN,
        files={"file": (filename, buf.getvalue(), "text/csv")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_second_tenant(client: TestClient) -> AuthenticatedUser:
    sf = client.app.state.session_factory  # type: ignore[attr-defined]
    uid = str(uuid.uuid4())
    wid = str(uuid.uuid4())
    now = datetime.now(UTC)
    with sf() as session:
        session.add(
            UserModel(
                id=uid,
                email=f"other-{uid[:8]}@example.invalid",
                display_name="Other Tenant",
                status="active",
                created_at=now,
                updated_at=now,
            )
        )
        session.flush()
        session.add(
            WorkspaceModel(
                id=wid,
                owner_user_id=uid,
                name="Other Personal Workspace",
                status="active",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
    return AuthenticatedUser(
        user_id=uid,
        issuer="local-test",
        subject=f"other-{uid}",
        display_name="Other Tenant",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=wid,
    )


def _artifact_bytes_path(client: TestClient, artifact: ArtifactModel) -> Path:
    adapter = client.app.state.dataset_lifecycle_service._adapter  # type: ignore[attr-defined]
    parsed = parse_and_validate_storage_key(artifact.storage_key)
    scope = StorageScope(
        workspace_id=artifact.workspace_id,
        project_id=artifact.project_id,
        dataset_id=parsed.dataset_id,
    )
    _, path = adapter._resolve_final_path(scope=scope, storage_key_str=artifact.storage_key)
    return fs_path(path)


def _wait_for_job(client: TestClient, job_id: str, timeout_s: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/jobs/{job_id}", headers=_ORIGIN)
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("succeeded", "failed", "cancelled"):
            return body
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not reach terminal state within {timeout_s}s.")


def test_restore_version_lineage_invalidation_and_idempotency(tmp_path: Path) -> None:
    """UAT-029 / FR-DAT-012 / FR-PRE-014: restore preserves V0/history & invalidates."""
    client, _settings, project_id, workflow_id = _setup_app(tmp_path)
    try:
        ds = _upload_csv(client, project_id)
        ds_id = ds["id"]
        v1_id = ds["active_version_id"]
        sf = client.app.state.session_factory  # type: ignore[attr-defined]

        # Capture immutable V0 bytes & SHA-256 prior to transformation and restoration.
        with sf() as session:
            v0_art = session.get(ArtifactModel, ds["original_artifact_id"])
            assert v0_art is not None
            v0_path = _artifact_bytes_path(client, v0_art)
            v0_bytes_before = v0_path.read_bytes()
            v0_sha_before = hashlib.sha256(v0_bytes_before).hexdigest()
            assert v0_sha_before == v0_art.sha256
            quota_before = StorageMetadataRepository(session).sum_committed_project_bytes(
                workspace_id=ds["workspace_id"], project_id=project_id
            )

        # Create & approve Gate G2 transformation V1 -> V2
        prop_resp = client.post(
            f"/api/v1/workflows/{workflow_id}/transformations",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "dataset_version_id": v1_id,
                "steps": [{"tool_id": "preprocessing:drop_missing", "columns": ["metric_x"]}],
            },
        )
        assert prop_resp.status_code == 201, prop_resp.text
        prop_id = prop_resp.json()["id"]
        req_resp = client.post(
            f"/api/v1/transformations/{prop_id}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Approve drop missing"},
        )
        assert req_resp.status_code == 201, req_resp.text
        req_data = req_resp.json()
        dec_resp = client.post(
            f"/api/v1/approval-requests/{req_data['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": req_data["proposal_version"],
                "canonical_hash": req_data["canonical_hash"],
                "expected_row_version": req_data["row_version"],
            },
        )
        assert dec_resp.status_code == 201, dec_resp.text
        exec_resp = client.post(
            f"/api/v1/transformations/{prop_id}/executions",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "expected_proposal_version": req_data["proposal_version"],
                "expected_canonical_hash": req_data["canonical_hash"],
            },
        )
        assert exec_resp.status_code == 202, exec_resp.text
        job_data = _wait_for_job(client, exec_resp.json()["job"]["id"])
        assert job_data["status"] == "succeeded"

        # Fetch updated dataset (now active at V2)
        ds_after_v2 = client.get(f"/api/v1/datasets/{ds_id}", headers=_ORIGIN).json()
        v2_id = ds_after_v2["active_version_id"]
        assert v2_id != v1_id

        # Create an approved G1 analytical plan on V2 and execute it so historical results exist.
        plan_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers=_ORIGIN,
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v2_id,
                "title": "Plan bound to V2",
                "assumptions": ["Clean V2"],
                "expected_outputs": ["Summary stats"],
                "steps": [
                    {
                        "step_key": "s1",
                        "tool_id": "descriptive:summary",
                        "parameters": {"column": "metric_x"},
                    }
                ],
            },
        )
        assert plan_resp.status_code == 201, plan_resp.text
        pv_id = plan_resp.json()["active_version"]["id"]
        g1_req = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Approve G1"},
        ).json()
        g1_dec = client.post(
            f"/api/v1/approval-requests/{g1_req['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": g1_req["proposal_version"],
                "canonical_hash": g1_req["canonical_hash"],
                "expected_row_version": g1_req["row_version"],
            },
        )
        assert g1_dec.status_code == 201, g1_dec.text
        deadline = time.monotonic() + 10.0
        res_list: list[dict] = []
        while time.monotonic() < deadline:
            res_list = client.get(
                f"/api/v1/workflows/{workflow_id}/results", headers=_ORIGIN
            ).json()["items"]
            if res_list:
                break
            time.sleep(0.05)
        assert len(res_list) == 1

        # Create a second pending G2 proposal on V2 to confirm pending invalidation too.
        prop2_resp = client.post(
            f"/api/v1/workflows/{workflow_id}/transformations",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "dataset_version_id": v2_id,
                "steps": [{"tool_id": "preprocessing:drop_duplicates"}],
            },
        )
        assert prop2_resp.status_code == 201, prop2_resp.text
        prop2_id = prop2_resp.json()["id"]
        req2_resp = client.post(
            f"/api/v1/transformations/{prop2_id}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Pending proposal before restore"},
        )
        assert req2_resp.status_code == 201
        req2_id = req2_resp.json()["id"]

        # Quota after V2 exists (restoration should reuse V1 bytes with zero extra quota!)
        with sf() as session:
            quota_after_v2 = StorageMetadataRepository(session).sum_committed_project_bytes(
                workspace_id=ds["workspace_id"], project_id=project_id
            )
        assert quota_after_v2 >= quota_before

        # Missing Idempotency-Key -> 422
        missing_key = client.post(
            f"/api/v1/datasets/{ds_id}/restorations",
            headers=_ORIGIN,
            json={
                "target_version_id": v1_id,
                "expected_row_version": ds_after_v2["row_version"],
            },
        )
        assert missing_key.status_code == 422

        # Duplicate JSON key -> 422 (strict JSON middleware)
        dup_resp = client.post(
            f"/api/v1/datasets/{ds_id}/restorations",
            headers={
                **_ORIGIN,
                "Content-Type": "application/json",
                "Idempotency-Key": str(uuid.uuid4()),
            },
            content=(
                f'{{"target_version_id":"{v1_id}","target_version_id":"{v1_id}",'
                f'"expected_row_version":{ds_after_v2["row_version"]}}}'
            ),
        )
        assert dup_resp.status_code == 422

        # Stale row_version -> 409
        stale_resp = client.post(
            f"/api/v1/datasets/{ds_id}/restorations",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "target_version_id": v1_id,
                "expected_row_version": ds_after_v2["row_version"] + 99,
            },
        )
        assert stale_resp.status_code == 409
        assert stale_resp.json()["code"] == "STALE_VERSION_CONFLICT"

        # Valid restoration V1 -> creates immutable V3 with is_restoration=True
        idem_key = f"restore-{uuid.uuid4()}"
        restore_payload = {
            "target_version_id": v1_id,
            "expected_row_version": ds_after_v2["row_version"],
            "rationale": "Revert drop_missing decision",
        }
        r_resp = client.post(
            f"/api/v1/datasets/{ds_id}/restorations",
            headers={**_ORIGIN, "Idempotency-Key": idem_key},
            json=restore_payload,
        )
        assert r_resp.status_code == 201, r_resp.text
        r_body = r_resp.json()
        v3 = r_body["restored_version"]
        assert v3["version_number"] == 3
        assert v3["is_restoration"] is True
        assert v3["parent_version_id"] == v2_id
        assert r_body["dataset"]["active_version_id"] == v3["id"]
        assert r_body["source_version_id"] == v1_id
        assert r_body["retained_historical_results_count"] == 1
        assert prop2_id in r_body["invalidated_transformation_proposals"]
        assert pv_id in r_body["invalidated_plan_versions"]
        assert req2_id in r_body["invalidated_approval_requests"]
        assert g1_req["id"] in r_body["invalidated_approval_requests"]

        # Idempotent replay returns identical body without creating V4
        replay_resp = client.post(
            f"/api/v1/datasets/{ds_id}/restorations",
            headers={**_ORIGIN, "Idempotency-Key": idem_key},
            json=restore_payload,
        )
        assert replay_resp.status_code == 201
        assert replay_resp.json()["restored_version"]["id"] == v3["id"]

        # Same idempotency key with different payload -> 409 IDEMPOTENCY_CONFLICT
        conflict_resp = client.post(
            f"/api/v1/datasets/{ds_id}/restorations",
            headers={**_ORIGIN, "Idempotency-Key": idem_key},
            json={**restore_payload, "rationale": "Different rationale"},
        )
        assert conflict_resp.status_code == 409
        assert conflict_resp.json()["code"] == "IDEMPOTENCY_CONFLICT"

        # Verify V0 bytes untouched, version history intact (V1, V2, V3), zero extra quota,
        # historical results preserved, and invalidation records appended.
        assert v0_path.read_bytes() == v0_bytes_before
        versions = client.get(f"/api/v1/datasets/{ds_id}/versions", headers=_ORIGIN).json()["items"]
        assert [v["version_number"] for v in versions] == [1, 2, 3]
        assert versions[0]["artifact_id"] == versions[2]["artifact_id"]

        with sf() as session:
            quota_after_restore = StorageMetadataRepository(session).sum_committed_project_bytes(
                workspace_id=ds["workspace_id"], project_id=project_id
            )
            assert quota_after_restore == quota_after_v2
            assert len(list(session.scalars(select(AnalyticalResultModel)).all())) == 1
            invs = list(
                session.scalars(
                    select(ApprovalInvalidationModel).where(
                        ApprovalInvalidationModel.reason_code == "DATASET_RESTORED"
                    )
                ).all()
            )
            assert len(invs) >= 1
            audits = list(
                session.scalars(
                    select(AuditEventModel).where(
                        AuditEventModel.event_type == "dataset_version_restored"
                    )
                ).all()
            )
            assert len(audits) == 1
    finally:
        client.__exit__(None, None, None)


def test_restore_rejects_corrupted_artifact(tmp_path: Path) -> None:
    """Corrupted Parquet bytes on disk fail SHA-256 verification before restoration commits."""
    client, _settings, project_id, _wf = _setup_app(tmp_path)
    try:
        ds = _upload_csv(client, project_id)
        ds_id = ds["id"]
        v1_id = ds["active_version_id"]
        sf = client.app.state.session_factory  # type: ignore[attr-defined]
        with sf() as session:
            ver = session.get(DatasetVersionModel, v1_id)
            assert ver is not None
            art = session.get(ArtifactModel, ver.artifact_id)
            assert art is not None
            parquet_path = _artifact_bytes_path(client, art)
        parquet_path.write_bytes(b"corrupted-parquet-bytes")

        resp = client.post(
            f"/api/v1/datasets/{ds_id}/restorations",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={"target_version_id": v1_id, "expected_row_version": ds["row_version"]},
        )
        assert resp.status_code == 409
        assert resp.json()["code"] == "ARTIFACT_INTEGRITY_FAILURE"
        assert str(tmp_path) not in resp.text
    finally:
        client.__exit__(None, None, None)


def test_metadata_update_and_guards(tmp_path: Path) -> None:
    """PATCH /api/v1/datasets/{id} updates display name only under CAS without mutating bytes."""
    client, _settings, project_id, _wf = _setup_app(tmp_path)
    try:
        ds = _upload_csv(client, project_id, filename="raw_sales.csv")
        ds_id = ds["id"]

        # Reject path traversal
        bad_path = client.patch(
            f"/api/v1/datasets/{ds_id}",
            headers=_ORIGIN,
            json={"original_filename": "../evil.csv", "expected_row_version": ds["row_version"]},
        )
        assert bad_path.status_code == 422

        # Reject extension change
        bad_ext = client.patch(
            f"/api/v1/datasets/{ds_id}",
            headers=_ORIGIN,
            json={"original_filename": "renamed.xlsx", "expected_row_version": ds["row_version"]},
        )
        assert bad_ext.status_code == 422

        # Reject extra forbidden field (e.g., original_artifact_id overwrite attempt)
        extra_field = client.patch(
            f"/api/v1/datasets/{ds_id}",
            headers=_ORIGIN,
            json={
                "original_filename": "clean_sales.csv",
                "expected_row_version": ds["row_version"],
                "original_artifact_id": str(uuid.uuid4()),
            },
        )
        assert extra_field.status_code == 422

        # Reject duplicate JSON key via strict middleware
        dup = client.patch(
            f"/api/v1/datasets/{ds_id}",
            headers={**_ORIGIN, "Content-Type": "application/json"},
            content=(
                f'{{"original_filename":"a.csv","original_filename":"b.csv",'
                f'"expected_row_version":{ds["row_version"]}}}'
            ),
        )
        assert dup.status_code == 422

        # Valid update
        ok = client.patch(
            f"/api/v1/datasets/{ds_id}",
            headers=_ORIGIN,
            json={
                "original_filename": "quarterly_sales_clean.csv",
                "expected_row_version": ds["row_version"],
            },
        )
        assert ok.status_code == 200, ok.text
        updated = ok.json()
        assert updated["original_filename"] == "quarterly_sales_clean.csv"
        assert updated["original_artifact_id"] == ds["original_artifact_id"]
        assert updated["active_version_id"] == ds["active_version_id"]
        assert updated["row_version"] == ds["row_version"] + 1

        # Stale row_version -> 409
        stale = client.patch(
            f"/api/v1/datasets/{ds_id}",
            headers=_ORIGIN,
            json={
                "original_filename": "stale.csv",
                "expected_row_version": ds["row_version"],
            },
        )
        assert stale.status_code == 409
        assert stale.json()["code"] == "STALE_VERSION_CONFLICT"
    finally:
        client.__exit__(None, None, None)


def test_controlled_deletion_references_quota_and_shared_artifacts(tmp_path: Path) -> None:
    """UAT-023 / FR-PRJ-009: referenced deletion blocked; eligible releases quota & unlinks."""
    client, _settings, project_id, workflow_id = _setup_app(tmp_path)
    try:
        # 1. Referenced dataset (has transformation proposal) must be rejected with 409
        ds_ref = _upload_csv(client, project_id, filename="referenced.csv")
        prop = client.post(
            f"/api/v1/workflows/{workflow_id}/transformations",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "dataset_version_id": ds_ref["active_version_id"],
                "steps": [{"tool_id": "preprocessing:drop_duplicates"}],
            },
        )
        assert prop.status_code == 201
        blocked = client.delete(f"/api/v1/datasets/{ds_ref['id']}", headers=_ORIGIN)
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "DATASET_REFERENCED"
        assert "transformation_proposals=1" in blocked.json()["detail"]

        # 2. Eligible unreferenced dataset deletion releases quota and unlinks physical files
        ds_free = _upload_csv(client, project_id, filename="disposable.csv")
        sf = client.app.state.session_factory  # type: ignore[attr-defined]
        with sf() as session:
            v0_art = session.get(ArtifactModel, ds_free["original_artifact_id"])
            v1_ver = session.get(DatasetVersionModel, ds_free["active_version_id"])
            assert v0_art is not None and v1_ver is not None
            v1_art = session.get(ArtifactModel, v1_ver.artifact_id)
            assert v1_art is not None
            v0_path = _artifact_bytes_path(client, v0_art)
            v1_path = _artifact_bytes_path(client, v1_art)
            expected_release = v0_art.size_bytes + v1_art.size_bytes
            assert v0_path.exists() and v1_path.exists()

        idem = f"del-{uuid.uuid4()}"
        del_resp = client.delete(
            f"/api/v1/datasets/{ds_free['id']}?expected_row_version={ds_free['row_version']}",
            headers={**_ORIGIN, "Idempotency-Key": idem},
        )
        assert del_resp.status_code == 200, del_resp.text
        d_body = del_resp.json()
        assert d_body["status"] == "deleted"
        assert d_body["deleted_artifacts_count"] == 2
        assert d_body["released_quota_bytes"] == expected_release
        assert d_body["cleanup_status"] == "complete"
        assert not v0_path.exists() and not v1_path.exists()

        # Idempotent replay succeeds cleanly
        replay = client.delete(
            f"/api/v1/datasets/{ds_free['id']}?expected_row_version={ds_free['row_version']}",
            headers={**_ORIGIN, "Idempotency-Key": idem},
        )
        assert replay.status_code == 200
        assert replay.json()["status"] == "deleted"

        # Deleted dataset hidden from active project listing, blocks preview/profile/patch/restore
        listed = client.get(f"/api/v1/projects/{project_id}/datasets", headers=_ORIGIN).json()
        assert ds_free["id"] not in [item["id"] for item in listed["items"]]
        assert (
            client.get(
                f"/api/v1/dataset-versions/{ds_free['active_version_id']}/preview", headers=_ORIGIN
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"/api/v1/dataset-versions/{ds_free['active_version_id']}/profile-jobs",
                headers=_ORIGIN,
                json={},
            ).status_code
            == 409
        )
        assert (
            client.patch(
                f"/api/v1/datasets/{ds_free['id']}",
                headers=_ORIGIN,
                json={"original_filename": "x.csv", "expected_row_version": 2},
            ).status_code
            == 409
        )

        # 3. Shared artifact protection (simulated external artifact_reference)
        ds_shared = _upload_csv(client, project_id, filename="shared.csv")
        with sf() as session:
            ver_s = session.get(DatasetVersionModel, ds_shared["active_version_id"])
            assert ver_s is not None
            ext_ref = ArtifactReferenceModel(
                id=str(uuid.uuid4()),
                artifact_id=ver_s.artifact_id,
                workspace_id=ds_shared["workspace_id"],
                project_id=project_id,
                owner_type="report",
                owner_entity_id=str(uuid.uuid4()),
                created_at=datetime.now(UTC),
            )
            session.add(ext_ref)
            session.commit()
        ext_blocked = client.delete(f"/api/v1/datasets/{ds_shared['id']}", headers=_ORIGIN)
        assert ext_blocked.status_code == 409
        assert "external_artifact_references=1" in ext_blocked.json()["detail"]

        # 4. Storage unlink failure leaves durable reconciliation state without leaking path
        ds_fail = _upload_csv(client, project_id, filename="unlink_fail.csv")
        adapter = client.app.state.dataset_lifecycle_service._adapter  # type: ignore[attr-defined]
        fail_idem = f"del-fail-{uuid.uuid4()}"
        with patch.object(
            adapter,
            "unlink_verified_unreferenced_finalized",
            side_effect=OSError(f"Simulated FS failure at {tmp_path}"),
        ):
            fail_resp = client.delete(
                f"/api/v1/datasets/{ds_fail['id']}",
                headers={**_ORIGIN, "Idempotency-Key": fail_idem},
            )
        assert fail_resp.status_code == 200
        assert fail_resp.json()["cleanup_status"] == "pending_reconciliation"
        assert fail_resp.json()["pending_cleanup_count"] == 2
        assert str(tmp_path) not in fail_resp.text

        # Idempotent replay & repeated DELETE preserve pending_reconciliation & release 0 bytes
        fail_replay = client.delete(
            f"/api/v1/datasets/{ds_fail['id']}",
            headers={**_ORIGIN, "Idempotency-Key": fail_idem},
        )
        assert fail_replay.status_code == 200
        assert fail_replay.json()["cleanup_status"] == "pending_reconciliation"
        assert fail_replay.json()["pending_cleanup_count"] == 2

        fail_repeat = client.delete(f"/api/v1/datasets/{ds_fail['id']}", headers=_ORIGIN)
        assert fail_repeat.status_code == 200
        assert fail_repeat.json()["already_deleted"] is True
        assert fail_repeat.json()["released_quota_bytes"] == 0
        assert fail_repeat.json()["cleanup_status"] == "pending_reconciliation"
        assert fail_repeat.json()["pending_cleanup_count"] == 2

        with sf() as session:
            rec_events = list(
                session.scalars(
                    select(AuditEventModel).where(
                        AuditEventModel.entity_id == ds_fail["id"],
                        AuditEventModel.event_type
                        == "dataset_artifact_unlink_pending_reconciliation",
                    )
                ).all()
            )
            assert len(rec_events) == 1
            assert str(tmp_path) not in rec_events[0].details_json

        # 5. Active queued job blocks deletion
        ds_job = _upload_csv(client, project_id, filename="active_job.csv")
        with sf() as session:
            now = datetime.now(UTC)
            session.add(
                JobModel(
                    id=str(uuid.uuid4()),
                    workspace_id=ds_job["workspace_id"],
                    project_id=project_id,
                    workflow_id=None,
                    dataset_version_id=ds_job["active_version_id"],
                    created_by_user_id=session.scalar(select(UserModel.id)),  # type: ignore[arg-type]
                    job_type="profile_dataset_version",
                    status="queued",
                    fencing_token=1,
                    attempt_count=0,
                    max_attempts=3,
                    row_version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.commit()
        job_blocked = client.delete(f"/api/v1/datasets/{ds_job['id']}", headers=_ORIGIN)
        assert job_blocked.status_code == 409
        assert "active_jobs=1" in job_blocked.json()["detail"]
    finally:
        client.__exit__(None, None, None)


def test_cross_tenant_isolation_and_concurrent_delete_vs_proposal(tmp_path: Path) -> None:
    """Cross-tenant calls return 404; concurrent delete vs proposal serializes safely."""
    client, _settings, project_id, workflow_id = _setup_app(tmp_path)
    try:
        ds = _upload_csv(client, project_id, filename="tenant.csv")
        other_user = _create_second_tenant(client)
        lc_service = client.app.state.dataset_lifecycle_service  # type: ignore[attr-defined]

        # Cross-tenant PATCH / DELETE / POST restorations all fail with 404
        from analystflow.core.errors import ResourceNotFoundError
        from analystflow.domain.dataset_ingestion import (
            DatasetRestorationRequest,
            DatasetUpdateRequest,
        )

        with pytest.raises(ResourceNotFoundError):
            lc_service.update_dataset_metadata(
                other_user,
                dataset_id=ds["id"],
                payload=DatasetUpdateRequest(original_filename="steal.csv", expected_row_version=1),
            )
        with pytest.raises(ResourceNotFoundError):
            lc_service.delete_dataset(other_user, dataset_id=ds["id"])
        with pytest.raises(ResourceNotFoundError):
            lc_service.restore_dataset_version(
                other_user,
                dataset_id=ds["id"],
                payload=DatasetRestorationRequest(
                    target_version_id=ds["active_version_id"], expected_row_version=1
                ),
                idempotency_key=str(uuid.uuid4()),
            )

        # Concurrent deletion vs transformation proposal creation
        ds_race = _upload_csv(client, project_id, filename="race.csv")
        barrier = threading.Barrier(2)
        outcomes: dict[str, int] = {}

        def _do_delete() -> None:
            barrier.wait()
            r = client.delete(f"/api/v1/datasets/{ds_race['id']}", headers=_ORIGIN)
            outcomes["delete"] = r.status_code

        def _do_propose() -> None:
            barrier.wait()
            r = client.post(
                f"/api/v1/workflows/{workflow_id}/transformations",
                headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
                json={
                    "dataset_version_id": ds_race["active_version_id"],
                    "steps": [{"tool_id": "preprocessing:drop_duplicates"}],
                },
            )
            outcomes["propose"] = r.status_code

        t1 = threading.Thread(target=_do_delete)
        t2 = threading.Thread(target=_do_propose)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert outcomes["delete"] in (200, 409)
        assert outcomes["propose"] in (201, 409)
        # Never both succeed!
        assert not (outcomes["delete"] == 200 and outcomes["propose"] == 201)

        # Verify DB consistency matches outcome
        sf = client.app.state.session_factory  # type: ignore[attr-defined]
        with sf() as session:
            ds_row = session.get(DatasetModel, ds_race["id"])
            prop_count = len(
                list(
                    session.scalars(
                        select(TransformationProposalModel).where(
                            TransformationProposalModel.dataset_id == ds_race["id"]
                        )
                    ).all()
                )
            )
            assert ds_row is not None
            if ds_row.status == "deleted":
                assert prop_count == 0
            else:
                assert prop_count == 1
    finally:
        client.__exit__(None, None, None)


def test_stale_preprocessing_worker_rejected_after_restoration(tmp_path: Path) -> None:
    """Invalidated G2 approval causes transformation worker to fail safely without publishing."""
    client, _settings, project_id, workflow_id = _setup_app(tmp_path)
    try:
        ds = _upload_csv(client, project_id, filename="stale_worker.csv")
        v1_id = ds["active_version_id"]
        prop_resp = client.post(
            f"/api/v1/workflows/{workflow_id}/transformations",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "dataset_version_id": v1_id,
                "steps": [{"tool_id": "preprocessing:drop_missing", "columns": ["metric_x"]}],
            },
        )
        prop_id = prop_resp.json()["id"]
        req_data = client.post(
            f"/api/v1/transformations/{prop_id}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Approve"},
        ).json()
        client.post(
            f"/api/v1/approval-requests/{req_data['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": req_data["proposal_version"],
                "canonical_hash": req_data["canonical_hash"],
                "expected_row_version": req_data["row_version"],
            },
        )

        # Restore V1 before executing proposal -> invalidates proposal & approval!
        r_resp = client.post(
            f"/api/v1/datasets/{ds['id']}/restorations",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={"target_version_id": v1_id, "expected_row_version": ds["row_version"]},
        )
        assert r_resp.status_code == 201
        v2_restored_id = r_resp.json()["restored_version"]["id"]

        # Attempt to execute superseded proposal -> rejected with 409!
        exec_resp = client.post(
            f"/api/v1/transformations/{prop_id}/executions",
            headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "expected_proposal_version": req_data["proposal_version"],
                "expected_canonical_hash": req_data["canonical_hash"],
            },
        )
        assert exec_resp.status_code == 409

        # Also directly confirm DB approval status is invalidated (not approved).
        sf = client.app.state.session_factory  # type: ignore[attr-defined]
        with sf() as session:
            req_row = session.get(ApprovalRequestModel, req_data["id"])
            assert req_row is not None and req_row.status == "invalidated"
            ds_row = session.get(DatasetModel, ds["id"])
            assert ds_row is not None and ds_row.active_version_id == v2_restored_id
    finally:
        client.__exit__(None, None, None)


def test_concurrent_restoration_preserves_immutable_lineage(tmp_path: Path) -> None:
    """Two concurrent restorations with the same expected_row_version produce exactly one V2."""
    client, _settings, project_id, _wf = _setup_app(tmp_path)
    try:
        ds = _upload_csv(client, project_id, filename="concurrent_restore.csv")
        v1_id = ds["active_version_id"]
        barrier = threading.Barrier(2)
        results: list[int] = []
        lock = threading.Lock()

        def _restore(label: str) -> None:
            barrier.wait()
            resp = client.post(
                f"/api/v1/datasets/{ds['id']}/restorations",
                headers={**_ORIGIN, "Idempotency-Key": f"{label}-{uuid.uuid4()}"},
                json={
                    "target_version_id": v1_id,
                    "expected_row_version": ds["row_version"],
                    "rationale": label,
                },
            )
            with lock:
                results.append(resp.status_code)

        t1 = threading.Thread(target=_restore, args=("race-a",))
        t2 = threading.Thread(target=_restore, args=("race-b",))
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert sorted(results) == [201, 409]
        versions = client.get(f"/api/v1/datasets/{ds['id']}/versions", headers=_ORIGIN).json()[
            "items"
        ]
        assert [v["version_number"] for v in versions] == [1, 2]
        assert versions[1]["is_restoration"] is True
    finally:
        client.__exit__(None, None, None)


@pytest.mark.regression
def test_deterministic_delete_wins_between_proposal_preview_and_write(tmp_path: Path) -> None:
    """CI #20 regression: DELETE committing between preview and write rejects proposal (409)."""
    client, _settings, project_id, workflow_id = _setup_app(tmp_path)
    try:
        ds = _upload_csv(client, project_id, filename="ci20_delete_wins.csv")
        prep_service = client.app.state.preprocessing_service  # type: ignore[attr-defined]
        adapter = prep_service._adapter
        orig_inspect = adapter.inspect_finalized_file
        preview_entered = threading.Event()
        delete_finished = threading.Event()
        delete_outcome: dict[str, Any] = {}

        def _sync_inspect(*args: Any, **kwargs: Any) -> Any:
            result = orig_inspect(*args, **kwargs)
            preview_entered.set()
            assert delete_finished.wait(timeout=10), "Timed out waiting for concurrent DELETE"
            return result

        adapter.inspect_finalized_file = _sync_inspect

        def _run_delete() -> None:
            assert preview_entered.wait(timeout=10), "Timed out waiting for proposal preview"
            resp = client.delete(f"/api/v1/datasets/{ds['id']}", headers=_ORIGIN)
            delete_outcome["status"] = resp.status_code
            delete_outcome["body"] = resp.json()
            delete_finished.set()

        deleter = threading.Thread(target=_run_delete)
        deleter.start()
        try:
            prop_resp = client.post(
                f"/api/v1/workflows/{workflow_id}/transformations",
                headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
                json={
                    "dataset_version_id": ds["active_version_id"],
                    "steps": [{"tool_id": "preprocessing:drop_duplicates"}],
                },
            )
        finally:
            adapter.inspect_finalized_file = orig_inspect
            deleter.join(timeout=15)

        assert delete_outcome["status"] == 200
        assert delete_outcome["body"]["cleanup_status"] == "complete"
        assert prop_resp.status_code == 409
        assert prop_resp.json()["code"] == "WORKFLOW_STATE_CONFLICT"

        sf = client.app.state.session_factory  # type: ignore[attr-defined]
        with sf() as session:
            ds_row = session.get(DatasetModel, ds["id"])
            proposals = list(
                session.scalars(
                    select(TransformationProposalModel).where(
                        TransformationProposalModel.dataset_id == ds["id"]
                    )
                ).all()
            )
            assert ds_row is not None and ds_row.status == "deleted"
            assert proposals == []
    finally:
        client.__exit__(None, None, None)


@pytest.mark.regression
def test_deterministic_proposal_wins_blocks_subsequent_delete(tmp_path: Path) -> None:
    """CI #20 regression: proposal committing first causes DELETE to fail closed (409)."""
    client, _settings, project_id, workflow_id = _setup_app(tmp_path)
    try:
        ds = _upload_csv(client, project_id, filename="ci20_proposal_wins.csv")
        delete_queued = threading.Event()
        proposal_committed = threading.Event()
        delete_outcome: dict[str, Any] = {}

        def _run_delete_after_proposal() -> None:
            delete_queued.set()
            assert proposal_committed.wait(timeout=10), "Timed out waiting for proposal commit"
            resp = client.delete(f"/api/v1/datasets/{ds['id']}", headers=_ORIGIN)
            delete_outcome["status"] = resp.status_code
            delete_outcome["body"] = resp.json()

        deleter = threading.Thread(target=_run_delete_after_proposal)
        deleter.start()
        try:
            assert delete_queued.wait(timeout=10)
            prop_resp = client.post(
                f"/api/v1/workflows/{workflow_id}/transformations",
                headers={**_ORIGIN, "Idempotency-Key": str(uuid.uuid4())},
                json={
                    "dataset_version_id": ds["active_version_id"],
                    "steps": [{"tool_id": "preprocessing:drop_duplicates"}],
                },
            )
            proposal_committed.set()
        finally:
            deleter.join(timeout=15)

        assert prop_resp.status_code == 201
        assert delete_outcome["status"] == 409
        assert delete_outcome["body"]["code"] == "DATASET_REFERENCED"

        sf = client.app.state.session_factory  # type: ignore[attr-defined]
        with sf() as session:
            ds_row = session.get(DatasetModel, ds["id"])
            proposals = list(
                session.scalars(
                    select(TransformationProposalModel).where(
                        TransformationProposalModel.dataset_id == ds["id"]
                    )
                ).all()
            )
            assert ds_row is not None and ds_row.status == "active"
            assert len(proposals) == 1
    finally:
        client.__exit__(None, None, None)
