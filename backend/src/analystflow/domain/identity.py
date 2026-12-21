"""Pure domain contracts for identity principals, user context, and ownership policy."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

AccountStatus = Literal["active", "disabled"]
ResolvedAuthMode = Literal["development_loopback"]


class Permission(StrEnum):
    """Explicit allowlisted MVP permissions (no permissive wildcard roles)."""

    IDENTITY_READ_SELF = "identity:read_self"
    WORKSPACE_READ = "workspace:read"
    PROJECT_CREATE = "project:create"
    PROJECT_READ = "project:read"
    PROJECT_WRITE = "project:write"
    PROJECT_DELETE = "project:delete"
    DATASET_READ = "dataset:read"
    DATASET_WRITE = "dataset:write"
    ARTIFACT_READ = "artifact:read"
    ARTIFACT_WRITE = "artifact:write"
    ARTIFACT_DELETE = "artifact:delete"
    JOB_READ = "job:read"
    JOB_WRITE = "job:write"


ALLOWED_MVP_PERMISSIONS: frozenset[str] = frozenset(item.value for item in Permission)


@dataclass(frozen=True, slots=True)
class IdentityRequestContext:
    """Framework-neutral HTTP request attributes inspected by identity providers."""

    authorization_header: str | None = None
    present_untrusted_headers: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class IdentityPrincipal:
    """Resolved external/local identity assertion prior to loading persistent user state."""

    issuer: str
    subject: str
    auth_mode: ResolvedAuthMode
    internal_user_id_hint: str | None = None
    workspace_context_id: str | None = None


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """Server-verified active/disabled user identity context bound to a request."""

    user_id: str
    issuer: str
    subject: str
    display_name: str
    status: AccountStatus
    auth_mode: ResolvedAuthMode
    configured_workspace_id: str | None = None


@dataclass(frozen=True, slots=True)
class ResourceOwnershipContext:
    """Authoritative ownership attributes evaluated independently by backend policies."""

    owner_user_id: str | None
    workspace_id: str | None = None
    require_workspace_match: bool = False


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    """Structured deny-by-default authorization outcome."""

    allowed: bool
    reason: str
