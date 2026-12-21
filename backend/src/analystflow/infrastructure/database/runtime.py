"""Safe local runtime directory validation and minimal database path initialization."""

from __future__ import annotations

import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.engine import make_url

from analystflow.core.config import extract_sqlite_file_path, get_repo_root

_BYTES_PER_GIB = 1024**3
_SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"


class RuntimePathError(RuntimeError):
    """Raised when a local database or runtime directory fails safety checks."""


@dataclass(frozen=True, slots=True)
class SqliteFileInspection:
    """Minimal read-only metadata for an existing local SQLite database file."""

    exists: bool
    size_bytes: int
    valid_sqlite_header: bool | None


def _is_reparse_point(path: Path) -> bool:
    """Detect symlinks and Windows junctions/reparse points cleanly."""
    if path.is_symlink():
        return True
    try:
        st = os.lstat(path)
    except OSError:
        return False
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(reparse_flag and (attrs & reparse_flag))


def ensure_safe_runtime_path(target_path: Path) -> Path:
    """Validate that a local runtime path avoids traversal and symlink/junction escapes."""
    if ".." in target_path.parts:
        raise RuntimePathError("Runtime path must not contain '..' parent traversal components.")
    if not target_path.is_absolute():
        raise RuntimePathError("Runtime path must be an absolute filesystem path.")

    current = target_path
    ancestors: list[Path] = []
    while True:
        ancestors.append(current)
        if current.parent == current:
            break
        current = current.parent

    for ancestor in reversed(ancestors):
        if ancestor.exists() and _is_reparse_point(ancestor):
            raise RuntimePathError(
                "Refusing to access runtime path through a symlink or filesystem junction."
            )

    return target_path.resolve(strict=False)


def reject_repo_runtime_path(resolved_path: Path, repo_root: Path | None = None) -> None:
    """Ensure default local databases/runtime data stay outside the Git source repository."""
    root = (repo_root or get_repo_root()).resolve(strict=False)
    if resolved_path == root or resolved_path.is_relative_to(root):
        raise RuntimePathError(
            "Local runtime database files must remain outside the source-code repository."
        )


def check_minimum_free_disk(target_path: Path, min_free_disk_gb: int) -> int:
    """Verify the target filesystem meets the minimum free-disk guard."""
    probe = target_path
    while not probe.exists():
        if probe.parent == probe:
            raise RuntimePathError("Target drive or root mount does not exist.")
        probe = probe.parent

    free_bytes = shutil.disk_usage(probe).free
    required_bytes = min_free_disk_gb * _BYTES_PER_GIB
    if free_bytes < required_bytes:
        raise RuntimePathError(
            f"Insufficient free disk space: {free_bytes // _BYTES_PER_GIB} GiB free, "
            f"requires at least {min_free_disk_gb} GiB."
        )
    return free_bytes


def inspect_existing_sqlite_file(db_path: Path) -> SqliteFileInspection:
    """Inspect minimal SQLite header metadata without modifying or resetting existing files."""
    if not db_path.exists():
        return SqliteFileInspection(exists=False, size_bytes=0, valid_sqlite_header=None)
    if _is_reparse_point(db_path) or not db_path.is_file():
        raise RuntimePathError("Database path exists but is not a regular non-symlink file.")

    size_bytes = db_path.stat().st_size
    if size_bytes == 0:
        return SqliteFileInspection(exists=True, size_bytes=0, valid_sqlite_header=True)

    with db_path.open("rb") as handle:
        header = handle.read(len(_SQLITE_MAGIC_HEADER))
    valid_header = header == _SQLITE_MAGIC_HEADER
    if not valid_header:
        raise RuntimePathError("Existing file at database path is not a valid SQLite 3 database.")

    return SqliteFileInspection(exists=True, size_bytes=size_bytes, valid_sqlite_header=True)


def initialize_local_database_runtime(
    database_url: str,
    *,
    runtime_root: Path,
    min_free_disk_gb: int,
    repo_root: Path | None = None,
    allow_outside_runtime_root: bool = False,
) -> Path | None:
    """Validate and create only the minimal local database parent directories."""
    url = make_url(database_url)
    sqlite_path = extract_sqlite_file_path(url)
    if sqlite_path is None:
        return None

    safe_runtime_root = ensure_safe_runtime_path(runtime_root)
    reject_repo_runtime_path(safe_runtime_root, repo_root=repo_root)

    safe_db_path = ensure_safe_runtime_path(sqlite_path)
    reject_repo_runtime_path(safe_db_path, repo_root=repo_root)

    if not allow_outside_runtime_root and not safe_db_path.is_relative_to(safe_runtime_root):
        raise RuntimePathError(
            "Persistent local database path must reside inside the configured runtime root."
        )

    check_minimum_free_disk(safe_db_path.parent, min_free_disk_gb=min_free_disk_gb)
    inspect_existing_sqlite_file(safe_db_path)

    # Create only the authorized runtime root and database subdirectory (no uploads/logs/backups).
    if safe_db_path.is_relative_to(safe_runtime_root):
        safe_runtime_root.mkdir(parents=True, exist_ok=True)
    safe_db_path.parent.mkdir(parents=True, exist_ok=True)
    return safe_db_path
