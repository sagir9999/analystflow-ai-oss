"""Phase 4.3 integration, security, concurrency, crash-recovery, and lineage tests."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from analystflow.core.errors import (
    AccountDisabledError,
    AuthorizationDeniedError,
    ResourceNotFoundError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.domain.identity import AuthenticatedUser
from analystflow.domain.storage_metadata import (
    ArtifactLifecycleState,
    ArtifactOwnerType,
    ArtifactRead,
    CreationIntentPool,
    CreationIntentState,
    DatasetSourceFormat,
    DatasetStatus,
)
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
    upgrade_database,
)
from analystflow.repositories.identity_models import UserModel
from analystflow.repositories.storage_models import (
    ArtifactModel,
    CreationIntentModel,
)
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.storage_lifecycle_service import StorageLifecycleService
from analystflow.storage import (
    ArtifactCategory,
    ArtifactIntegrityError,
    LocalFilesystemStorageAdapter,
    StorageCleanupError,
    StorageQuotaConfig,
    StorageQuotaExceededError,
    StorageScope,
    StorageState,
)
from analystflow.storage.keys import fs_path

pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.regression]


def _setup_env(
    tmp_path: Path,
    *,
    max_upload_bytes: int = 1024 * 1024,
    project_quota: int = 2 * 1024 * 1024,
    temp_budget: int = 512 * 1024,
    soft_quota: int = 4 * 1024 * 1024,
    hard_quota: int = 8 * 1024 * 1024,
) -> tuple[
    str,
    Path,
    LocalFilesystemStorageAdapter,
    AuthenticatedUser,
    AuthenticatedUser,
    str,
    str,
]:
    rt = tmp_path / "rt"
    db_file = tmp_path / "AnalystFlowAI" / "database" / "lifecycle.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    upgrade_database(db_url)

    quota = StorageQuotaConfig(
        max_upload_bytes=max_upload_bytes,
        project_storage_quota_bytes=project_quota,
        temporary_storage_budget_bytes=temp_budget,
        runtime_soft_quota_bytes=soft_quota,
        runtime_hard_quota_bytes=hard_quota,
        min_free_disk_bytes=1,
    )
    adapter = LocalFilesystemStorageAdapter(runtime_root=rt, quota_config=quota)
    adapter.initialize()

    u1_id = str(uuid.uuid4())
    u2_id = str(uuid.uuid4())
    w1_id = str(uuid.uuid4())
    w2_id = str(uuid.uuid4())
    p1_id = str(uuid.uuid4())
    p2_id = str(uuid.uuid4())
    now = datetime.now(UTC)

    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            session.add_all(
                [
                    UserModel(
                        id=u1_id,
                        status="active",
                        display_name="Owner A",
                        email=None,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    UserModel(
                        id=u2_id,
                        status="active",
                        display_name="Owner B",
                        email=None,
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    WorkspaceModel(
                        id=w1_id,
                        owner_user_id=u1_id,
                        name="WS A",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    WorkspaceModel(
                        id=w2_id,
                        owner_user_id=u2_id,
                        name="WS B",
                        status="active",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ProjectModel(
                        id=p1_id,
                        workspace_id=w1_id,
                        name="Proj A",
                        business_objective="Obj A",
                        description=None,
                        domain="general",
                        status="draft",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    ProjectModel(
                        id=p2_id,
                        workspace_id=w2_id,
                        name="Proj B",
                        business_objective="Obj B",
                        description=None,
                        domain="general",
                        status="draft",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
    finally:
        engine.dispose()

    user_a = AuthenticatedUser(
        user_id=u1_id,
        issuer="local-dev",
        subject="sub-a",
        display_name="Owner A",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=w1_id,
    )
    user_b = AuthenticatedUser(
        user_id=u2_id,
        issuer="local-dev",
        subject="sub-b",
        display_name="Owner B",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=w2_id,
    )
    return db_url, rt, adapter, user_a, user_b, p1_id, p2_id


@pytest.fixture(autouse=True)
def _cleanup_deep_windows_trees(tmp_path: Path) -> object:
    yield
    rt = tmp_path / "rt"
    root_fs = fs_path(rt) if os.name != "nt" else Path("\\\\?\\" + str(rt.resolve(strict=False)))
    if root_fs.exists():
        for current, dirs, files in os.walk(root_fs, topdown=False):
            curr_path = Path(current)
            for fname in files:
                (curr_path / fname).unlink(missing_ok=True)
            for dname in dirs:
                (curr_path / dname).rmdir()
        root_fs.rmdir()


def test_end_to_end_durable_lifecycle_available_only_after_commit(tmp_path: Path) -> None:
    """Verify FINALIZED precedes DB commit and AVAILABLE only occurs with committed DB state."""
    db_url, _rt, adapter, user_a, _user_b, p1_id, _p2_id = _setup_env(tmp_path)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        service = StorageLifecycleService(session_factory=sf, adapter=adapter)

        payload = b"chart-bytes-payload-123"
        digest = hashlib.sha256(payload).hexdigest()

        intent = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=len(payload),
            expected_sha256=digest,
        )
        assert intent.state == CreationIntentState.RESERVED

        staged = service.stage_intent_stream(
            user_a,
            intent_id=intent.id,
            stream=io.BytesIO(payload),
            display_filename="summary.json",
            content_type="application/json",
        )
        verification = service.verify_intent_staging(
            user_a, intent_id=intent.id, staging_ref=staged
        )
        assert verification.verified is True

        finalized = service.finalize_intent_physical(
            user_a, intent_id=intent.id, staging_ref=staged
        )
        assert finalized.state == StorageState.FINALIZED
        # Before DB commit, NO available artifacts are visible to application queries!
        assert service.list_available_artifacts(user_a, project_id=p1_id) == []

        owner_entity = str(uuid.uuid4())
        artifact = service.commit_intent_available(
            user_a,
            intent_id=intent.id,
            owner_type=ArtifactOwnerType.CHART,
            owner_entity_id=owner_entity,
            display_filename="summary.json",
            content_type="application/json",
        )
        assert artifact.lifecycle_state == ArtifactLifecycleState.AVAILABLE
        assert artifact.available_at is not None
        assert artifact.sha256 == digest
        assert artifact.size_bytes == len(payload)
        assert len(service.list_available_artifacts(user_a, project_id=p1_id)) == 1
        refs = service.list_artifact_references(user_a, artifact_id=artifact.id)
        assert len(refs) == 1
        assert refs[0].owner_entity_id == owner_entity

        # Available invariant: pydantic model forbids AVAILABLE without available_at.
        with pytest.raises(ValueError, match="available_at"):
            ArtifactRead(
                id=artifact.id,
                workspace_id=artifact.workspace_id,
                project_id=artifact.project_id,
                created_by_user_id=artifact.created_by_user_id,
                storage_key=artifact.storage_key,
                category=artifact.category,
                size_bytes=artifact.size_bytes,
                sha256=artifact.sha256,
                lifecycle_state=ArtifactLifecycleState.AVAILABLE,
                created_at=artifact.created_at,
                available_at=None,
            )

        # Cannot delete referenced artifact while artifact_references remain.
        with pytest.raises(StorageCleanupError, match="artifact_references"):
            service.delete_artifact_if_unreferenced(
                user_a, project_id=p1_id, artifact_id=artifact.id
            )
    finally:
        engine.dispose()


def test_dataset_v0_immutability_worksheet_selection_and_restoration_lineage(
    tmp_path: Path,
) -> None:
    """Verify V0 original stays immutable across worksheet selection, V1+, and restoration."""
    db_url, _rt, adapter, user_a, _user_b, p1_id, _p2_id = _setup_env(tmp_path)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        service = StorageLifecycleService(session_factory=sf, adapter=adapter)

        ds_id = str(uuid.uuid4())
        v0_bytes = b"xlsx-original-workbook-immutable-v0"
        v0_intent = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            dataset_id=ds_id,
            category=ArtifactCategory.ORIGINAL_DATASET,
            reserved_bytes=len(v0_bytes),
        )
        v0_staged = service.stage_intent_stream(
            user_a, intent_id=v0_intent.id, stream=io.BytesIO(v0_bytes)
        )
        service.finalize_intent_physical(user_a, intent_id=v0_intent.id, staging_ref=v0_staged)
        v0_artifact, dataset = service.persist_original_dataset_metadata(
            user_a,
            intent_id=v0_intent.id,
            dataset_id=ds_id,
            source_format=DatasetSourceFormat.XLSX,
            original_filename="sales_q4.xlsx",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        assert dataset.original_artifact_id == v0_artifact.id
        assert dataset.status == DatasetStatus.PENDING

        ws_sel = service.record_worksheet_selection(
            user_a,
            dataset_id=dataset.id,
            sheet_name="Revenue",
            sheet_index=1,
            header_row_index=0,
            parser_summary_json='{"rows": 120, "cols": 5}',
        )
        assert ws_sel.sheet_name == "Revenue"

        # Commit V1 materialized version referencing worksheet_selection
        v1_bytes = b"parquet-v1-bytes"
        v1_intent = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            dataset_id=ds_id,
            category=ArtifactCategory.DATASET_VERSION,
            reserved_bytes=len(v1_bytes),
        )
        v1_staged = service.stage_intent_stream(
            user_a, intent_id=v1_intent.id, stream=io.BytesIO(v1_bytes)
        )
        service.finalize_intent_physical(user_a, intent_id=v1_intent.id, staging_ref=v1_staged)
        v1_artifact, v1 = service.commit_dataset_version_metadata(
            user_a,
            intent_id=v1_intent.id,
            dataset_id=dataset.id,
            worksheet_selection_id=ws_sel.id,
            schema_json='{"columns": ["region", "revenue"]}',
            row_count=120,
            column_count=2,
        )
        assert v1.version_number == 1

        # Commit V2 derived version
        v2_bytes = b"parquet-v2-transformed"
        v2_intent = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            dataset_id=ds_id,
            category=ArtifactCategory.DATASET_VERSION,
            reserved_bytes=len(v2_bytes),
        )
        v2_staged = service.stage_intent_stream(
            user_a, intent_id=v2_intent.id, stream=io.BytesIO(v2_bytes)
        )
        service.finalize_intent_physical(user_a, intent_id=v2_intent.id, staging_ref=v2_staged)
        _v2_artifact, v2 = service.commit_dataset_version_metadata(
            user_a,
            intent_id=v2_intent.id,
            dataset_id=dataset.id,
            parent_version_id=v1.id,
            schema_json='{"columns": ["region", "revenue", "margin"]}',
            row_count=120,
            column_count=3,
        )
        assert v2.version_number == 2

        # Restoration creates V3 pointing to existing V1 bytes without copying/overwriting V0!
        v3 = service.restore_dataset_version(user_a, dataset_id=dataset.id, target_version_id=v1.id)
        assert v3.version_number == 3
        assert v3.is_restoration is True
        assert v3.parent_version_id == v2.id
        assert v3.artifact_id == v1_artifact.id

        updated_ds = service.get_dataset(user_a, dataset_id=dataset.id)
        assert updated_ds.active_version_id == v3.id
        assert updated_ds.status == DatasetStatus.ACTIVE
        assert updated_ds.original_artifact_id == v0_artifact.id

        # V0 bytes on physical disk remain intact and verified.
        v0_scope = StorageScope(
            workspace_id=user_a.configured_workspace_id or "",
            project_id=p1_id,
            dataset_id=ds_id,
        )
        v0_check = adapter.verify_hash(
            scope=v0_scope,
            storage_key=v0_artifact.storage_key,
            expected_sha256=v0_artifact.sha256,
            expected_size_bytes=len(v0_bytes),
        )
        assert v0_check.verified is True

        # Cannot delete V0 or V1 while referenced by dataset & versions.
        with pytest.raises(StorageCleanupError):
            service.delete_artifact_if_unreferenced(
                user_a, project_id=p1_id, artifact_id=v0_artifact.id
            )
        with pytest.raises(StorageCleanupError):
            service.delete_artifact_if_unreferenced(
                user_a, project_id=p1_id, artifact_id=v1_artifact.id
            )
    finally:
        engine.dispose()


def test_crash_recovery_reconciliation_cleans_orphans_and_preserves_committed(
    tmp_path: Path,
) -> None:
    """Simulate crashes at staging, post-finalize pre-commit, and post-commit boundaries."""
    db_url, _rt, adapter, user_a, user_b, p1_id, _p2_id = _setup_env(tmp_path)
    engine = create_database_engine(db_url)
    try:
        sf: sessionmaker = create_session_factory(engine)
        service = StorageLifecycleService(session_factory=sf, adapter=adapter, lease_ttl_seconds=1)

        # 0. Existing committed AVAILABLE artifact must never be disturbed by reconciliation.
        keep_bytes = b"committed-keep-safe"
        keep_intent = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=len(keep_bytes),
        )
        keep_staged = service.stage_intent_stream(
            user_a, intent_id=keep_intent.id, stream=io.BytesIO(keep_bytes)
        )
        service.finalize_intent_physical(user_a, intent_id=keep_intent.id, staging_ref=keep_staged)
        keep_artifact = service.commit_intent_available(
            user_a,
            intent_id=keep_intent.id,
            owner_type=ArtifactOwnerType.CHART,
            owner_entity_id=str(uuid.uuid4()),
        )

        # 1. Crash during RESERVED (never staged)
        i_reserved = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=100,
        )
        # 2. Crash during STAGING (orphan .stage file on disk)
        i_staging = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=64,
        )
        staging_ref = service.stage_intent_stream(
            user_a, intent_id=i_staging.id, stream=io.BytesIO(b"crashed-staging-payload")
        )
        # 3. Crash AFTER physical finalize_staged BEFORE DB commit (unreferenced finalized bytes!)
        i_orphan = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.REPORT_ARTIFACT,
            reserved_bytes=64,
        )
        orphan_staged = service.stage_intent_stream(
            user_a, intent_id=i_orphan.id, stream=io.BytesIO(b"crashed-finalized-orphan")
        )
        orphan_finalized = service.finalize_intent_physical(
            user_a, intent_id=i_orphan.id, staging_ref=orphan_staged
        )
        scope_a = StorageScope(
            workspace_id=user_a.configured_workspace_id or "",
            project_id=p1_id,
        )
        assert adapter.exists(scope=scope_a, storage_key=orphan_finalized.storage_key) is True
        # Orphan is NOT in available artifacts!
        available_ids = {a.id for a in service.list_available_artifacts(user_a, project_id=p1_id)}
        assert orphan_finalized.storage_key.artifact_id not in available_ids

        # 4. Crash AFTER ArtifactModel DB commit but BEFORE intent transitions out of 'finalized'
        i_already_committed = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.PASSPORT_ARTIFACT,
            reserved_bytes=32,
        )
        committed_staged = service.stage_intent_stream(
            user_a, intent_id=i_already_committed.id, stream=io.BytesIO(b"committed-passport")
        )
        committed_finalized = service.finalize_intent_physical(
            user_a, intent_id=i_already_committed.id, staging_ref=committed_staged
        )
        now = datetime.now(UTC)
        with session_scope(sf) as session:
            session.add(
                ArtifactModel(
                    id=committed_finalized.storage_key.artifact_id,
                    workspace_id=scope_a.workspace_id,
                    project_id=p1_id,
                    created_by_user_id=user_a.user_id,
                    storage_key=committed_finalized.storage_key.raw_key,
                    category=ArtifactCategory.PASSPORT_ARTIFACT.value,
                    display_filename=None,
                    content_type=None,
                    size_bytes=committed_finalized.size_bytes,
                    sha256=committed_finalized.sha256,
                    lifecycle_state=ArtifactLifecycleState.AVAILABLE.value,
                    created_at=now,
                    available_at=now,
                )
            )
            # Expire all 4 incomplete intents for deterministic lease-expiry reconciliation
            for iid in (i_reserved.id, i_staging.id, i_orphan.id, i_already_committed.id):
                row = session.get(CreationIntentModel, iid)
                assert row is not None
                row.lease_expires_at = now - timedelta(seconds=60)

        # Tenant B running reconciliation cannot touch Tenant A's intents!
        report_b = service.reconcile_incomplete_intents(user_b)
        assert report_b.inspected_intents == 0

        # Tenant A reconciliation cleans crashed staging/orphans & preserves committed rows.
        report_a = service.reconcile_incomplete_intents(user_a, project_id=p1_id)
        assert report_a.inspected_intents == 4
        assert report_a.aborted_staging_intents == 2
        assert report_a.cleaned_orphaned_finalized_files == 1
        assert report_a.reconciled_already_committed_intents == 1
        assert report_a.errors == ()

        # Physical verification: orphan deleted, staging deleted, committed items preserved.
        assert adapter.exists(scope=scope_a, storage_key=orphan_finalized.storage_key) is False
        assert adapter.exists(scope=scope_a, storage_key=keep_artifact.storage_key) is True
        assert adapter.exists(scope=scope_a, storage_key=committed_finalized.storage_key) is True
        assert adapter.cleanup_staging(scope=scope_a, staging_ref=staging_ref) is False

        # Quota snapshot shows 0 active reserved bytes after cleanup!
        quota_snap = service.get_cross_process_quota_snapshot(user_a, project_id=p1_id)
        assert quota_snap.reserved_project_bytes == 0
    finally:
        engine.dispose()


def test_cross_process_concurrent_quota_reservation_via_independent_engines(
    tmp_path: Path,
) -> None:
    """Two independent SQLAlchemy engines enforce DB-backed quotas atomically without races."""
    db_url, rt, adapter_shared, user_a, _user_b, p1_id, _p2_id = _setup_env(
        tmp_path,
        max_upload_bytes=1024,
        project_quota=512,
        temp_budget=256,
        soft_quota=2048,
        hard_quota=4096,
    )
    adapter_1 = LocalFilesystemStorageAdapter(
        runtime_root=rt, quota_config=adapter_shared.quota_config
    )
    adapter_2 = LocalFilesystemStorageAdapter(
        runtime_root=rt, quota_config=adapter_shared.quota_config
    )
    adapter_1.initialize()
    adapter_2.initialize()

    engine_1 = create_database_engine(db_url)
    engine_2 = create_database_engine(db_url)
    try:
        svc_1 = StorageLifecycleService(
            session_factory=create_session_factory(engine_1), adapter=adapter_1
        )
        svc_2 = StorageLifecycleService(
            session_factory=create_session_factory(engine_2), adapter=adapter_2
        )

        barrier = threading.Barrier(2)
        successes: list[str] = []
        quota_failures: list[Exception] = []
        unexpected: list[Exception] = []
        lock = threading.Lock()

        def _worker(svc: StorageLifecycleService) -> None:
            barrier.wait(timeout=5.0)
            try:
                res = svc.reserve_creation_intent(
                    user_a,
                    project_id=p1_id,
                    category=ArtifactCategory.CHART_ARTIFACT,
                    reserved_bytes=300,
                )
                with lock:
                    successes.append(res.id)
            except StorageQuotaExceededError as exc:
                with lock:
                    quota_failures.append(exc)
            except Exception as exc:  # pragma: no cover - assert catches unexpected errors
                with lock:
                    unexpected.append(exc)

        t1 = threading.Thread(target=_worker, args=(svc_1,))
        t2 = threading.Thread(target=_worker, args=(svc_2,))
        t1.start()
        t2.start()
        t1.join(timeout=10.0)
        t2.join(timeout=10.0)

        assert unexpected == []
        assert len(successes) == 1
        assert len(quota_failures) == 1

        snap = svc_1.get_cross_process_quota_snapshot(user_a, project_id=p1_id)
        assert snap.reserved_project_bytes == 300

        # Temp pool budget enforcement across processes
        with pytest.raises(StorageQuotaExceededError, match="temporary"):
            svc_2.reserve_creation_intent(
                user_a,
                project_id=p1_id,
                category=ArtifactCategory.RESULT_ARTIFACT,
                reserved_bytes=300,
                pool=CreationIntentPool.TEMP,
            )
    finally:
        engine_1.dispose()
        engine_2.dispose()


def test_tenant_isolation_status_enforcement_and_integrity_abort(tmp_path: Path) -> None:
    """Verify tenant isolation, disabled/suspended denial, hash abort, and unreferenced delete."""
    db_url, _rt, adapter, user_a, user_b, p1_id, p2_id = _setup_env(tmp_path)
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        service = StorageLifecycleService(session_factory=sf, adapter=adapter)

        # Cross-tenant project concealed as 404 Not Found
        with pytest.raises(ResourceNotFoundError):
            service.reserve_creation_intent(
                user_b,
                project_id=p1_id,
                category=ArtifactCategory.CHART_ARTIFACT,
                reserved_bytes=16,
            )

        # Expected digest mismatch during verify_intent_staging aborts intent & cleans stage file
        wrong_sha = "0" * 64
        i_bad = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=16,
            expected_sha256=wrong_sha,
        )
        staged = service.stage_intent_stream(
            user_a, intent_id=i_bad.id, stream=io.BytesIO(b"mismatch-bytes")
        )
        with pytest.raises(ArtifactIntegrityError):
            service.verify_intent_staging(user_a, intent_id=i_bad.id, staging_ref=staged)

        with session_scope(sf) as session:
            aborted = session.get(CreationIntentModel, i_bad.id)
            assert aborted is not None
            assert aborted.state == CreationIntentState.ABORTED.value
            assert aborted.reserved_bytes == 0

        # Cannot commit un-finalized intent as AVAILABLE
        i_res = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=16,
        )
        with pytest.raises(WorkflowStateConflictError, match="FINALIZED"):
            service.commit_intent_available(
                user_a,
                intent_id=i_res.id,
                owner_type=ArtifactOwnerType.CHART,
                owner_entity_id=str(uuid.uuid4()),
            )

        # Disabled user denied
        disabled_a = AuthenticatedUser(
            user_id=user_a.user_id,
            issuer=user_a.issuer,
            subject=user_a.subject,
            display_name=user_a.display_name,
            status="disabled",
            auth_mode=user_a.auth_mode,
            configured_workspace_id=user_a.configured_workspace_id,
        )
        with pytest.raises(AccountDisabledError):
            service.list_available_artifacts(disabled_a, project_id=p1_id)

        # Suspended workspace denied
        with session_scope(sf) as session:
            ws_b = session.get(WorkspaceModel, user_b.configured_workspace_id)
            assert ws_b is not None
            ws_b.status = "suspended"
        with pytest.raises(AuthorizationDeniedError):
            service.list_available_artifacts(user_b, project_id=p2_id)

        # Unreferenced finalized/available cleanup works cleanly once artifact_references == 0.
        unreferenced_id = str(uuid.uuid4())
        key_str = (
            f"workspaces/{user_a.configured_workspace_id}/projects/{p1_id}/"
            f"artifacts/charts/{unreferenced_id}"
        )
        scope_a = StorageScope(
            workspace_id=user_a.configured_workspace_id or "",
            project_id=p1_id,
        )
        unreferenced_fin = adapter.put_if_absent(
            scope=scope_a,
            category=ArtifactCategory.CHART_ARTIFACT,
            stream=io.BytesIO(b"orphan-cleanup-ok"),
            artifact_id=unreferenced_id,
        )
        now = datetime.now(UTC)
        with session_scope(sf) as session:
            session.add(
                ArtifactModel(
                    id=unreferenced_id,
                    workspace_id=scope_a.workspace_id,
                    project_id=p1_id,
                    created_by_user_id=user_a.user_id,
                    storage_key=key_str,
                    category=ArtifactCategory.CHART_ARTIFACT.value,
                    display_filename=None,
                    content_type=None,
                    size_bytes=unreferenced_fin.size_bytes,
                    sha256=unreferenced_fin.sha256,
                    lifecycle_state=ArtifactLifecycleState.AVAILABLE.value,
                    created_at=now,
                    available_at=now,
                )
            )
        assert (
            service.delete_artifact_if_unreferenced(
                user_a, project_id=p1_id, artifact_id=unreferenced_id
            )
            is True
        )
        assert adapter.exists(scope=scope_a, storage_key=unreferenced_fin.storage_key) is False
    finally:
        engine.dispose()


def test_quota_boundaries_validation_and_stream_abort_cleanup(tmp_path: Path) -> None:
    """Verify max_upload, hard/soft runtime quota, stream overflow abort, and UUID guards."""
    db_url, _rt, adapter, user_a, _user_b, p1_id, _p2_id = _setup_env(
        tmp_path,
        max_upload_bytes=64,
        project_quota=150,
        temp_budget=100,
        soft_quota=100,
        hard_quota=180,
    )
    engine = create_database_engine(db_url)
    try:
        sf = create_session_factory(engine)
        service = StorageLifecycleService(session_factory=sf, adapter=adapter)

        with pytest.raises(ValidationAppError, match="UUID"):
            service.list_available_artifacts(user_a, project_id="not-a-uuid")
        with pytest.raises(ValidationAppError, match="negative"):
            service.reserve_creation_intent(
                user_a,
                project_id=p1_id,
                category=ArtifactCategory.CHART_ARTIFACT,
                reserved_bytes=-1,
            )
        with pytest.raises(StorageQuotaExceededError, match="max upload"):
            service.reserve_creation_intent(
                user_a,
                project_id=p1_id,
                category=ArtifactCategory.ORIGINAL_DATASET,
                reserved_bytes=128,
            )

        # Runtime soft quota warning triggers at >= 100 without failing; hard blocks > 180.
        i_soft = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=120,
        )
        snap = service.get_cross_process_quota_snapshot(user_a, project_id=p1_id)
        assert snap.soft_quota_warning is True
        with pytest.raises(StorageQuotaExceededError, match="hard storage quota"):
            service.reserve_creation_intent(
                user_a,
                project_id=p1_id,
                category=ArtifactCategory.RESULT_ARTIFACT,
                reserved_bytes=80,
                pool=CreationIntentPool.TEMP,
            )

        # Streaming more bytes than remaining hard quota triggers abort + staging cleanup.
        i_small = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=10,
        )
        with pytest.raises(StorageQuotaExceededError):
            service.stage_intent_stream(
                user_a,
                intent_id=i_small.id,
                stream=io.BytesIO(b"x" * 120),
                max_object_bytes=200,
            )
        with session_scope(sf) as session:
            aborted = session.get(CreationIntentModel, i_small.id)
            assert aborted is not None
            assert aborted.state == CreationIntentState.ABORTED.value
            assert aborted.reserved_bytes == 0

        # Non-XLSX dataset rejects worksheet selection cleanly
        ds_id = str(uuid.uuid4())
        csv_intent = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            dataset_id=ds_id,
            category=ArtifactCategory.ORIGINAL_DATASET,
            reserved_bytes=8,
        )
        # Release prior reserved bytes first via reconciliation (include_unexpired=True)
        service.reconcile_incomplete_intents(user_a, include_unexpired=True)
        csv_intent = service.reserve_creation_intent(
            user_a,
            project_id=p1_id,
            dataset_id=ds_id,
            category=ArtifactCategory.ORIGINAL_DATASET,
            reserved_bytes=8,
        )
        staged_csv = service.stage_intent_stream(
            user_a, intent_id=csv_intent.id, stream=io.BytesIO(b"a,b\n1,2")
        )
        service.finalize_intent_physical(user_a, intent_id=csv_intent.id, staging_ref=staged_csv)
        service.persist_original_dataset_metadata(
            user_a,
            intent_id=csv_intent.id,
            dataset_id=ds_id,
            source_format=DatasetSourceFormat.CSV,
            original_filename="mini.csv",
        )
        with pytest.raises(ValidationAppError, match="XLSX"):
            service.record_worksheet_selection(
                user_a, dataset_id=ds_id, sheet_name="Sheet1", sheet_index=0
            )
        _ = i_soft
    finally:
        engine.dispose()


def test_true_os_multiprocess_quota_contention(tmp_path: Path) -> None:
    """Two separate OS child processes race via BEGIN IMMEDIATE against shared SQLite quota."""
    db_url, rt, _adapter, user_a, _user_b, p1_id, _p2_id = _setup_env(
        tmp_path,
        max_upload_bytes=1024,
        project_quota=512,
        temp_budget=256,
        soft_quota=2048,
        hard_quota=4096,
    )
    worker_script = tmp_path / "mp_quota_worker.py"
    worker_script.write_text(
        """
import json
import os
import sys
import time
from pathlib import Path
from analystflow.domain.identity import AuthenticatedUser
from analystflow.infrastructure.database import create_database_engine, create_session_factory
from analystflow.services.storage_lifecycle_service import StorageLifecycleService
from analystflow.storage import (
    ArtifactCategory,
    LocalFilesystemStorageAdapter,
    StorageQuotaConfig,
    StorageQuotaExceededError,
)

cfg = json.loads(sys.argv[1])
ready_file = Path(cfg["ready_file"])
go_file = Path(cfg["go_file"])
quota = StorageQuotaConfig(
    max_upload_bytes=1024,
    project_storage_quota_bytes=512,
    temporary_storage_budget_bytes=256,
    runtime_soft_quota_bytes=2048,
    runtime_hard_quota_bytes=4096,
    min_free_disk_bytes=1,
)
adapter = LocalFilesystemStorageAdapter(runtime_root=Path(cfg["rt"]), quota_config=quota)
adapter.initialize()
engine = create_database_engine(cfg["db_url"])
try:
    sf = create_session_factory(engine)
    svc = StorageLifecycleService(session_factory=sf, adapter=adapter)
    user = AuthenticatedUser(
        user_id=cfg["user_id"],
        issuer="local-dev",
        subject="sub-a",
        display_name="Owner A",
        status="active",
        auth_mode="development_loopback",
        configured_workspace_id=cfg["workspace_id"],
    )
    ready_file.write_text(str(os.getpid()), encoding="utf-8")
    deadline = time.monotonic() + 10.0
    while not go_file.exists():
        if time.monotonic() > deadline:
            raise TimeoutError("Timed out waiting for parent barrier.")
        time.sleep(0.01)
    try:
        intent = svc.reserve_creation_intent(
            user,
            project_id=cfg["project_id"],
            category=ArtifactCategory.CHART_ARTIFACT,
            reserved_bytes=300,
        )
        print(json.dumps({"pid": os.getpid(), "status": "ok", "intent_id": intent.id}))
    except StorageQuotaExceededError:
        print(json.dumps({"pid": os.getpid(), "status": "quota_exceeded"}))
finally:
    engine.dispose()
""".strip(),
        encoding="utf-8",
    )

    ready_0 = tmp_path / "ready_0.flag"
    ready_1 = tmp_path / "ready_1.flag"
    go_file = tmp_path / "go.flag"
    payload_0 = json.dumps(
        {
            "db_url": db_url,
            "rt": str(rt),
            "user_id": user_a.user_id,
            "workspace_id": user_a.configured_workspace_id,
            "project_id": p1_id,
            "ready_file": str(ready_0),
            "go_file": str(go_file),
        }
    )
    payload_1 = json.dumps(
        {
            "db_url": db_url,
            "rt": str(rt),
            "user_id": user_a.user_id,
            "workspace_id": user_a.configured_workspace_id,
            "project_id": p1_id,
            "ready_file": str(ready_1),
            "go_file": str(go_file),
        }
    )
    child_env = dict(os.environ)
    child_env["LOCALAPPDATA"] = str(tmp_path)

    p0 = subprocess.Popen(  # noqa: S603
        [sys.executable, str(worker_script), payload_0],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=child_env,
    )
    p1 = subprocess.Popen(  # noqa: S603
        [sys.executable, str(worker_script), payload_1],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=child_env,
    )
    try:
        import time

        deadline = time.monotonic() + 10.0
        while not (ready_0.exists() and ready_1.exists()):
            if p0.poll() is not None or p1.poll() is not None:
                break
            if time.monotonic() > deadline:
                pytest.fail("OS child processes did not signal readiness before timeout.")
            time.sleep(0.01)
        go_file.write_text("go", encoding="utf-8")

        out0, err0 = p0.communicate(timeout=15)
        out1, err1 = p1.communicate(timeout=15)
        assert p0.returncode == 0, f"Child 0 failed: {err0}"
        assert p1.returncode == 0, f"Child 1 failed: {err1}"

        res0 = json.loads(out0.strip().splitlines()[-1])
        res1 = json.loads(out1.strip().splitlines()[-1])
        assert res0["pid"] != res1["pid"]
        assert os.getpid() not in (res0["pid"], res1["pid"])
        assert sorted([res0["status"], res1["status"]]) == ["ok", "quota_exceeded"]
    finally:
        for proc in (p0, p1):
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    engine = create_database_engine(db_url)
    try:
        adapter_check = LocalFilesystemStorageAdapter(runtime_root=rt)
        adapter_check.initialize()
        svc_check = StorageLifecycleService(
            session_factory=create_session_factory(engine), adapter=adapter_check
        )
        snap = svc_check.get_cross_process_quota_snapshot(user_a, project_id=p1_id)
        assert snap.reserved_project_bytes == 300
    finally:
        engine.dispose()
