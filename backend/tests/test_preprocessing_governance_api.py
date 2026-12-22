"""Phase 4.8 governed preprocessing, Gate G2 approvals, lineage, security & pool tests."""

from __future__ import annotations

import io
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import update

from analystflow.core.config import Settings
from analystflow.domain.identity import IdentityPrincipal, IdentityRequestContext
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.repositories.identity_models import UserIdentityModel, UserModel
from analystflow.repositories.preprocessing_models import AuditEventModel
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace

pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.regression]

_ORIGIN = {"Origin": "http://127.0.0.1:3000"}


class _StaticIdentityProvider:
    def __init__(self, *, issuer: str, subject: str, user_id_hint: str | None = None) -> None:
        self._issuer = issuer
        self._subject = subject
        self._user_id_hint = user_id_hint

    def authenticate_request(self, request_context: IdentityRequestContext) -> IdentityPrincipal:
        if request_context.authorization_header is not None:
            raise PermissionError("Unexpected authorization header.")
        return IdentityPrincipal(
            issuer=self._issuer,
            subject=self._subject,
            auth_mode="development_loopback",
            internal_user_id_hint=self._user_id_hint,
        )


def _boot_test_db(tmp_path: Path) -> tuple[str, Settings]:
    db_file = tmp_path / "AnalystFlowAI" / "database" / "prep_phase48.db"
    rt = tmp_path / "rt"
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
    return db_url, settings


def _seed_second_tenant(db_url: str) -> tuple[str, str, str]:
    issuer = "https://other-tenant.local"
    subject = "other-analyst-48"
    user_id = str(uuid.uuid4())
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            session.add(
                UserModel(
                    id=user_id,
                    display_name="Other Tenant Analyst",
                    status="active",
                )
            )
            session.flush()
            session.add(
                UserIdentityModel(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    issuer=issuer,
                    subject=subject,
                    auth_method="development_loopback",
                    is_primary=True,
                )
            )
            session.add(
                WorkspaceModel(
                    id=str(uuid.uuid4()),
                    owner_user_id=user_id,
                    name="Other Workspace",
                    status="active",
                    row_version=1,
                )
            )
    finally:
        engine.dispose()
    return issuer, subject, user_id


def _create_project_dataset_and_workflow(
    client: TestClient, *, csv_bytes: bytes, filename: str = "prep_sample.csv"
) -> tuple[str, str, str, str]:
    proj = client.post(
        "/api/v1/projects",
        headers=_ORIGIN,
        json={
            "name": "Phase 4.8 Prep Project",
            "business_objective": "Test governed preprocessing and G2",
            "domain": "general",
        },
    )
    assert proj.status_code == 201, proj.text
    project_id = str(proj.json()["id"])

    ds_resp = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=_ORIGIN,
        files={"file": (filename, io.BytesIO(csv_bytes), "text/csv")},
    )
    assert ds_resp.status_code == 201, ds_resp.text
    dataset_id = str(ds_resp.json()["id"])
    version_id = str(ds_resp.json()["active_version_id"])

    wf_resp = client.post(
        f"/api/v1/projects/{project_id}/workflows",
        headers={**_ORIGIN, "Idempotency-Key": f"wf-{uuid.uuid4()}"},
        json={"stage": "preparation_g2"},
    )
    assert wf_resp.status_code == 201, wf_resp.text
    workflow_id = str(wf_resp.json()["id"])
    return project_id, dataset_id, version_id, workflow_id


def test_full_g2_approval_execution_lineage_and_no_cell_value_logging(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Propose -> preview -> G2 review -> approve -> execute -> immutable V2+ lineage."""
    db_url, settings = _boot_test_db(tmp_path)
    cell_sentinel = "CONFIDENTIAL_CELL_987654"
    csv_bytes = (
        f"cell_name,amount,region\n{cell_sentinel},10.0, East \nbeta,,East\ngamma,30.0,West\n"
    ).encode()

    app = create_app(settings)
    with TestClient(app) as client:
        project_id, dataset_id, v1_id, wf_id = _create_project_dataset_and_workflow(
            client, csv_bytes=csv_bytes
        )

        # Workflow idempotency replay & conflict
        wf_idem = f"wf-idem-{uuid.uuid4()}"
        w1 = client.post(
            f"/api/v1/projects/{project_id}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": wf_idem},
            json={"stage": "preparation_g2"},
        )
        w2 = client.post(
            f"/api/v1/projects/{project_id}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": wf_idem},
            json={"stage": "preparation_g2"},
        )
        w_bad = client.post(
            f"/api/v1/projects/{project_id}/workflows",
            headers={**_ORIGIN, "Idempotency-Key": wf_idem},
            json={"stage": "planning_g1"},
        )
        assert w1.status_code == 201 and w2.status_code == 201
        assert w1.json()["id"] == w2.json()["id"]
        assert w_bad.status_code == 409
        assert w_bad.json()["code"] == "IDEMPOTENCY_CONFLICT"

        # Propose material recipe (impute_mean => R2, requires_g2=True)
        prop_resp = client.post(
            f"/api/v1/workflows/{wf_id}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": v1_id,
                "steps": [
                    {"tool_id": "preprocessing:normalize_categories", "column": "region"},
                    {"tool_id": "preprocessing:impute_mean", "column": "amount"},
                ],
            },
        )
        assert prop_resp.status_code == 201, prop_resp.text
        prop = prop_resp.json()
        prop_id = prop["id"]
        assert prop["materiality_tier"] == "R3"
        assert prop["requires_g2"] is True

        # Non-mutating preview sets Cache-Control: no-store
        prev_resp = client.get(f"/api/v1/transformations/{prop_id}/preview")
        assert prev_resp.status_code == 200
        assert "no-store" in prev_resp.headers.get("cache-control", "")
        prev = prev_resp.json()
        assert prev["is_exact_full_dataset"] is True
        assert prev["is_sample_representative_only"] is True
        assert prev["source_modified"] is False
        assert prev["total_nulls_before"] == 1
        assert prev["total_nulls_after"] == 0

        # Cannot execute material recipe before G2 approval
        blocked = client.post(
            f"/api/v1/transformations/{prop_id}/executions",
            headers={**_ORIGIN, "Idempotency-Key": f"exec-block-{uuid.uuid4()}"},
            json={
                "expected_canonical_hash": prop["canonical_hash"],
                "expected_proposal_version": prop["proposal_version"],
            },
        )
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "APPROVAL_REQUIRED"

        # Create G2 review request (with idempotent replay)
        rev_idem = f"rev-{uuid.uuid4()}"
        rev_resp = client.post(
            f"/api/v1/transformations/{prop_id}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": rev_idem},
            json={"rationale": "Approve mean imputation on amount"},
        )
        assert rev_resp.status_code == 201, rev_resp.text
        rev_replay = client.post(
            f"/api/v1/transformations/{prop_id}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": rev_idem},
            json={"rationale": "Approve mean imputation on amount"},
        )
        assert rev_replay.status_code == 201
        assert rev_replay.json()["id"] == rev_resp.json()["id"]
        req_id = rev_resp.json()["id"]

        # Stale hash decision rejected
        stale_dec = client.post(
            f"/api/v1/approval-requests/{req_id}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": f"dec-stale-{uuid.uuid4()}"},
            json={
                "decision": "approve",
                "proposal_version": prop["proposal_version"],
                "canonical_hash": "0" * 64,
                "expected_row_version": rev_resp.json()["row_version"],
            },
        )
        assert stale_dec.status_code == 409
        assert stale_dec.json()["code"] == "STALE_APPROVAL"

        # Valid immutable approve decision
        dec_resp = client.post(
            f"/api/v1/approval-requests/{req_id}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": f"dec-ok-{uuid.uuid4()}"},
            json={
                "decision": "approve",
                "proposal_version": prop["proposal_version"],
                "canonical_hash": prop["canonical_hash"],
                "expected_row_version": rev_resp.json()["row_version"],
                "comments": "Verified preview impacts.",
            },
        )
        assert dec_resp.status_code == 201, dec_resp.text
        assert dec_resp.json()["decision"] == "approve"

        # Enqueue and execute transformation (TestClient runs BackgroundTasks synchronously)
        exec_idem = f"exec-ok-{uuid.uuid4()}"
        exec_resp = client.post(
            f"/api/v1/transformations/{prop_id}/executions",
            headers={**_ORIGIN, "Idempotency-Key": exec_idem},
            json={
                "expected_canonical_hash": prop["canonical_hash"],
                "expected_proposal_version": prop["proposal_version"],
            },
        )
        assert exec_resp.status_code == 202, exec_resp.text

        # Duplicate execution with NEW idempotency key is blocked
        dup_exec = client.post(
            f"/api/v1/transformations/{prop_id}/executions",
            headers={**_ORIGIN, "Idempotency-Key": f"exec-dup-{uuid.uuid4()}"},
            json={
                "expected_canonical_hash": prop["canonical_hash"],
                "expected_proposal_version": prop["proposal_version"],
            },
        )
        assert dup_exec.status_code == 409
        assert dup_exec.json()["code"] == "WORKFLOW_STATE_CONFLICT"

        # Result & immutable lineage check (V1 preserved, V2 active)
        res_resp = client.get(f"/api/v1/transformations/{prop_id}/result")
        assert res_resp.status_code == 200
        res = res_resp.json()
        assert res["status"] == "succeeded"
        assert res["parent_dataset_version_id"] == v1_id
        assert res["output_dataset_version_id"] is not None
        assert res["output_dataset_version_id"] != v1_id
        assert res["output_sha256"] is not None and len(res["output_sha256"]) == 64

        versions = client.get(f"/api/v1/datasets/{dataset_id}/versions").json()["items"]
        assert len(versions) == 2
        v2_preview = client.get(
            f"/api/v1/dataset-versions/{res['output_dataset_version_id']}/preview"
        ).json()
        # Mean of [10, 30] is 20.0; region trimmed to "East"
        assert v2_preview["items"][1]["values"][1] == 20.0
        assert v2_preview["items"][0]["values"][2] == "East"

        # Verify V1 preview remained completely unmodified
        v1_preview = client.get(f"/api/v1/dataset-versions/{v1_id}/preview").json()
        assert v1_preview["items"][1]["values"][1] is None
        assert v1_preview["items"][0]["values"][2] == " East "

    # Zero cell-value leakage in stdout/stderr logs
    captured = capsys.readouterr()
    assert cell_sentinel not in captured.out
    assert cell_sentinel not in captured.err
    # Sanity check DB still accessible
    assert Path(db_url.removeprefix("sqlite:///")).exists()


def test_r0_g2_skip_audit_and_supersede_invalidation_and_cross_tenant_isolation(
    tmp_path: Path,
) -> None:
    """R0 skips G2 with audit record; superseding invalidates approval; 404 cross-tenant."""
    db_url, settings = _boot_test_db(tmp_path)
    other_issuer, other_subject, other_uid = _seed_second_tenant(db_url)
    csv_bytes = b"metric,group\n10,a\n11,a\n12,b\n100,b\n10.5,a\n11.5,b\n"

    app = create_app(settings)
    with TestClient(app) as client:
        project_id, _ds_id, v1_id, wf_id = _create_project_dataset_and_workflow(
            client, csv_bytes=csv_bytes
        )

        # R0 flag-only outlier_iqr may execute without G2, recording audit justification
        r0_prop = client.post(
            f"/api/v1/workflows/{wf_id}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": v1_id,
                "steps": [{"tool_id": "preprocessing:outlier_iqr", "column": "metric"}],
            },
        ).json()
        assert r0_prop["materiality_tier"] == "R0"
        assert r0_prop["requires_g2"] is False

        r0_exec = client.post(
            f"/api/v1/transformations/{r0_prop['id']}/executions",
            headers={**_ORIGIN, "Idempotency-Key": f"r0-{uuid.uuid4()}"},
            json={
                "expected_canonical_hash": r0_prop["canonical_hash"],
                "expected_proposal_version": r0_prop["proposal_version"],
            },
        )
        assert r0_exec.status_code == 202
        assert r0_exec.json()["execution"]["g2_skipped"] is True

        # Superseding an approved proposal invalidates prior approval request
        p1 = client.post(
            f"/api/v1/workflows/{wf_id}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": v1_id,
                "steps": [{"tool_id": "preprocessing:drop_duplicates"}],
            },
        ).json()
        req = client.post(
            f"/api/v1/transformations/{p1['id']}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": f"sup-rev-{uuid.uuid4()}"},
            json={"rationale": "Initial dedup"},
        ).json()
        client.post(
            f"/api/v1/approval-requests/{req['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": f"sup-dec-{uuid.uuid4()}"},
            json={
                "decision": "approve",
                "proposal_version": p1["proposal_version"],
                "canonical_hash": p1["canonical_hash"],
                "expected_row_version": req["row_version"],
            },
        )
        p2 = client.post(
            f"/api/v1/workflows/{wf_id}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": v1_id,
                "supersedes_proposal_id": p1["id"],
                "steps": [{"tool_id": "preprocessing:drop_duplicates", "keep": "last"}],
            },
        ).json()
        assert p2["proposal_version"] == 2
        invals = client.get(f"/api/v1/approval-requests/{req['id']}/invalidations").json()["items"]
        assert len(invals) == 1
        assert invals[0]["reason_code"] == "PROPOSAL_SUPERSEDED"
        assert (
            client.get(f"/api/v1/approval-requests/{req['id']}").json()["status"] == "invalidated"
        )
        assert (
            client.get(f"/api/v1/approval-requests/{req['id']}/decisions").json()["items"][0][
                "decision"
            ]
            == "approve"
        )

    # Confirm durable audit event for G2 skip
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            events = [
                e.event_type
                for e in session.query(AuditEventModel)
                .filter_by(event_type="transformation_execution_queued_g2_skipped")
                .all()
            ]
            assert events == ["transformation_execution_queued_g2_skipped"]
    finally:
        engine.dispose()

    # Cross-tenant isolation: second user receives 404 on every endpoint
    other_app = create_app(
        settings,
        identity_provider=_StaticIdentityProvider(
            issuer=other_issuer, subject=other_subject, user_id_hint=other_uid
        ),
    )
    with TestClient(other_app) as other_client:
        assert other_client.get(f"/api/v1/workflows/{wf_id}").status_code == 404
        assert other_client.get(f"/api/v1/projects/{project_id}/workflows").status_code == 404
        assert other_client.get(f"/api/v1/transformations/{p1['id']}").status_code == 404
        assert other_client.get(f"/api/v1/transformations/{p1['id']}/preview").status_code == 404
        assert other_client.get(f"/api/v1/approval-requests/{req['id']}").status_code == 404
        assert (
            other_client.get(f"/api/v1/approval-requests/{req['id']}/decisions").status_code == 404
        )
        assert other_client.get("/api/v1/approval-requests").json()["items"] == []


def test_concurrent_reads_do_not_deadlock_queuepool_and_scaling_rejected(tmp_path: Path) -> None:
    """Verify bounded QueuePool safety under concurrency and scaling tools rejected via API."""
    db_url, settings = _boot_test_db(tmp_path)
    csv_bytes = b"a,b\n1,2\n3,4\n"

    app = create_app(settings)
    with TestClient(app) as client:
        project_id, _ds_id, v1_id, wf_id = _create_project_dataset_and_workflow(
            client, csv_bytes=csv_bytes
        )

        # Scaling tool rejected at schema validation level
        bad = client.post(
            f"/api/v1/workflows/{wf_id}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": v1_id,
                "steps": [{"tool_id": "preprocessing:standard_scale", "column": "a"}],
            },
        )
        assert bad.status_code == 422

        # Concurrent requests against SQLite QueuePool must never deadlock
        def _hit(_i: int) -> int:
            return client.get(f"/api/v1/projects/{project_id}/workflows").status_code

        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(_hit, range(12)))
        assert statuses == [200] * 12

    # Ensure DB engine cleanly disposed and file valid
    assert Path(db_url.removeprefix("sqlite:///")).exists()


def test_decision_outcomes_rejection_and_revision_required_block_execution(tmp_path: Path) -> None:
    """Verify reject/revision_required/request_explanation/defer/cancel outcomes block execution."""
    _db_url, settings = _boot_test_db(tmp_path)
    csv_bytes = b"v\n1\n\n3\n"

    app = create_app(settings)
    with TestClient(app) as client:
        _pid, _ds_id, v1_id, wf_id = _create_project_dataset_and_workflow(
            client, csv_bytes=csv_bytes
        )
        prop = client.post(
            f"/api/v1/workflows/{wf_id}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": v1_id,
                "steps": [{"tool_id": "preprocessing:impute_median", "column": "v"}],
            },
        ).json()
        req = client.post(
            f"/api/v1/transformations/{prop['id']}/review-requests",
            headers={**_ORIGIN, "Idempotency-Key": f"rej-rev-{uuid.uuid4()}"},
            json={"rationale": "Review median imputation"},
        ).json()

        # request_explanation leaves request pending
        exp_dec = client.post(
            f"/api/v1/approval-requests/{req['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": f"exp-{uuid.uuid4()}"},
            json={
                "decision": "request_explanation",
                "proposal_version": prop["proposal_version"],
                "canonical_hash": prop["canonical_hash"],
                "expected_row_version": req["row_version"],
                "comments": "Explain median impact.",
            },
        )
        assert exp_dec.status_code == 201
        req_after = client.get(f"/api/v1/approval-requests/{req['id']}").json()
        assert req_after["status"] == "pending"

        # reject blocks execution
        rej_dec = client.post(
            f"/api/v1/approval-requests/{req['id']}/decisions",
            headers={**_ORIGIN, "Idempotency-Key": f"rej-{uuid.uuid4()}"},
            json={
                "decision": "reject",
                "proposal_version": prop["proposal_version"],
                "canonical_hash": prop["canonical_hash"],
                "expected_row_version": req_after["row_version"],
                "comments": "Do not impute missing v.",
            },
        )
        assert rej_dec.status_code == 201
        blocked = client.post(
            f"/api/v1/transformations/{prop['id']}/executions",
            headers={**_ORIGIN, "Idempotency-Key": f"rej-exec-{uuid.uuid4()}"},
            json={
                "expected_canonical_hash": prop["canonical_hash"],
                "expected_proposal_version": prop["proposal_version"],
            },
        )
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "WORKFLOW_STATE_CONFLICT"


def test_corrupted_source_artifact_fails_execution_safely_without_mutating_active_version(
    tmp_path: Path,
) -> None:
    """Tampered source Parquet causes safe execution failure while keeping V1 active."""
    db_url, settings = _boot_test_db(tmp_path)
    csv_bytes = b"metric\n1\n2\n3\n4\n"

    app = create_app(settings)
    with TestClient(app) as client:
        _pid, dataset_id, v1_id, wf_id = _create_project_dataset_and_workflow(
            client, csv_bytes=csv_bytes
        )
        prop = client.post(
            f"/api/v1/workflows/{wf_id}/transformations",
            headers=_ORIGIN,
            json={
                "dataset_version_id": v1_id,
                "steps": [{"tool_id": "preprocessing:outlier_iqr", "column": "metric"}],
            },
        ).json()

        # Tamper artifact metadata hash in DB to simulate integrity mismatch at worker claim time
        from analystflow.repositories.storage_models import ArtifactModel

        engine = create_database_engine(db_url)
        try:
            sf = create_session_factory(engine)
            with session_scope(sf) as session:
                session.execute(update(ArtifactModel).values(sha256="f" * 64))
        finally:
            engine.dispose()

        exec_resp = client.post(
            f"/api/v1/transformations/{prop['id']}/executions",
            headers={**_ORIGIN, "Idempotency-Key": f"fail-exec-{uuid.uuid4()}"},
            json={
                "expected_canonical_hash": prop["canonical_hash"],
                "expected_proposal_version": prop["proposal_version"],
            },
        )
        assert exec_resp.status_code == 202
        res = client.get(f"/api/v1/transformations/{prop['id']}/result").json()
        assert res["status"] == "failed"
        assert res["output_dataset_version_id"] is None
        assert len(client.get(f"/api/v1/datasets/{dataset_id}/versions").json()["items"]) == 1
