"""Approved Core MVP current-user endpoint (`GET /api/v1/me`)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from analystflow.api.dependencies import get_current_user
from analystflow.domain.identity import AccountStatus, AuthenticatedUser, Permission
from analystflow.services.authorization import require_authorized

me_router = APIRouter(tags=["identity"])


class CurrentUserResponse(BaseModel):
    """Sanitized public current-user response contract aligned with API_SPECIFICATION.md."""

    user_id: str
    display_name: str
    status: AccountStatus
    auth_mode: Literal["development_loopback"]
    hosted_auth_implemented: Literal[False]


@me_router.get(
    "/me",
    response_model=CurrentUserResponse,
    summary="Get current authenticated user profile (development loopback foundation)",
)
def get_current_user_profile(
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
) -> CurrentUserResponse:
    """Return minimal safe identity details after backend policy verification."""
    require_authorized(current_user, Permission.IDENTITY_READ_SELF)
    return CurrentUserResponse(
        user_id=current_user.user_id,
        display_name=current_user.display_name,
        status=current_user.status,
        auth_mode=current_user.auth_mode,
        hosted_auth_implemented=False,
    )
