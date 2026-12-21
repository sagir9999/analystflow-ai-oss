"""Identity provider abstraction and local development loopback identity provider."""

from __future__ import annotations

from typing import Protocol

from analystflow.core.config import LOOPBACK_HOSTS, Settings
from analystflow.core.errors import AuthenticationError
from analystflow.core.logging import get_logger
from analystflow.domain.identity import IdentityPrincipal, IdentityRequestContext

DEV_LOOPBACK_ISSUER = "analystflow:dev-loopback"
UNTRUSTED_IDENTITY_HEADERS = (
    "x-user-id",
    "x-workspace-id",
    "x-role",
    "x-forwarded-for",
)
_logger = get_logger("analystflow.identity.provider")


class IdentityProvider(Protocol):
    """Protocol decoupling identity resolution from HTTP frameworks and auth transports."""

    def authenticate_request(self, request_context: IdentityRequestContext) -> IdentityPrincipal:
        """Resolve an authenticated principal without trusting client identity claims."""
        ...


class DevelopmentLoopbackIdentityProvider:
    """Deterministic development-only identity provider restricted to loopback dev mode."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def authenticate_request(self, request_context: IdentityRequestContext) -> IdentityPrincipal:
        """Return the configured local development principal or fail closed."""
        if (
            self._settings.app_env not in ("development", "test")
            or self._settings.auth_mode != "development_loopback"
            or not self._settings.dev_auth_bypass
            or self._settings.backend_host.strip().lower() not in LOOPBACK_HOSTS
        ):
            raise AuthenticationError(
                "Development loopback identity is disabled outside local loopback development."
            )

        if request_context.authorization_header is not None:
            _logger.warning(
                "rejected_authorization_header_in_dev_mode",
                auth_mode=self._settings.auth_mode,
            )
            raise AuthenticationError(
                "Authorization bearer/header credentials are not accepted in dev loopback mode."
            )

        if request_context.present_untrusted_headers:
            _logger.warning(
                "ignored_untrusted_identity_headers",
                header_names=list(request_context.present_untrusted_headers),
            )

        return IdentityPrincipal(
            issuer=DEV_LOOPBACK_ISSUER,
            subject=self._settings.dev_user_id,
            auth_mode="development_loopback",
            internal_user_id_hint=self._settings.dev_user_id,
            workspace_context_id=self._settings.dev_workspace_id,
        )
