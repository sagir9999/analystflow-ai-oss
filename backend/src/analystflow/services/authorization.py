"""Independent backend deny-by-default authorization policy helpers."""

from __future__ import annotations

from analystflow.core.errors import (
    AccountDisabledError,
    AuthenticationError,
    AuthorizationDeniedError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.identity import (
    ALLOWED_MVP_PERMISSIONS,
    AuthenticatedUser,
    AuthorizationDecision,
    ResourceOwnershipContext,
)

_logger = get_logger("analystflow.authorization")


def evaluate_authorization(
    user: AuthenticatedUser | None,
    permission: str,
    *,
    ownership: ResourceOwnershipContext | None = None,
) -> AuthorizationDecision:
    """Evaluate deny-by-default authorization policy without raising exceptions."""
    if user is None:
        return AuthorizationDecision(allowed=False, reason="missing_identity")

    if user.status != "active":
        return AuthorizationDecision(allowed=False, reason="account_disabled")

    if not permission or "*" in permission or permission not in ALLOWED_MVP_PERMISSIONS:
        return AuthorizationDecision(allowed=False, reason="unknown_or_disallowed_permission")

    if ownership is not None:
        if not ownership.owner_user_id:
            return AuthorizationDecision(allowed=False, reason="missing_owner_context")
        if ownership.owner_user_id != user.user_id:
            return AuthorizationDecision(allowed=False, reason="owner_mismatch")
        if ownership.require_workspace_match:
            if not ownership.workspace_id or not user.configured_workspace_id:
                return AuthorizationDecision(allowed=False, reason="missing_workspace_context")
            if ownership.workspace_id != user.configured_workspace_id:
                return AuthorizationDecision(allowed=False, reason="workspace_mismatch")

    return AuthorizationDecision(allowed=True, reason="authorized")


def require_authorized(
    user: AuthenticatedUser | None,
    permission: str,
    *,
    ownership: ResourceOwnershipContext | None = None,
) -> None:
    """Enforce backend authorization policy and raise sanitized HTTP-mapped errors on denial."""
    decision = evaluate_authorization(user, permission, ownership=ownership)
    if decision.allowed:
        return

    _logger.warning(
        "authorization_denied",
        reason=decision.reason,
        permission=permission,
        user_id=(user.user_id if user is not None else None),
    )

    if decision.reason == "missing_identity":
        raise AuthenticationError("Authentication is required.")
    if decision.reason == "account_disabled":
        raise AccountDisabledError("User account is disabled.")
    raise AuthorizationDeniedError("Access to the requested resource is denied.")
