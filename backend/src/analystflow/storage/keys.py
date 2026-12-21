"""Safe server-generated storage keys, UUID validation, and symlink/traversal guards."""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

from analystflow.infrastructure.database.runtime import (
    RuntimePathError,
    _is_reparse_point,
    ensure_safe_runtime_path,
)
from analystflow.storage.contracts import ArtifactCategory, StorageKey, StorageScope
from analystflow.storage.errors import (
    InvalidStorageKeyError,
    StorageRootSecurityError,
    StorageScopeError,
)

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_HEX_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_ARTIFACT_SUBDIR: dict[ArtifactCategory, str] = {
    ArtifactCategory.RESULT_ARTIFACT: "results",
    ArtifactCategory.CHART_ARTIFACT: "charts",
    ArtifactCategory.REPORT_ARTIFACT: "reports",
    ArtifactCategory.PASSPORT_ARTIFACT: "passports",
}
_SUBDIR_TO_ARTIFACT: dict[str, ArtifactCategory] = {v: k for k, v in _ARTIFACT_SUBDIR.items()}


def _check_segment_hazards(segment: str, label: str) -> None:
    if not segment:
        raise InvalidStorageKeyError(f"Empty path segment in {label}.")
    if any(ch in segment for ch in ("\x00", "/", "\\", ":", "%", "?", "*")):
        raise InvalidStorageKeyError(f"Prohibited character or separator in {label}.")
    if any(ord(ch) < 32 for ch in segment):
        raise InvalidStorageKeyError(f"Control character prohibited in {label}.")
    if segment in (".", "..") or ".." in segment:
        raise InvalidStorageKeyError(f"Traversal sequence prohibited in {label}.")
    stem = segment.split(".", 1)[0].strip().upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise InvalidStorageKeyError(f"Reserved Windows device name prohibited in {label}.")


def validate_uuid_segment(value: str, field_name: str = "identifier") -> str:
    """Validate strict canonical lowercase hyphenated UUID string."""
    if not isinstance(value, str):
        raise InvalidStorageKeyError(f"{field_name} must be a UUID string.")
    cleaned = value.strip()
    _check_segment_hazards(cleaned, field_name)
    try:
        parsed = uuid.UUID(cleaned)
    except ValueError as exc:
        raise InvalidStorageKeyError(f"{field_name} must be a valid canonical UUID.") from exc
    canonical = str(parsed)
    if cleaned.lower() != canonical:
        raise InvalidStorageKeyError(f"{field_name} must use canonical hyphenated UUID form.")
    return canonical


def validate_sha256_digest(digest: str) -> str:
    """Validate lowercase 64-character SHA-256 hex digest string."""
    cleaned = digest.strip().lower()
    if not _HEX_SHA256_PATTERN.match(cleaned):
        raise InvalidStorageKeyError("SHA-256 digest must be 64 lowercase hexadecimal chars.")
    return cleaned


def sanitize_display_filename(filename: str | None) -> str | None:
    """Sanitize optional display filename metadata without ever using it for disk paths."""
    if filename is None:
        return None
    if "\x00" in filename or any(ord(ch) < 32 for ch in filename):
        raise InvalidStorageKeyError("Display filename contains prohibited control characters.")
    # Strip any directory prefixes cleanly while keeping original label safe for UI display.
    leaf = filename.replace("\\", "/").split("/")[-1].strip()
    if not leaf or leaf in (".", ".."):
        raise InvalidStorageKeyError("Display filename must contain a non-empty filename.")
    return leaf[:255]


def build_storage_key_string(
    *,
    category: ArtifactCategory,
    workspace_id: str,
    project_id: str,
    dataset_id: str | None,
    artifact_id: str,
) -> str:
    """Construct canonical relative storage key from server-validated identifiers."""
    ws = validate_uuid_segment(workspace_id, "workspace_id")
    proj = validate_uuid_segment(project_id, "project_id")
    art = validate_uuid_segment(artifact_id, "artifact_id")

    if category in (ArtifactCategory.ORIGINAL_DATASET, ArtifactCategory.DATASET_VERSION):
        if dataset_id is None:
            raise InvalidStorageKeyError(
                f"Category {category.value!r} requires a valid dataset_id."
            )
        ds = validate_uuid_segment(dataset_id, "dataset_id")
        leaf_dir = "originals" if category == ArtifactCategory.ORIGINAL_DATASET else "versions"
        return f"workspaces/{ws}/projects/{proj}/datasets/{ds}/{leaf_dir}/{art}"

    if dataset_id is not None:
        validate_uuid_segment(dataset_id, "dataset_id")
    subdir = _ARTIFACT_SUBDIR.get(category)
    if subdir is None:
        raise InvalidStorageKeyError(f"Unsupported artifact category {category!r}.")
    return f"workspaces/{ws}/projects/{proj}/artifacts/{subdir}/{art}"


def generate_storage_key(
    *,
    scope: StorageScope,
    category: ArtifactCategory,
    artifact_id: str | None = None,
) -> StorageKey:
    """Generate an immutable server-assigned storage key bound to `scope`."""
    assigned_id = (
        validate_uuid_segment(artifact_id, "artifact_id")
        if artifact_id is not None
        else str(uuid.uuid4())
    )
    raw = build_storage_key_string(
        category=category,
        workspace_id=scope.workspace_id,
        project_id=scope.project_id,
        dataset_id=scope.dataset_id,
        artifact_id=assigned_id,
    )
    return StorageKey(
        raw_key=raw,
        category=category,
        workspace_id=scope.workspace_id,
        project_id=scope.project_id,
        dataset_id=scope.dataset_id,
        artifact_id=assigned_id,
    )


def parse_and_validate_storage_key(raw_key: str) -> StorageKey:
    """Parse and strictly validate a canonical storage key, rejecting any path hazards."""
    if not isinstance(raw_key, str) or not raw_key:
        raise InvalidStorageKeyError("Storage key must be a non-empty string.")
    if any(ch in raw_key for ch in ("\x00", "\\", ":", "%", "?", "*")):
        raise InvalidStorageKeyError("Storage key contains prohibited characters or separators.")
    if raw_key.startswith("/") or raw_key.endswith("/") or "//" in raw_key:
        raise InvalidStorageKeyError("Storage key must be a canonical relative forward-slash path.")

    parts = raw_key.split("/")
    for idx, seg in enumerate(parts):
        _check_segment_hazards(seg, f"segment[{idx}]")

    if len(parts) == 8 and parts[0] == "workspaces" and parts[2] == "projects":
        ws = validate_uuid_segment(parts[1], "workspace_id")
        proj = validate_uuid_segment(parts[3], "project_id")
        if parts[4] == "datasets" and parts[6] in ("originals", "versions"):
            ds = validate_uuid_segment(parts[5], "dataset_id")
            art = validate_uuid_segment(parts[7], "artifact_id")
            category = (
                ArtifactCategory.ORIGINAL_DATASET
                if parts[6] == "originals"
                else ArtifactCategory.DATASET_VERSION
            )
            return StorageKey(
                raw_key=raw_key,
                category=category,
                workspace_id=ws,
                project_id=proj,
                dataset_id=ds,
                artifact_id=art,
            )

    if len(parts) == 7 and parts[0] == "workspaces" and parts[2] == "projects":
        ws = validate_uuid_segment(parts[1], "workspace_id")
        proj = validate_uuid_segment(parts[3], "project_id")
        if parts[4] == "artifacts" and parts[5] in _SUBDIR_TO_ARTIFACT:
            art = validate_uuid_segment(parts[6], "artifact_id")
            return StorageKey(
                raw_key=raw_key,
                category=_SUBDIR_TO_ARTIFACT[parts[5]],
                workspace_id=ws,
                project_id=proj,
                dataset_id=None,
                artifact_id=art,
            )

    raise InvalidStorageKeyError("Storage key does not match an approved AnalystFlow namespace.")


def assert_key_within_scope(key: StorageKey, scope: StorageScope) -> None:
    """Ensure parsed storage key belongs to the caller's authorized workspace/project scope."""
    if key.workspace_id != scope.workspace_id or key.project_id != scope.project_id:
        raise StorageScopeError(
            "Requested storage key does not belong to the authorized workspace/project scope."
        )
    if (
        scope.dataset_id is not None
        and key.dataset_id is not None
        and key.dataset_id != scope.dataset_id
    ):
        raise StorageScopeError("Requested storage key belongs to a different dataset scope.")


def _normalize_logical_path(path: Path) -> Path:
    """Strip Win32 extended-length prefixes added by `resolve()` on long existing paths."""
    if os.name != "nt":
        return path
    raw = str(path)
    if raw.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + raw[8:])
    if raw.startswith("\\\\?\\"):
        return Path(raw[4:])
    return path


def fs_path(path: Path) -> Path:
    """Apply Windows extended-length prefix when needed so deep UUID trees never hit MAX_PATH."""
    if os.name != "nt":
        return path
    raw = str(path)
    if raw.startswith("\\\\?\\") or not path.is_absolute() or len(raw) < 240:
        return path
    if raw.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + raw.lstrip("\\"))
    return Path("\\\\?\\" + raw)


def resolve_contained_path(
    *,
    authorized_root: Path,
    relative_parts: tuple[str, ...],
) -> Path:
    """Resolve `relative_parts` strictly under `authorized_root` rejecting reparse points."""
    try:
        safe_root = _normalize_logical_path(ensure_safe_runtime_path(authorized_root))
    except RuntimePathError as exc:
        raise StorageRootSecurityError(
            "Authorized storage root failed path safety checks."
        ) from exc

    candidate = safe_root
    for segment in relative_parts:
        _check_segment_hazards(segment, "path_segment")
        candidate = candidate / segment
        fs_cand = fs_path(candidate)
        if fs_cand.exists() and _is_reparse_point(fs_cand):
            raise StorageRootSecurityError(
                "Refusing to traverse symbolic link or Windows junction inside storage root."
            )

    resolved = _normalize_logical_path(candidate.resolve(strict=False))
    if resolved == safe_root or not resolved.is_relative_to(safe_root):
        raise StorageRootSecurityError("Resolved storage path escapes authorized storage root.")
    return resolved


def open_regular_file_readonly(path: Path) -> int:
    """Open an existing regular non-reparse file read-only using O_NOFOLLOW where supported."""
    target = fs_path(path)
    if not target.exists():
        raise FileNotFoundError("Target storage object does not exist.")
    if _is_reparse_point(target) or not target.is_file():
        raise StorageRootSecurityError("Target storage object is not a regular non-link file.")

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(target, flags)
    except OSError as exc:
        if isinstance(exc, PermissionError):
            raise
        raise StorageRootSecurityError("Unable to open regular storage file safely.") from exc

    try:
        st = os.fstat(fd)
        # Re-check after open to reduce window against non-regular substitutions.
        if not os.path.isfile(target) or _is_reparse_point(target) or st.st_size < 0:
            raise StorageRootSecurityError(
                "Opened storage descriptor failed regular-file verification."
            )
    except Exception:
        os.close(fd)
        raise
    return fd
