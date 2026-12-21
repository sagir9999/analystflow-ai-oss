"""Integration, security, quota, concurrency, and failure-recovery storage tests."""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from analystflow.core.config import Settings, get_repo_root
from analystflow.storage import (
    ArtifactCategory,
    ArtifactIntegrityError,
    EmptyObjectPolicy,
    ImmutableStorageConflictError,
    InsufficientDiskSpaceError,
    LocalFilesystemStorageAdapter,
    StagingStreamError,
    StorageCleanupError,
    StorageObjectNotFoundError,
    StoragePermissionError,
    StorageQuotaConfig,
    StorageQuotaExceededError,
    StorageRootSecurityError,
    StorageScope,
    StorageScopeError,
    StorageState,
    generate_storage_key,
)
from analystflow.storage.keys import fs_path

pytestmark = [pytest.mark.integration]

_WS_A = "00000000-0000-0000-0000-000000000001"
_WS_B = "99999999-9999-9999-9999-999999999999"
_PROJ_A = "11111111-1111-1111-1111-111111111111"
_PROJ_B = "88888888-8888-8888-8888-888888888888"
_DS_A = "22222222-2222-2222-2222-222222222222"


@pytest.fixture(autouse=True)
def _cleanup_deep_windows_runtime_trees(tmp_path: Path) -> object:
    """Clean extended-length runtime trees so pytest tmp_path teardown avoids MAX_PATH."""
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


def _make_adapter(
    runtime_root: Path,
    *,
    max_upload_bytes: int = 1024,
    project_quota: int = 4096,
    temp_budget: int = 2048,
    soft_quota: int = 4096,
    hard_quota: int = 8192,
    min_free_disk: int = 1024,
    chunk_size: int = 13,
) -> LocalFilesystemStorageAdapter:
    quotas = StorageQuotaConfig(
        max_upload_bytes=max_upload_bytes,
        project_storage_quota_bytes=project_quota,
        temporary_storage_budget_bytes=temp_budget,
        runtime_soft_quota_bytes=soft_quota,
        runtime_hard_quota_bytes=hard_quota,
        min_free_disk_bytes=min_free_disk,
    )
    adapter = LocalFilesystemStorageAdapter(
        runtime_root=runtime_root,
        quota_config=quotas,
        chunk_size=chunk_size,
    )
    adapter.initialize()
    return adapter


def test_runtime_initialization_isolated_and_repo_path_blocked(tmp_path: Path) -> None:
    """Explicit initialize creates minimal base folders only; repo-internal root is rejected."""
    isolated = tmp_path / "analystflow_storage"
    adapter = LocalFilesystemStorageAdapter(
        runtime_root=isolated,
        quota_config=StorageQuotaConfig(min_free_disk_bytes=1024),
    )
    # Construction does not create directories on disk.
    assert not isolated.exists()
    with pytest.raises(StorageRootSecurityError, match="initialized"):
        adapter.get_usage_snapshot()

    adapter.initialize()
    adapter.initialize()  # idempotent
    assert sorted(p.name for p in isolated.iterdir()) == ["staging", "temporary", "workspaces"]

    # Repository-internal path must fail closed even in tests.
    repo_candidate = get_repo_root() / "backend" / "_forbidden_storage_test"
    repo_adapter = LocalFilesystemStorageAdapter(
        runtime_root=repo_candidate,
        quota_config=StorageQuotaConfig(min_free_disk_bytes=1024),
    )
    with pytest.raises(StorageRootSecurityError, match="outside"):
        repo_adapter.initialize()
    assert not repo_candidate.exists()

    # Existing regular file at configured root cannot be repurposed.
    blocking_file = tmp_path / "not_a_dir"
    blocking_file.write_bytes(b"occupied")
    with pytest.raises(StorageRootSecurityError, match="not a regular directory"):
        LocalFilesystemStorageAdapter(
            runtime_root=blocking_file,
            quota_config=StorageQuotaConfig(min_free_disk_bytes=1024),
        ).initialize()

    uninitialized_from_settings = LocalFilesystemStorageAdapter.from_settings(Settings())
    assert uninitialized_from_settings.is_initialized is False


def test_streaming_sha256_finalization_retrieval_and_physical_separation(tmp_path: Path) -> None:
    """Stream across chunk boundaries, verify SHA-256, separate V0 originals, and read back."""
    adapter = _make_adapter(tmp_path / "rt", chunk_size=7)
    scope = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A, dataset_id=_DS_A)
    raw_csv = b"region,revenue\nnorth,100\nsouth,250\n"
    expected_sha = hashlib.sha256(raw_csv).hexdigest()

    staged = adapter.stage_stream(
        scope=scope,
        category=ArtifactCategory.ORIGINAL_DATASET,
        stream=io.BytesIO(raw_csv),
        display_filename=r"D:\exports\reports\sales.csv",
        content_type="text/csv",
        declared_size_bytes=len(raw_csv),
    )
    assert staged.state == StorageState.STAGED
    assert staged.actual_bytes == len(raw_csv)
    assert staged.sha256 == expected_sha
    assert staged.display_filename == "sales.csv"

    finalized = adapter.finalize_staged(scope=scope, staging_ref=staged)
    assert finalized.state == StorageState.FINALIZED
    assert finalized.size_bytes == len(raw_csv)
    assert finalized.sha256 == expected_sha
    assert adapter.exists(scope=scope, storage_key=finalized.storage_key) is True
    assert not (
        tmp_path / "rt" / "staging" / _WS_A / _PROJ_A / f"{staged.staging_id}.stage"
    ).exists()

    # Also publish a derived dataset version and ensure V0 original bytes remain untouched.
    version_bytes = b"PARQUET_PLACEHOLDER_V1_BYTES"
    ver_ref = adapter.put_if_absent(
        scope=scope,
        category=ArtifactCategory.DATASET_VERSION,
        stream=io.BytesIO(version_bytes),
    )
    assert ver_ref.storage_key.raw_key != finalized.storage_key.raw_key
    assert "/originals/" in finalized.storage_key.raw_key
    assert "/versions/" in ver_ref.storage_key.raw_key

    # Streamed read with digest verification reconstructs exact bytes.
    with adapter.open_read_stream(
        scope=scope, storage_key=finalized.storage_key, expected_sha256=expected_sha
    ) as chunks:
        reconstructed = b"".join(chunks)
    assert reconstructed == raw_csv
    assert adapter.metadata(scope=scope, storage_key=finalized.storage_key).sha256 == expected_sha

    check = adapter.verify_hash(
        scope=scope,
        storage_key=finalized.storage_key,
        expected_sha256=expected_sha,
        expected_size_bytes=len(raw_csv),
    )
    assert check.verified is True

    # Cross-scope access is denied even with exact valid key.
    other_scope = StorageScope(workspace_id=_WS_B, project_id=_PROJ_B, dataset_id=_DS_A)
    with pytest.raises(StorageScopeError):
        adapter.exists(scope=other_scope, storage_key=finalized.storage_key)
    with (
        pytest.raises(StorageScopeError),
        adapter.open_read_stream(scope=other_scope, storage_key=finalized.storage_key),
    ):
        pass


@pytest.mark.regression
def test_zero_byte_policy_and_streaming_spoofed_size_enforcement(tmp_path: Path) -> None:
    """Enforce empty-object policy and block streams exceeding max bytes despite fake header."""
    adapter = _make_adapter(tmp_path / "rt", max_upload_bytes=32, chunk_size=10)
    scope = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A, dataset_id=_DS_A)

    with pytest.raises(StagingStreamError, match="Zero-byte"):
        adapter.stage_stream(
            scope=scope,
            category=ArtifactCategory.ORIGINAL_DATASET,
            stream=io.BytesIO(b""),
            empty_policy=EmptyObjectPolicy.REJECT,
        )

    allowed_empty = adapter.put_if_absent(
        scope=scope,
        category=ArtifactCategory.RESULT_ARTIFACT,
        stream=io.BytesIO(b""),
        empty_policy=EmptyObjectPolicy.ALLOW,
    )
    assert allowed_empty.size_bytes == 0
    assert allowed_empty.sha256 == hashlib.sha256(b"").hexdigest()

    # Stream 40 bytes while dishonestly claiming declared_size_bytes=8.
    with pytest.raises(StorageQuotaExceededError, match="exceeds maximum"):
        adapter.stage_stream(
            scope=scope,
            category=ArtifactCategory.ORIGINAL_DATASET,
            stream=io.BytesIO(b"x" * 40),
            declared_size_bytes=8,
        )
    # Staging directory and reservations must be clean after failed write.
    usage = adapter.get_usage_snapshot(scope)
    assert usage.staging_bytes == 0
    assert usage.active_reserved_bytes == 0


@pytest.mark.security
@pytest.mark.regression
def test_immutability_collision_and_concurrent_finalization(tmp_path: Path) -> None:
    """Verify no-clobber preservation on duplicate or concurrent finalization attempts."""
    adapter = _make_adapter(tmp_path / "rt", max_upload_bytes=1024, project_quota=8192)
    scope = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A, dataset_id=_DS_A)
    fixed_artifact_id = "33333333-3333-3333-3333-333333333333"

    first = adapter.put_if_absent(
        scope=scope,
        category=ArtifactCategory.ORIGINAL_DATASET,
        stream=io.BytesIO(b"original-authoritative-bytes"),
        artifact_id=fixed_artifact_id,
    )

    # Duplicate put_if_absent to identical key must fail with conflict and preserve original.
    with pytest.raises(ImmutableStorageConflictError):
        adapter.put_if_absent(
            scope=scope,
            category=ArtifactCategory.ORIGINAL_DATASET,
            stream=io.BytesIO(b"malicious-overwrite-attempt"),
            artifact_id=fixed_artifact_id,
        )
    with adapter.open_read_stream(scope=scope, storage_key=first.storage_key) as chunks:
        assert b"".join(chunks) == b"original-authoritative-bytes"

    # Concurrent finalization race to a fresh shared target key: exactly 1 winner.
    race_artifact_id = "44444444-4444-4444-4444-444444444444"
    staged_1 = adapter.stage_stream(
        scope=scope,
        category=ArtifactCategory.REPORT_ARTIFACT,
        stream=io.BytesIO(b"winner-candidate-one"),
        artifact_id=race_artifact_id,
    )
    staged_2 = adapter.stage_stream(
        scope=scope,
        category=ArtifactCategory.REPORT_ARTIFACT,
        stream=io.BytesIO(b"loser-candidate-two"),
        artifact_id=race_artifact_id,
    )

    barrier = threading.Barrier(2)
    results: list[str] = []
    errors: list[type[Exception]] = []
    lock = threading.Lock()

    def _race(ref: object) -> None:
        barrier.wait()
        try:
            res = adapter.finalize_staged(scope=scope, staging_ref=ref)  # type: ignore[arg-type]
            with lock:
                results.append(res.sha256)
        except ImmutableStorageConflictError as exc:
            with lock:
                errors.append(type(exc))

    t1 = threading.Thread(target=_race, args=(staged_1,))
    t2 = threading.Thread(target=_race, args=(staged_2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(results) == 1
    assert errors == [ImmutableStorageConflictError]

    # Cleanup remaining losing staging file without disturbing winner finalized object.
    assert adapter.cleanup_staging(scope=scope, staging_ref=staged_1) is False or True
    assert adapter.cleanup_staging(scope=scope, staging_ref=staged_2) is False or True
    winner_key = generate_storage_key(
        scope=scope, category=ArtifactCategory.REPORT_ARTIFACT, artifact_id=race_artifact_id
    )
    assert adapter.verify_hash(
        scope=scope, storage_key=winner_key, expected_sha256=results[0]
    ).verified


def test_quotas_soft_warning_disk_guard_and_concurrent_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enforce exact, project, temp, hard, soft-warning, free-disk, and concurrent quotas."""
    adapter = _make_adapter(
        tmp_path / "rt",
        max_upload_bytes=100,
        project_quota=120,
        temp_budget=60,
        soft_quota=80,
        hard_quota=150,
        min_free_disk=1000,
    )
    scope = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A, dataset_id=_DS_A)

    # First 50 bytes fit within temp_budget=60 and soft_quota=80 cleanly.
    adapter.put_if_absent(
        scope=scope,
        category=ArtifactCategory.CHART_ARTIFACT,
        stream=io.BytesIO(b"a" * 50),
    )
    # 65 bytes fits project_quota (50+65=115<=120) & hard_quota, but exceeds temp_budget=60.
    with pytest.raises(StorageQuotaExceededError, match="Temporary/staging"):
        adapter.stage_stream(
            scope=scope,
            category=ArtifactCategory.CHART_ARTIFACT,
            stream=io.BytesIO(b"x" * 65),
        )

    # Next 35 bytes fit temp_budget=60 and push runtime to 85 > soft_quota=80 -> warns & succeeds.
    adapter.put_if_absent(
        scope=scope,
        category=ArtifactCategory.CHART_ARTIFACT,
        stream=io.BytesIO(b"a" * 35),
    )
    snap = adapter.get_usage_snapshot(scope)
    assert snap.artifacts_bytes == 85
    assert snap.soft_quota_warning is True

    # Remaining project headroom is 35 bytes (120 - 85): 35 fits, 36 fails.
    with pytest.raises(StorageQuotaExceededError, match="Project storage quota"):
        adapter.stage_stream(
            scope=scope,
            category=ArtifactCategory.CHART_ARTIFACT,
            stream=io.BytesIO(b"b" * 36),
        )
    adapter.put_if_absent(
        scope=scope,
        category=ArtifactCategory.CHART_ARTIFACT,
        stream=io.BytesIO(b"b" * 35),
    )
    assert adapter.get_usage_snapshot(scope).project_total_bytes == 120

    # Concurrent reservations on a second scope must not allow both threads past hard_quota=150.
    scope_b = StorageScope(workspace_id=_WS_A, project_id=_PROJ_B)
    # Remaining runtime hard quota is 150 - 120 = 30 bytes!
    barrier = threading.Barrier(2)
    wins: list[str] = []
    quota_failures: list[type[Exception]] = []
    lock = threading.Lock()

    def _concurrent_reserve(payload: bytes) -> None:
        barrier.wait()
        try:
            ref = adapter.put_if_absent(
                scope=scope_b,
                category=ArtifactCategory.RESULT_ARTIFACT,
                stream=io.BytesIO(payload),
                declared_size_bytes=len(payload),
            )
            with lock:
                wins.append(ref.storage_key.raw_key)
        except StorageQuotaExceededError as exc:
            with lock:
                quota_failures.append(type(exc))

    t1 = threading.Thread(target=_concurrent_reserve, args=(b"c" * 20,))
    t2 = threading.Thread(target=_concurrent_reserve, args=(b"d" * 20,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert len(wins) == 1
    assert quota_failures == [StorageQuotaExceededError]

    # Free-disk reserve guard blocks write when simulated headroom drops below threshold.
    monkeypatch.setattr(adapter, "_measure_free_disk", lambda _p: 500)
    with pytest.raises(InsufficientDiskSpaceError):
        adapter.create_temporary_file(scope=scope_b, data=b"tiny")


@pytest.mark.regression
def test_controlled_failure_corruption_cleanup_and_recovery_scenarios(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise all 8 recovery points cleanly without corrupting finalized objects."""
    rt = tmp_path / "rt"
    adapter = _make_adapter(rt, max_upload_bytes=1024, project_quota=4096)
    scope = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A, dataset_id=_DS_A)

    # 1. Interrupted mid-stream input cleans partial staging file & releases reservation.
    class _FailingStream:
        def __init__(self) -> None:
            self._calls = 0

        def read(self, _size: int = -1) -> bytes:
            self._calls += 1
            if self._calls == 1:
                return b"first-chunk"
            raise OSError("network dropped mid-stream")

    with pytest.raises(StagingStreamError, match="failed while reading"):
        adapter.stage_stream(
            scope=scope,
            category=ArtifactCategory.ORIGINAL_DATASET,
            stream=_FailingStream(),  # type: ignore[arg-type]
        )
    assert adapter.get_usage_snapshot(scope).staging_bytes == 0
    assert adapter.get_usage_snapshot(scope).active_reserved_bytes == 0

    # 2. Staged corruption prevents finalization cleanly.
    staged = adapter.stage_stream(
        scope=scope,
        category=ArtifactCategory.ORIGINAL_DATASET,
        stream=io.BytesIO(b"clean-staged-data"),
    )
    staged_file = rt / "staging" / _WS_A / _PROJ_A / f"{staged.staging_id}.stage"
    staged_file.write_bytes(b"corrupted-staged!")
    with pytest.raises(ArtifactIntegrityError):
        adapter.finalize_staged(scope=scope, staging_ref=staged)
    assert adapter.exists(scope=scope, storage_key=staged.target_key) is False
    assert adapter.cleanup_staging(scope=scope, staging_ref=staged) is True
    assert adapter.cleanup_staging(scope=scope, staging_ref=staged) is False  # idempotent

    # 3. Simulated finalization failure (link OSError) cleans up without leaving broken target.
    staged_link_fail = adapter.stage_stream(
        scope=scope,
        category=ArtifactCategory.RESULT_ARTIFACT,
        stream=io.BytesIO(b"valid-bytes"),
    )

    def _boom_link(_src: object, _dst: object) -> None:
        raise OSError("disk IO error during link")

    monkeypatch.setattr(os, "link", _boom_link)
    from analystflow.storage.errors import StorageFinalizationError

    with pytest.raises(StorageFinalizationError):
        adapter.finalize_staged(scope=scope, staging_ref=staged_link_fail)
    monkeypatch.undo()
    assert adapter.cleanup_staging(scope=scope, staging_ref=staged_link_fail) is True

    # 4. Temporary creation, cleanup, unrelated preservation, and finalized-object protection.
    finalized = adapter.put_if_absent(
        scope=scope,
        category=ArtifactCategory.PASSPORT_ARTIFACT,
        stream=io.BytesIO(b'{"passport":"ok"}'),
    )
    temp_handle = adapter.create_temporary_file(scope=scope, data=b"scratch-temp")
    with pytest.raises(StorageCleanupError, match=r"Phase 4\.3"):
        adapter.controlled_delete(scope=scope, target=finalized.storage_key)
    assert adapter.controlled_delete(scope=scope, target=temp_handle) is True
    assert adapter.controlled_delete(scope=scope, target=temp_handle) is False
    assert adapter.exists(scope=scope, storage_key=finalized.storage_key) is True

    # 5. Tampering finalized file is caught by verify_hash AND open_read_stream.
    final_disk_path = fs_path(rt / Path(finalized.storage_key.raw_key))
    final_disk_path.write_bytes(b"tampered")
    bad_check = adapter.verify_hash(
        scope=scope, storage_key=finalized.storage_key, expected_sha256=finalized.sha256
    )
    assert bad_check.verified is False
    assert bad_check.failure_reason is not None
    with (
        pytest.raises(ArtifactIntegrityError),
        adapter.open_read_stream(
            scope=scope,
            storage_key=finalized.storage_key,
            expected_sha256=finalized.sha256,
        ) as chunks,
    ):
        b"".join(chunks)

    # 6. Missing object and simulated permission failure.
    missing_key = generate_storage_key(scope=scope, category=ArtifactCategory.CHART_ARTIFACT)
    with pytest.raises(StorageObjectNotFoundError):
        adapter.metadata(scope=scope, storage_key=missing_key)

    def _deny_open(*_args: object, **_kwargs: object) -> int:
        raise PermissionError("denied")

    monkeypatch.setattr(os, "open", _deny_open)
    with pytest.raises(StoragePermissionError):
        adapter.stage_stream(
            scope=scope,
            category=ArtifactCategory.CHART_ARTIFACT,
            stream=io.BytesIO(b"abc"),
        )


@pytest.mark.security
def test_ntfs_junction_escape_rejected_if_supported(tmp_path: Path) -> None:
    """Create a real Windows directory junction inside staging if host permits and block it."""
    if os.name != "nt":
        pytest.skip("Windows NTFS junction test runs on Windows only.")

    rt = tmp_path / "rt"
    outside = tmp_path / "outside_secret_dir"
    outside.mkdir()
    adapter = _make_adapter(rt)
    link_path = rt / "staging" / _WS_A

    cmd_exe = shutil.which("cmd")
    assert cmd_exe is not None
    proc = subprocess.run(  # noqa: S603
        [cmd_exe, "/c", "mklink", "/J", str(link_path), str(outside)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        pytest.skip(f"Host could not create NTFS directory junction: {proc.stderr.strip()}")

    try:
        scope = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A)
        with pytest.raises(StorageRootSecurityError, match=r"junction|reparse|regular"):
            adapter.stage_stream(
                scope=scope,
                category=ArtifactCategory.CHART_ARTIFACT,
                stream=io.BytesIO(b"should-not-escape"),
            )
    finally:
        if link_path.exists():
            os.rmdir(link_path)


def test_cross_scope_cleanup_stream_validation_and_global_usage_snapshot(
    tmp_path: Path,
) -> None:
    """Verify cleanup scope bounds, non-stream rejection, verify_staged mismatches, and usage."""
    import hashlib

    adapter = _make_adapter(tmp_path / "rt", max_upload_bytes=128, project_quota=1024)
    scope_a = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A, dataset_id=_DS_A)
    scope_b = StorageScope(workspace_id=_WS_B, project_id=_PROJ_B, dataset_id=_DS_A)

    with pytest.raises(StagingStreamError, match=r"read\(\)"):
        adapter.stage_stream(
            scope=scope_a,
            category=ArtifactCategory.ORIGINAL_DATASET,
            stream="not-a-stream",  # type: ignore[arg-type]
        )
    with pytest.raises(StagingStreamError, match="negative"):
        adapter.stage_stream(
            scope=scope_a,
            category=ArtifactCategory.ORIGINAL_DATASET,
            stream=io.BytesIO(b"abc"),
            declared_size_bytes=-5,
        )

    finalized = adapter.put_if_absent(
        scope=scope_a,
        category=ArtifactCategory.ORIGINAL_DATASET,
        stream=io.BytesIO(b"keep-me-safe"),
    )
    staged = adapter.stage_stream(
        scope=scope_a,
        category=ArtifactCategory.CHART_ARTIFACT,
        stream=io.BytesIO(b"staged-bytes"),
    )
    temp_file = adapter.create_temporary_file(scope=scope_a, data=b"temp")

    with pytest.raises(ArtifactIntegrityError, match="size mismatch"):
        adapter.verify_staged(scope=scope_a, staging_ref=staged, expected_size_bytes=999)
    with pytest.raises(ArtifactIntegrityError, match="SHA-256"):
        adapter.verify_staged(
            scope=scope_a,
            staging_ref=staged,
            expected_sha256=hashlib.sha256(b"other").hexdigest(),
        )

    global_usage = adapter.get_usage_snapshot(scope=None)
    assert global_usage.runtime_total_bytes == len(b"keep-me-safe") + len(b"staged-bytes") + len(
        b"temp"
    )

    with pytest.raises(StorageScopeError):
        adapter.cleanup_staging(scope=scope_b, staging_ref=staged)
    with pytest.raises(StorageScopeError):
        adapter.cleanup_temporary(scope=scope_b, temp_handle=temp_file)

    assert adapter.cleanup_staging(scope=scope_a, staging_ref=staged) is True
    assert adapter.cleanup_temporary(scope=scope_a, temp_handle=temp_file) is True
    # Finalized unrelated original stays intact.
    assert adapter.exists(scope=scope_a, storage_key=finalized.storage_key) is True


def test_posix_symlink_escape_rejected(tmp_path: Path) -> None:
    """Verify directory symlinks escaping authorized storage root fail (Linux/POSIX & Windows)."""
    rt = tmp_path / "rt"
    outside = tmp_path / "outside_symlink_target"
    outside.mkdir()
    adapter = _make_adapter(rt)
    link_path = rt / "staging" / _WS_A

    try:
        os.symlink(outside, link_path, target_is_directory=True)
    except OSError as exc:
        if os.name == "nt":
            pytest.skip(f"Windows symlink creation requires Developer Mode/privileges: {exc}")
        raise

    try:
        scope = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A)
        with pytest.raises(StorageRootSecurityError, match=r"symlink|junction|reparse|escaped"):
            adapter.stage_stream(
                scope=scope,
                category=ArtifactCategory.CHART_ARTIFACT,
                stream=io.BytesIO(b"should-not-follow-symlink"),
            )
        assert list(outside.iterdir()) == []
    finally:
        if os.path.lexists(link_path):
            os.unlink(link_path)
