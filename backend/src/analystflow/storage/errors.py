"""Sanitized storage exceptions avoiding host path and content leakage."""

from __future__ import annotations

from fastapi import status

from analystflow.core.errors import AppError


class StorageError(AppError):
    """Base application exception for storage validation, quota, integrity, or IO failures."""

    def __init__(
        self,
        *,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        code: str = "STORAGE_ERROR",
        detail: str = "A storage operation failed safely.",
        retryable: bool = False,
    ) -> None:
        super().__init__(
            status_code=status_code,
            code=code,
            detail=detail,
            retryable=retryable,
        )


class InvalidStorageKeyError(StorageError):
    """Raised when a storage key, identifier, category, or filename metadata is malformed."""

    def __init__(self, detail: str = "Invalid or unsafe storage key.") -> None:
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="INVALID_STORAGE_KEY",
            detail=detail,
        )


class StorageScopeError(StorageError):
    """Raised when an operation attempts to cross an ownership workspace/project scope."""

    def __init__(self, detail: str = "Storage key is outside the authorized scope.") -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            code="STORAGE_SCOPE_ERROR",
            detail=detail,
        )


class StorageRootSecurityError(StorageError):
    """Raised when the configured runtime root fails path containment or link-safety checks."""

    def __init__(self, detail: str = "Configured storage root failed safety validation.") -> None:
        super().__init__(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="STORAGE_ROOT_ERROR",
            detail=detail,
        )


class StorageObjectNotFoundError(StorageError):
    """Raised when a referenced staged or finalized storage object does not exist."""

    def __init__(self, detail: str = "Requested storage object was not found.") -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            code="STORAGE_OBJECT_NOT_FOUND",
            detail=detail,
        )


class ImmutableStorageConflictError(StorageError):
    """Raised when attempting to overwrite or collide with an immutable finalized object."""

    def __init__(
        self,
        detail: str = "Immutable storage destination already exists and cannot be overwritten.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="IMMUTABLE_STORAGE_CONFLICT",
            detail=detail,
        )


class StorageQuotaExceededError(StorageError):
    """Raised when upload, temporary, project, or runtime storage hard limits are exceeded."""

    def __init__(self, detail: str = "Configured storage quota exceeded for operation.") -> None:
        super().__init__(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="STORAGE_QUOTA_EXCEEDED",
            detail=detail,
        )


class InsufficientDiskSpaceError(StorageError):
    """Raised when host filesystem headroom falls below the required free-disk reserve."""

    def __init__(
        self, detail: str = "Insufficient host free disk headroom for storage operation."
    ) -> None:
        super().__init__(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            code="INSUFFICIENT_DISK_SPACE",
            detail=detail,
            retryable=True,
        )


class ArtifactIntegrityError(StorageError):
    """Raised when byte length or SHA-256 verification detects corruption or mismatch."""

    def __init__(self, detail: str = "Artifact integrity verification failed.") -> None:
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="ARTIFACT_INTEGRITY_FAILURE",
            detail=detail,
        )


class StagingStreamError(StorageError):
    """Raised when an input byte stream fails validation, truncates, or violates empty policy."""

    def __init__(self, detail: str = "Staging stream failed validation or interrupted.") -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="STAGING_STREAM_ERROR",
            detail=detail,
        )


class StoragePermissionError(StorageError):
    """Raised when the filesystem denies access during staging, reading, or finalization."""

    def __init__(
        self, detail: str = "Filesystem permission denied during storage operation."
    ) -> None:
        super().__init__(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="STORAGE_PERMISSION_ERROR",
            detail=detail,
        )


class StorageFinalizationError(StorageError):
    """Raised when verified staged bytes cannot be published safely to immutable storage."""

    def __init__(self, detail: str = "Storage finalization failed safely.") -> None:
        super().__init__(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="STORAGE_FINALIZATION_ERROR",
            detail=detail,
            retryable=True,
        )


class StorageCleanupError(StorageError):
    """Raised when cleanup violates namespace boundaries or cannot remove an owned temp file."""

    def __init__(self, detail: str = "Controlled storage cleanup was rejected or failed.") -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="STORAGE_CLEANUP_ERROR",
            detail=detail,
        )
