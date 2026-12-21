"""Local filesystem storage adapter enforcing containment, streaming SHA-256, no-clobber
publication, and thread-serialized storage quota accounting.

Important phase boundaries:
- Phase 4.2 provides physical local storage primitives only (`FINALIZED` state).
- Cross-process quota reservations, durable `creation_intents`, `artifact_references`, and
  database-backed availability (`AVAILABLE`) arrive in Phase 4.3.
- Application-level immutability and Windows process isolation do not defend against a hostile
  process running under the same OS user account (`STORAGE_ARCHITECTURE.md`).
"""

from __future__ import annotations

import hashlib
import os
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, TypeVar

from analystflow.core.logging import get_logger
from analystflow.infrastructure.database.runtime import (
    RuntimePathError,
    _is_reparse_point,
    check_minimum_free_disk,
    ensure_safe_runtime_path,
    reject_repo_runtime_path,
)
from analystflow.storage.contracts import (
    ArtifactCategory,
    EmptyObjectPolicy,
    FinalizedStorageReference,
    IntegrityVerificationResult,
    StagingReference,
    StorageQuotaConfig,
    StorageScope,
    StorageState,
    StorageUsageSnapshot,
    TemporaryFileHandle,
    utc_now_iso,
)
from analystflow.storage.errors import (
    ArtifactIntegrityError,
    ImmutableStorageConflictError,
    InsufficientDiskSpaceError,
    InvalidStorageKeyError,
    StagingStreamError,
    StorageCleanupError,
    StorageFinalizationError,
    StorageObjectNotFoundError,
    StoragePermissionError,
    StorageQuotaExceededError,
    StorageRootSecurityError,
    StorageScopeError,
)
from analystflow.storage.keys import (
    assert_key_within_scope,
    fs_path,
    generate_storage_key,
    open_regular_file_readonly,
    parse_and_validate_storage_key,
    resolve_contained_path,
    sanitize_display_filename,
    validate_sha256_digest,
    validate_uuid_segment,
)

if TYPE_CHECKING:
    from analystflow.core.config import Settings

_logger = get_logger("analystflow.storage")
_DEFAULT_CHUNK_SIZE = 65536
_T = TypeVar("_T")


def _binary_create_excl_flags() -> int:
    return os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)


def _fsync_directory_best_effort(dir_path: Path) -> None:
    """Fsync parent directory where supported by the OS (no-op on unsupported Windows handles)."""
    o_rdonly = getattr(os, "O_RDONLY", 0)
    try:
        dir_fd = os.open(dir_path, o_rdonly)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        # Windows directories do not generally support fsync via POSIX descriptors.
        return
    finally:
        os.close(dir_fd)


class LocalFilesystemStorageAdapter:
    """Controlled local filesystem implementation of `StoragePort`."""

    def __init__(
        self,
        *,
        runtime_root: Path,
        quota_config: StorageQuotaConfig | None = None,
        repo_root: Path | None = None,
        chunk_size: int = _DEFAULT_CHUNK_SIZE,
    ) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be a positive integer.")
        self._configured_runtime_root = runtime_root
        self._resolved_runtime_root: Path | None = None
        self._quota = quota_config or StorageQuotaConfig()
        self._repo_root = repo_root
        self._chunk_size = chunk_size
        self._lock = threading.Lock()
        # reservation_id -> (workspace_id, project_id, pool, target_path, reserved_total_bytes)
        self._reservations: dict[str, tuple[str, str, str, Path, int]] = {}
        self._initialized = False

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        repo_root: Path | None = None,
        quota_override: StorageQuotaConfig | None = None,
    ) -> LocalFilesystemStorageAdapter:
        """Build an uninitialized storage adapter backed by validated `Settings`."""
        quota = quota_override or StorageQuotaConfig.from_settings(settings)
        return cls(
            runtime_root=settings.resolved_runtime_root,
            quota_config=quota,
            repo_root=repo_root,
        )

    @property
    def quota_config(self) -> StorageQuotaConfig:
        """Return immutable quota configuration."""
        return self._quota

    @property
    def is_initialized(self) -> bool:
        """Return True after explicit `initialize()` validation succeeds."""
        return self._initialized

    def initialize(self) -> None:
        """Validate runtime root safety, headroom, and initialize minimal base folders."""
        with self._lock:
            try:
                safe_root = ensure_safe_runtime_path(self._configured_runtime_root)
                reject_repo_runtime_path(safe_root, repo_root=self._repo_root)
            except RuntimePathError as exc:
                raise StorageRootSecurityError(str(exc)) from exc

            if safe_root.exists() and (_is_reparse_point(safe_root) or not safe_root.is_dir()):
                raise StorageRootSecurityError(
                    "Configured runtime root exists but is not a regular directory."
                )

            try:
                check_minimum_free_disk(
                    safe_root, min_free_disk_gb=max(1, self._quota.min_free_disk_bytes // (1024**3))
                )
            except RuntimePathError as exc:
                raise InsufficientDiskSpaceError(str(exc)) from exc

            # Re-check exact byte reserve against min_free_disk_bytes cleanly.
            probe = safe_root
            while not probe.exists():
                probe = probe.parent
            free_bytes = self._measure_free_disk(probe)
            if free_bytes < self._quota.min_free_disk_bytes:
                raise InsufficientDiskSpaceError()

            try:
                safe_root.mkdir(parents=True, exist_ok=True)
                for subdir in ("staging", "temporary", "workspaces"):
                    sub = safe_root / subdir
                    if sub.exists() and (_is_reparse_point(sub) or not sub.is_dir()):
                        raise StorageRootSecurityError(
                            f"Runtime subdirectory {subdir!r} is not a safe regular directory."
                        )
                    sub.mkdir(exist_ok=True)
            except PermissionError as exc:
                raise StoragePermissionError(
                    "Permission denied initializing storage root."
                ) from exc
            except OSError as exc:
                raise StorageRootSecurityError(
                    "Failed initializing safe runtime directories."
                ) from exc

            self._resolved_runtime_root = safe_root
            self._initialized = True

    def _require_root(self) -> Path:
        if not self._initialized or self._resolved_runtime_root is None:
            raise StorageRootSecurityError(
                "Storage adapter must be explicitly initialized before use."
            )
        return self._resolved_runtime_root

    @staticmethod
    def _measure_free_disk(probe: Path) -> int:
        import shutil

        return shutil.disk_usage(probe).free

    @staticmethod
    def _canonical_path_key(path: Path) -> str:
        raw = str(path.resolve(strict=False))
        if raw.startswith("\\\\?\\"):
            raw = raw[4:]
        return os.path.normcase(raw)

    def _scan_dir_bytes(
        self, directory: Path, *, exclude_keys: frozenset[str] = frozenset()
    ) -> int:
        """Recursively sum regular non-reparse file sizes within an owned subtree."""
        scan_root = fs_path(directory)
        if not scan_root.exists():
            return 0
        if _is_reparse_point(scan_root) or not scan_root.is_dir():
            raise StorageRootSecurityError("Refusing to traverse non-directory or reparse node.")
        total = 0
        stack = [scan_root]
        while stack:
            current = stack.pop()
            try:
                with os.scandir(fs_path(current)) as entries:
                    for entry in entries:
                        entry_path = fs_path(Path(entry.path))
                        if _is_reparse_point(entry_path):
                            raise StorageRootSecurityError(
                                "Reparse point encountered during storage quota accounting."
                            )
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry_path)
                        elif entry.is_file(follow_symlinks=False):
                            if self._canonical_path_key(Path(entry.path)) in exclude_keys:
                                continue
                            total += entry.stat(follow_symlinks=False).st_size
            except PermissionError as exc:
                raise StoragePermissionError("Permission denied scanning storage usage.") from exc
        return total

    def _sum_dataset_category_bytes(self, project_root: Path, leaf: str) -> int:
        datasets_dir = fs_path(project_root / "datasets")
        if not datasets_dir.exists():
            return 0
        total = 0
        if _is_reparse_point(datasets_dir) or not datasets_dir.is_dir():
            raise StorageRootSecurityError("Invalid datasets directory state.")
        with os.scandir(datasets_dir) as entries:
            for entry in entries:
                entry_path = fs_path(Path(entry.path))
                if _is_reparse_point(entry_path):
                    raise StorageRootSecurityError("Reparse point encountered in datasets dir.")
                if entry.is_dir(follow_symlinks=False):
                    total += self._scan_dir_bytes(Path(entry.path) / leaf)
        return total

    def _compute_usage_unlocked(self, scope: StorageScope | None = None) -> StorageUsageSnapshot:
        root = self._require_root()
        exclude_keys = frozenset(
            self._canonical_path_key(item[3]) for item in self._reservations.values()
        )
        staging_all = self._scan_dir_bytes(root / "staging", exclude_keys=exclude_keys)
        temp_all = self._scan_dir_bytes(root / "temporary", exclude_keys=exclude_keys)
        workspaces_all = self._scan_dir_bytes(root / "workspaces", exclude_keys=exclude_keys)
        reserved_all = sum(item[4] for item in self._reservations.values())
        runtime_total = workspaces_all + staging_all + temp_all + reserved_all

        if scope is not None:
            proj_root = root / "workspaces" / scope.workspace_id / "projects" / scope.project_id
            originals_bytes = self._sum_dataset_category_bytes(proj_root, "originals")
            versions_bytes = self._sum_dataset_category_bytes(proj_root, "versions")
            artifacts_bytes = self._scan_dir_bytes(
                proj_root / "artifacts", exclude_keys=exclude_keys
            )
            proj_staging = self._scan_dir_bytes(
                root / "staging" / scope.workspace_id / scope.project_id,
                exclude_keys=exclude_keys,
            )
            proj_temp = self._scan_dir_bytes(
                root / "temporary" / scope.workspace_id / scope.project_id,
                exclude_keys=exclude_keys,
            )
            proj_reserved = sum(
                item[4]
                for item in self._reservations.values()
                if item[0] == scope.workspace_id and item[1] == scope.project_id
            )
            project_total = (
                originals_bytes
                + versions_bytes
                + artifacts_bytes
                + proj_staging
                + proj_temp
                + proj_reserved
            )
        else:
            originals_bytes = 0
            versions_bytes = 0
            artifacts_bytes = 0
            project_total = 0
            proj_staging = staging_all
            proj_temp = temp_all
            proj_reserved = reserved_all

        free_disk = self._measure_free_disk(root)
        return StorageUsageSnapshot(
            originals_bytes=originals_bytes,
            versions_bytes=versions_bytes,
            artifacts_bytes=artifacts_bytes,
            staging_bytes=proj_staging if scope is not None else staging_all,
            temporary_bytes=proj_temp if scope is not None else temp_all,
            active_reserved_bytes=proj_reserved if scope is not None else reserved_all,
            project_total_bytes=project_total,
            runtime_total_bytes=runtime_total,
            free_disk_bytes=free_disk,
            soft_quota_warning=runtime_total > self._quota.runtime_soft_quota_bytes,
        )

    def get_usage_snapshot(self, scope: StorageScope | None = None) -> StorageUsageSnapshot:
        """Return consistent snapshot of physical storage usage and active reservations."""
        with self._lock:
            return self._compute_usage_unlocked(scope=scope)

    def _check_headroom_and_reserve_unlocked(
        self,
        *,
        reservation_id: str,
        scope: StorageScope,
        pool: str,
        target_path: Path,
        additional_bytes: int,
    ) -> None:
        """Verify temp, project, runtime hard quotas, and free-disk reserve atomically."""
        root = self._require_root()
        usage = self._compute_usage_unlocked(scope=scope)
        exclude_keys = frozenset(
            self._canonical_path_key(item[3]) for item in self._reservations.values()
        )
        staging_all = self._scan_dir_bytes(root / "staging", exclude_keys=exclude_keys)
        temp_all = self._scan_dir_bytes(root / "temporary", exclude_keys=exclude_keys)
        active_staging_temp_reserved = sum(
            item[4] for item in self._reservations.values() if item[2] in ("staging", "temp")
        )

        # Free disk reserve guard takes priority before permitting allocation.
        if usage.free_disk_bytes - additional_bytes < self._quota.min_free_disk_bytes:
            raise InsufficientDiskSpaceError()

        if pool in ("staging", "temp"):
            projected_temp_pool = (
                staging_all + temp_all + active_staging_temp_reserved + additional_bytes
            )
            if projected_temp_pool > self._quota.temporary_storage_budget_bytes:
                raise StorageQuotaExceededError("Temporary/staging storage budget exceeded.")

        if usage.project_total_bytes + additional_bytes > self._quota.project_storage_quota_bytes:
            raise StorageQuotaExceededError("Project storage quota exceeded.")

        projected_runtime = usage.runtime_total_bytes + additional_bytes
        if projected_runtime > self._quota.runtime_hard_quota_bytes:
            raise StorageQuotaExceededError("Runtime hard storage quota exceeded.")

        if projected_runtime > self._quota.runtime_soft_quota_bytes:
            _logger.warning(
                "storage_soft_quota_exceeded",
                runtime_total_bytes=projected_runtime,
                soft_quota_bytes=self._quota.runtime_soft_quota_bytes,
            )

        existing = self._reservations.get(reservation_id)
        prev_bytes = existing[4] if existing is not None else 0
        self._reservations[reservation_id] = (
            scope.workspace_id,
            scope.project_id,
            pool,
            target_path,
            prev_bytes + additional_bytes,
        )

    def _release_reservation(self, reservation_id: str) -> None:
        with self._lock:
            self._reservations.pop(reservation_id, None)

    def _ensure_contained_dir(self, base_root: Path, relative_dirs: tuple[str, ...]) -> Path:
        target_dir = resolve_contained_path(
            authorized_root=base_root,
            relative_parts=relative_dirs,
        )
        current = base_root
        for seg in relative_dirs:
            current = current / seg
            fs_curr = fs_path(current)
            if fs_curr.exists():
                if _is_reparse_point(fs_curr) or not fs_curr.is_dir():
                    raise StorageRootSecurityError(
                        "Existing path inside storage root is not a safe regular directory."
                    )
            else:
                try:
                    fs_curr.mkdir(exist_ok=True)
                except PermissionError as exc:
                    raise StoragePermissionError(
                        "Permission denied creating storage directory."
                    ) from exc
        return target_dir

    def stage_stream(
        self,
        *,
        scope: StorageScope,
        category: ArtifactCategory,
        stream: BinaryIO,
        display_filename: str | None = None,
        content_type: str | None = None,
        declared_size_bytes: int | None = None,
        max_object_bytes: int | None = None,
        empty_policy: EmptyObjectPolicy = EmptyObjectPolicy.REJECT,
        artifact_id: str | None = None,
    ) -> StagingReference:
        """Stream bytes in bounded chunks to an exclusive staging file with SHA-256 hashing."""
        root = self._require_root()
        if not hasattr(stream, "read"):
            raise StagingStreamError("Stream input must expose a binary read() method.")
        if declared_size_bytes is not None and declared_size_bytes < 0:
            raise StagingStreamError("Declared byte length cannot be negative.")

        clean_filename = sanitize_display_filename(display_filename)
        target_key = generate_storage_key(scope=scope, category=category, artifact_id=artifact_id)

        effective_limit = (
            max_object_bytes if max_object_bytes is not None else self._quota.max_upload_bytes
        )
        if effective_limit <= 0:
            raise StagingStreamError("Configured maximum object size must be positive.")
        if category == ArtifactCategory.ORIGINAL_DATASET:
            effective_limit = min(effective_limit, self._quota.max_upload_bytes)
        if declared_size_bytes is not None and declared_size_bytes > effective_limit:
            raise StorageQuotaExceededError(
                "Declared object size exceeds configured maximum object size."
            )

        staging_id = str(uuid.uuid4())
        staging_rel_dir = ("staging", scope.workspace_id, scope.project_id)
        self._ensure_contained_dir(root, staging_rel_dir)
        staging_path = resolve_contained_path(
            authorized_root=root,
            relative_parts=(*staging_rel_dir, f"{staging_id}.stage"),
        )

        initial_reserve = declared_size_bytes if declared_size_bytes is not None else 0
        with self._lock:
            self._check_headroom_and_reserve_unlocked(
                reservation_id=staging_id,
                scope=scope,
                pool="staging",
                target_path=staging_path,
                additional_bytes=initial_reserve,
            )

        reserved_headroom = initial_reserve
        total_written = 0
        hasher = hashlib.sha256()
        fd: int | None = None
        handle: BinaryIO | None = None
        success = False

        try:
            try:
                fd = os.open(fs_path(staging_path), _binary_create_excl_flags(), 0o600)
                handle = os.fdopen(fd, "wb")
                fd = None
            except FileExistsError as exc:
                raise StorageFinalizationError("Staging identifier collision.") from exc
            except PermissionError as exc:
                raise StoragePermissionError("Permission denied creating staging file.") from exc
            except OSError as exc:
                raise StagingStreamError("Failed creating staging file.") from exc

            while True:
                try:
                    chunk = stream.read(self._chunk_size)
                except Exception as exc:
                    raise StagingStreamError("Input stream failed while reading bytes.") from exc

                if not chunk:
                    break
                if not isinstance(chunk, bytes | bytearray):
                    raise StagingStreamError("Input stream returned non-binary data.")
                chunk_bytes = bytes(chunk)
                next_total = total_written + len(chunk_bytes)
                if next_total > effective_limit:
                    raise StorageQuotaExceededError(
                        "Streamed object size exceeds maximum allowed bytes."
                    )

                if next_total > reserved_headroom:
                    delta = next_total - reserved_headroom
                    with self._lock:
                        self._check_headroom_and_reserve_unlocked(
                            reservation_id=staging_id,
                            scope=scope,
                            pool="staging",
                            target_path=staging_path,
                            additional_bytes=delta,
                        )
                    reserved_headroom = next_total

                handle.write(chunk_bytes)
                hasher.update(chunk_bytes)
                total_written = next_total

            if total_written == 0 and empty_policy == EmptyObjectPolicy.REJECT:
                raise StagingStreamError("Zero-byte object rejected by empty-object policy.")

            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            handle = None

            # Release in-flight streaming reservation once exact bytes are flushed to staging disk.
            with self._lock:
                self._reservations.pop(staging_id, None)

            ref = StagingReference(
                staging_id=staging_id,
                scope=scope,
                target_key=target_key,
                reserved_bytes=reserved_headroom,
                actual_bytes=total_written,
                sha256=hasher.hexdigest(),
                state=StorageState.STAGED,
                display_filename=clean_filename,
                content_type=content_type,
            )
            success = True
            return ref
        finally:
            if handle is not None:
                handle.close()
            if fd is not None:
                os.close(fd)
            if not success:
                self._release_reservation(staging_id)
                self._safe_unlink_if_exists(staging_path)

    @staticmethod
    def _safe_unlink_if_exists(path: Path) -> bool:
        target = fs_path(path)
        if not target.exists():
            return False
        if _is_reparse_point(target) or target.is_dir():
            raise StorageCleanupError("Refusing to unlink non-regular file or reparse point.")
        try:
            os.unlink(target)
        except FileNotFoundError:
            return False
        except PermissionError as exc:
            raise StoragePermissionError("Permission denied removing file.") from exc
        return True

    def _hash_regular_file(self, file_path: Path) -> tuple[int, str]:
        try:
            fd = open_regular_file_readonly(file_path)
        except FileNotFoundError as exc:
            raise StorageObjectNotFoundError() from exc
        except PermissionError as exc:
            raise StoragePermissionError("Permission denied reading storage object.") from exc

        hasher = hashlib.sha256()
        total = 0
        try:
            with os.fdopen(fd, "rb") as handle:
                while True:
                    chunk = handle.read(self._chunk_size)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    total += len(chunk)
        except PermissionError as exc:
            raise StoragePermissionError("Permission denied reading storage chunks.") from exc
        return total, hasher.hexdigest()

    def _resolve_staging_path(self, staging_ref: StagingReference) -> Path:
        root = self._require_root()
        sid = validate_uuid_segment(staging_ref.staging_id, "staging_id")
        return resolve_contained_path(
            authorized_root=root,
            relative_parts=(
                "staging",
                staging_ref.scope.workspace_id,
                staging_ref.scope.project_id,
                f"{sid}.stage",
            ),
        )

    def _resolve_final_path(
        self, *, scope: StorageScope, storage_key_str: str
    ) -> tuple[Path, Path]:
        root = self._require_root()
        parsed_key = parse_and_validate_storage_key(storage_key_str)
        assert_key_within_scope(parsed_key, scope)
        parts = tuple(parsed_key.raw_key.split("/"))
        final_path = resolve_contained_path(authorized_root=root, relative_parts=parts)
        return root, final_path

    def verify_staged(
        self,
        *,
        scope: StorageScope,
        staging_ref: StagingReference,
        expected_sha256: str | None = None,
        expected_size_bytes: int | None = None,
    ) -> IntegrityVerificationResult:
        """Verify staged file size and SHA-256 digest before immutable finalization."""
        if staging_ref.scope.workspace_id != scope.workspace_id or (
            staging_ref.scope.project_id != scope.project_id
        ):
            raise StorageScopeError("Staging reference belongs to another workspace/project scope.")
        assert_key_within_scope(staging_ref.target_key, scope)

        staging_path = self._resolve_staging_path(staging_ref)
        actual_bytes, actual_digest = self._hash_regular_file(staging_path)

        expected_digest = (
            validate_sha256_digest(expected_sha256)
            if expected_sha256 is not None
            else staging_ref.sha256
        )
        expected_size = (
            expected_size_bytes if expected_size_bytes is not None else staging_ref.actual_bytes
        )

        failure_reason: str | None = None
        if actual_bytes != expected_size or actual_bytes != staging_ref.actual_bytes:
            failure_reason = "Staged object size mismatch detected."
        elif actual_digest != expected_digest or actual_digest != staging_ref.sha256:
            failure_reason = "Staged object SHA-256 digest mismatch detected."

        if failure_reason is not None:
            raise ArtifactIntegrityError(failure_reason)

        return IntegrityVerificationResult(
            verified=True,
            storage_key=staging_ref.target_key.raw_key,
            expected_sha256=expected_digest,
            actual_sha256=actual_digest,
            expected_size_bytes=expected_size,
            actual_size_bytes=actual_bytes,
            verified_at_utc=utc_now_iso(),
        )

    def finalize_staged(
        self,
        *,
        scope: StorageScope,
        staging_ref: StagingReference,
        expected_sha256: str | None = None,
        expected_size_bytes: int | None = None,
    ) -> FinalizedStorageReference:
        """Publish verified staged bytes atomically with strict no-overwrite guarantees."""
        verification = self.verify_staged(
            scope=scope,
            staging_ref=staging_ref,
            expected_sha256=expected_sha256,
            expected_size_bytes=expected_size_bytes,
        )
        root = self._require_root()
        staging_path = self._resolve_staging_path(staging_ref)
        key = staging_ref.target_key
        key_parts = tuple(key.raw_key.split("/"))
        parent_parts = key_parts[:-1]

        with self._lock:
            self._ensure_contained_dir(root, parent_parts)
            dest_path = resolve_contained_path(authorized_root=root, relative_parts=key_parts)
            # Verify host headroom and hard quotas again before publication (0 additional bytes
            # because staged bytes are already counted inside this runtime root).
            usage = self._compute_usage_unlocked(scope=scope)
            if usage.free_disk_bytes < self._quota.min_free_disk_bytes:
                raise InsufficientDiskSpaceError()

            try:
                # `os.link` is atomic and fails with FileExistsError on both Windows NTFS
                # and Linux when destination already exists, preventing silent overwrite.
                os.link(fs_path(staging_path), fs_path(dest_path))
            except FileExistsError as exc:
                raise ImmutableStorageConflictError(
                    "Immutable storage destination already exists."
                ) from exc
            except PermissionError as exc:
                raise StoragePermissionError(
                    "Permission denied publishing immutable storage object."
                ) from exc
            except OSError as exc:
                raise StorageFinalizationError(
                    "Failed linking staged file to destination."
                ) from exc

            # Verify published destination and remove staging link under the same lock
            # so concurrent quota scans never observe duplicate hard-linked copies.
            pub_size, pub_digest = self._hash_regular_file(dest_path)
            if (
                pub_size != verification.actual_size_bytes
                or pub_digest != verification.actual_sha256
            ):
                raise ArtifactIntegrityError(
                    "Published object failed post-finalization integrity check."
                )

            _fsync_directory_best_effort(dest_path.parent)
            self._safe_unlink_if_exists(staging_path)
            self._reservations.pop(staging_ref.staging_id, None)

        return FinalizedStorageReference(
            storage_key=key,
            category=key.category,
            size_bytes=pub_size,
            sha256=pub_digest,
            state=StorageState.FINALIZED,
            display_filename=staging_ref.display_filename,
            content_type=staging_ref.content_type,
        )

    def put_if_absent(
        self,
        *,
        scope: StorageScope,
        category: ArtifactCategory,
        stream: BinaryIO,
        display_filename: str | None = None,
        content_type: str | None = None,
        declared_size_bytes: int | None = None,
        max_object_bytes: int | None = None,
        empty_policy: EmptyObjectPolicy = EmptyObjectPolicy.REJECT,
        artifact_id: str | None = None,
    ) -> FinalizedStorageReference:
        """Stage, verify, and atomically finalize bytes; cleans staging on downstream error."""
        staged = self.stage_stream(
            scope=scope,
            category=category,
            stream=stream,
            display_filename=display_filename,
            content_type=content_type,
            declared_size_bytes=declared_size_bytes,
            max_object_bytes=max_object_bytes,
            empty_policy=empty_policy,
            artifact_id=artifact_id,
        )
        try:
            return self.finalize_staged(scope=scope, staging_ref=staged)
        except Exception:
            self.cleanup_staging(scope=scope, staging_ref=staged)
            raise

    def exists(self, *, scope: StorageScope, storage_key: str | object) -> bool:
        """Return True iff the key is valid, in-scope, and points to a regular file."""
        raw = getattr(storage_key, "raw_key", storage_key)
        if not isinstance(raw, str):
            raise InvalidStorageKeyError("storage_key must be a StorageKey or string.")
        _, dest_path = self._resolve_final_path(scope=scope, storage_key_str=raw)
        target = fs_path(dest_path)
        if not target.exists():
            return False
        if _is_reparse_point(target) or not target.is_file():
            raise StorageRootSecurityError("Destination exists but is not a safe regular file.")
        return True

    def metadata(
        self, *, scope: StorageScope, storage_key: str | object
    ) -> FinalizedStorageReference:
        """Return verified metadata for an existing finalized object within `scope`."""
        raw = getattr(storage_key, "raw_key", storage_key)
        if not isinstance(raw, str):
            raise InvalidStorageKeyError("storage_key must be a StorageKey or string.")
        parsed_key = parse_and_validate_storage_key(raw)
        assert_key_within_scope(parsed_key, scope)
        _, dest_path = self._resolve_final_path(scope=scope, storage_key_str=raw)
        size_bytes, sha256 = self._hash_regular_file(dest_path)
        return FinalizedStorageReference(
            storage_key=parsed_key,
            category=parsed_key.category,
            size_bytes=size_bytes,
            sha256=sha256,
            state=StorageState.FINALIZED,
        )

    def verify_hash(
        self,
        *,
        scope: StorageScope,
        storage_key: str | object,
        expected_sha256: str,
        expected_size_bytes: int | None = None,
    ) -> IntegrityVerificationResult:
        """Compute stored SHA-256 and byte length and report structured verification result."""
        raw = getattr(storage_key, "raw_key", storage_key)
        if not isinstance(raw, str):
            raise InvalidStorageKeyError("storage_key must be a StorageKey or string.")
        expected_digest = validate_sha256_digest(expected_sha256)
        _, dest_path = self._resolve_final_path(scope=scope, storage_key_str=raw)
        actual_bytes, actual_digest = self._hash_regular_file(dest_path)

        reason: str | None = None
        if expected_size_bytes is not None and actual_bytes != expected_size_bytes:
            reason = "Stored size mismatch."
        elif actual_digest != expected_digest:
            reason = "Stored SHA-256 digest mismatch."

        return IntegrityVerificationResult(
            verified=(reason is None),
            storage_key=raw,
            expected_sha256=expected_digest,
            actual_sha256=actual_digest,
            expected_size_bytes=expected_size_bytes,
            actual_size_bytes=actual_bytes,
            verified_at_utc=utc_now_iso(),
            failure_reason=reason,
        )

    @contextmanager
    def open_read_stream(
        self,
        *,
        scope: StorageScope,
        storage_key: str | object,
        chunk_size: int | None = None,
        expected_sha256: str | None = None,
    ) -> Iterator[Iterator[bytes]]:
        """Stream finalized object chunks safely with guaranteed handle closure."""
        raw = getattr(storage_key, "raw_key", storage_key)
        if not isinstance(raw, str):
            raise InvalidStorageKeyError("storage_key must be a StorageKey or string.")
        read_chunk_size = chunk_size or self._chunk_size
        if read_chunk_size <= 0:
            raise ValueError("chunk_size must be positive.")

        expected_digest = (
            validate_sha256_digest(expected_sha256) if expected_sha256 is not None else None
        )
        _, dest_path = self._resolve_final_path(scope=scope, storage_key_str=raw)

        try:
            fd = open_regular_file_readonly(dest_path)
        except FileNotFoundError as exc:
            raise StorageObjectNotFoundError() from exc
        except PermissionError as exc:
            raise StoragePermissionError("Permission denied opening storage object.") from exc

        handle = os.fdopen(fd, "rb")

        def _chunk_iterator() -> Iterator[bytes]:
            hasher = hashlib.sha256()
            while True:
                data = handle.read(read_chunk_size)
                if not data:
                    break
                hasher.update(data)
                yield data
            if expected_digest is not None and hasher.hexdigest() != expected_digest:
                raise ArtifactIntegrityError(
                    "Streamed finalized object failed SHA-256 integrity verification."
                )

        try:
            yield _chunk_iterator()
        finally:
            handle.close()

    def create_temporary_file(
        self,
        *,
        scope: StorageScope,
        data: bytes,
    ) -> TemporaryFileHandle:
        """Create a bounded owned temporary file inside `temporary/{ws}/{proj}/`."""
        root = self._require_root()
        if len(data) > self._quota.temporary_storage_budget_bytes:
            raise StorageQuotaExceededError("Temporary data exceeds temporary storage budget.")
        temp_id = str(uuid.uuid4())
        rel_dir = ("temporary", scope.workspace_id, scope.project_id)
        self._ensure_contained_dir(root, rel_dir)
        temp_path = resolve_contained_path(
            authorized_root=root,
            relative_parts=(*rel_dir, f"{temp_id}.tmp"),
        )
        with self._lock:
            self._check_headroom_and_reserve_unlocked(
                reservation_id=temp_id,
                scope=scope,
                pool="temp",
                target_path=temp_path,
                additional_bytes=len(data),
            )
        fd: int | None = None
        handle: BinaryIO | None = None
        written = False
        try:
            fd = os.open(fs_path(temp_path), _binary_create_excl_flags(), 0o600)
            handle = os.fdopen(fd, "wb")
            fd = None
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            handle = None
            written = True
            return TemporaryFileHandle(temp_id=temp_id, scope=scope, size_bytes=len(data))
        except PermissionError as exc:
            raise StoragePermissionError("Permission denied writing temporary file.") from exc
        except OSError as exc:
            raise StagingStreamError("Failed creating temporary storage file.") from exc
        finally:
            if handle is not None:
                handle.close()
            if fd is not None:
                os.close(fd)
            self._release_reservation(temp_id)
            if not written:
                self._safe_unlink_if_exists(temp_path)

    def cleanup_staging(self, *, scope: StorageScope, staging_ref: StagingReference) -> bool:
        """Idempotently remove an owned staged file and release any active reservation."""
        if staging_ref.scope.workspace_id != scope.workspace_id or (
            staging_ref.scope.project_id != scope.project_id
        ):
            raise StorageScopeError("Cannot clean staging file belonging to another scope.")
        staging_path = self._resolve_staging_path(staging_ref)
        self._release_reservation(staging_ref.staging_id)
        return self._safe_unlink_if_exists(staging_path)

    def cleanup_temporary(self, *, scope: StorageScope, temp_handle: TemporaryFileHandle) -> bool:
        """Idempotently remove an owned temporary file inside `temporary/`."""
        if temp_handle.scope.workspace_id != scope.workspace_id or (
            temp_handle.scope.project_id != scope.project_id
        ):
            raise StorageScopeError("Cannot clean temporary file belonging to another scope.")
        root = self._require_root()
        tid = validate_uuid_segment(temp_handle.temp_id, "temp_id")
        temp_path = resolve_contained_path(
            authorized_root=root,
            relative_parts=("temporary", scope.workspace_id, scope.project_id, f"{tid}.tmp"),
        )
        return self._safe_unlink_if_exists(temp_path)

    def controlled_delete(
        self,
        *,
        scope: StorageScope,
        target: StagingReference | TemporaryFileHandle | object,
    ) -> bool:
        """Allow safe staging/temporary cleanup; defer finalized object deletion to Phase 4.3."""
        if isinstance(target, StagingReference):
            return self.cleanup_staging(scope=scope, staging_ref=target)
        if isinstance(target, TemporaryFileHandle):
            return self.cleanup_temporary(scope=scope, temp_handle=target)
        raise StorageCleanupError(
            "Finalized immutable object deletion requires Phase 4.3 durable "
            "artifact_references and retention authorization."
        )

    def cleanup_staging_by_id(self, *, scope: StorageScope, staging_id: str) -> bool:
        """Idempotently remove an owned `.stage` file during crash recovery."""
        root = self._require_root()
        sid = validate_uuid_segment(staging_id, "staging_id")
        staging_path = resolve_contained_path(
            authorized_root=root,
            relative_parts=("staging", scope.workspace_id, scope.project_id, f"{sid}.stage"),
        )
        self._release_reservation(sid)
        return self._safe_unlink_if_exists(staging_path)

    def unlink_verified_unreferenced_finalized(
        self,
        *,
        scope: StorageScope,
        storage_key: str,
    ) -> bool:
        """Remove a finalized file ONLY after durable DB checks verify zero active references."""
        _, final_path = self._resolve_final_path(scope=scope, storage_key_str=storage_key)
        return self._safe_unlink_if_exists(final_path)

    def inspect_staged_file(
        self,
        *,
        scope: StorageScope,
        staging_ref: StagingReference,
        inspector: Callable[[Path], _T],
    ) -> _T:
        """Run a server-internal read-only inspector on a validated regular staging file."""
        if staging_ref.scope.workspace_id != scope.workspace_id or (
            staging_ref.scope.project_id != scope.project_id
        ):
            raise StorageScopeError("Staging reference belongs to another workspace/project scope.")
        staging_path = self._resolve_staging_path(staging_ref)
        target = fs_path(staging_path)
        if not target.exists():
            raise StorageObjectNotFoundError("Staged storage object not found.")
        if _is_reparse_point(target) or target.is_dir():
            raise StorageRootSecurityError("Staged target is not a contained regular file.")
        return inspector(target)

    def inspect_finalized_file(
        self,
        *,
        scope: StorageScope,
        storage_key: str,
        inspector: Callable[[Path], _T],
    ) -> _T:
        """Run a read-only inspector on a validated immutable finalized storage file."""
        _, final_path = self._resolve_final_path(scope=scope, storage_key_str=storage_key)
        target = fs_path(final_path)
        if not target.exists():
            raise StorageObjectNotFoundError("Finalized storage object not found.")
        if _is_reparse_point(target) or target.is_dir():
            raise StorageRootSecurityError("Finalized target is not a contained regular file.")
        return inspector(target)
