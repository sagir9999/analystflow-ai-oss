"""Request correlation ID, mutation origin/content-type guard, and HTTP logging middleware."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Iterable
from urllib.parse import urlsplit

import structlog
from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from analystflow.core.errors import ProblemDetails
from analystflow.core.logging import get_logger

_REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_DATASET_UPLOAD_PATH_RE = re.compile(r"^/api/v1/projects/[0-9a-fA-F-]+/datasets$")
_SIMPLE_FORM_MEDIA_TYPES = frozenset(
    {
        "application/x-www-form-urlencoded",
        "multipart/form-data",
        "text/plain",
    }
)
_logger = get_logger("analystflow.http")


def resolve_request_id(inbound_value: str | None) -> str:
    """Validate an inbound request ID or generate a fresh server-side UUID4 identifier.

    Request identifiers are strictly for tracing and never confer identity or authorization.
    """
    if inbound_value:
        candidate = inbound_value.strip()
        if _VALID_REQUEST_ID_RE.match(candidate):
            return candidate
    return str(uuid.uuid4())


def _safe_route_label(request: Request) -> str:
    """Return parameterized route template when matched, or a safe fallback for unknown routes."""
    route = request.scope.get("route")
    route_path = getattr(route, "path", None)
    if isinstance(route_path, str):
        return route_path
    return "<unmatched_route>"


def _extract_origin(raw_url: str) -> str | None:
    """Extract normalized `<scheme>://<netloc>` origin from an Origin or Referer header."""
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned or cleaned.lower() == "null":
        return None
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach isolated per-request correlation IDs, duration timing, and sanitized logs."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = resolve_request_id(request.headers.get(_REQUEST_ID_HEADER))
        request.state.request_id = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers[_REQUEST_ID_HEADER] = request_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
            _logger.info(
                "http_request_completed",
                method=request.method,
                route=_safe_route_label(request),
                status_code=status_code,
                duration_ms=duration_ms,
                request_id=request_id,
            )
            structlog.contextvars.clear_contextvars()


class LocalMutationSecurityMiddleware(BaseHTTPMiddleware):
    """Enforce Origin/Referer CSRF validation and JSON content-type bounds on mutations."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_origins: Iterable[str],
        max_upload_body_bytes: int = (25 * 1024 * 1024) + (1024 * 1024),
    ) -> None:
        super().__init__(app)
        self._allowed_origins = frozenset(o.strip().rstrip("/").lower() for o in allowed_origins)
        self._max_upload_body_bytes = max_upload_body_bytes

    def _reject(
        self,
        request: Request,
        *,
        status_code: int,
        code: str,
        detail: str,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        _logger.warning(
            "mutation_security_rejected",
            error_category=code,
            status_code=status_code,
            request_id=request_id,
        )
        payload = ProblemDetails(
            code=code,
            detail=detail,
            request_id=request_id,
            retryable=False,
        )
        return JSONResponse(status_code=status_code, content=payload.model_dump())

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method.upper() not in _MUTATING_METHODS:
            return await call_next(request)

        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch_site == "cross-site":
            return self._reject(
                request,
                status_code=status.HTTP_403_FORBIDDEN,
                code="CROSS_SITE_REQUEST_BLOCKED",
                detail="Cross-site state-changing requests are forbidden.",
            )

        origin_header = request.headers.get("origin")
        if origin_header is not None:
            parsed_origin = _extract_origin(origin_header)
            if parsed_origin is None or parsed_origin not in self._allowed_origins:
                return self._reject(
                    request,
                    status_code=status.HTTP_403_FORBIDDEN,
                    code="ORIGIN_NOT_ALLOWED",
                    detail="Origin is not permitted for state-changing requests.",
                )
        else:
            referer_header = request.headers.get("referer")
            if referer_header is not None:
                parsed_referer = _extract_origin(referer_header)
                if parsed_referer is None or parsed_referer not in self._allowed_origins:
                    return self._reject(
                        request,
                        status_code=status.HTTP_403_FORBIDDEN,
                        code="ORIGIN_NOT_ALLOWED",
                        detail="Referer origin is not permitted for state-changing requests.",
                    )

        raw_content_type = request.headers.get("content-type") or ""
        media_type = raw_content_type.split(";", 1)[0].strip().lower()
        is_dataset_upload = request.method.upper() == "POST" and bool(
            _DATASET_UPLOAD_PATH_RE.match(request.url.path)
        )

        if is_dataset_upload:
            if media_type != "multipart/form-data":
                return self._reject(
                    request,
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    code="UNSUPPORTED_MEDIA_TYPE",
                    detail="Dataset upload endpoints require 'multipart/form-data'.",
                )
            content_length_raw = request.headers.get("content-length")
            if content_length_raw is not None:
                try:
                    if int(content_length_raw) > self._max_upload_body_bytes:
                        return self._reject(
                            request,
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            code="DATASET_TOO_LARGE",
                            detail="Uploaded request exceeds configured maximum upload size.",
                        )
                except ValueError:
                    return self._reject(
                        request,
                        status_code=status.HTTP_400_BAD_REQUEST,
                        code="BAD_REQUEST",
                        detail="Invalid Content-Length header.",
                    )
            return await call_next(request)

        if media_type in _SIMPLE_FORM_MEDIA_TYPES:
            return self._reject(
                request,
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                code="UNSUPPORTED_MEDIA_TYPE",
                detail="Simple form and plain-text media types are forbidden for mutations.",
            )

        content_length_raw = request.headers.get("content-length")
        has_body = False
        if content_length_raw is not None:
            try:
                has_body = int(content_length_raw) > 0
            except ValueError:
                has_body = True

        if (request.method.upper() in ("POST", "PUT", "PATCH") or has_body) and (
            media_type != "application/json"
        ):
            return self._reject(
                request,
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                code="UNSUPPORTED_MEDIA_TYPE",
                detail="State-changing API requests must use 'application/json'.",
            )

        return await call_next(request)


class _UploadStreamTooLargeError(Exception):
    """Internal control-flow signal when streamed upload body exceeds cap."""


class StreamingUploadSizeLimitMiddleware:
    """Pure ASGI middleware bounding streamed upload body bytes before multipart spooling."""

    def __init__(self, app: ASGIApp, *, max_upload_body_bytes: int) -> None:
        self.app = app
        self._max_bytes = max_upload_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or str(scope.get("method", "")).upper() != "POST"
            or not _DATASET_UPLOAD_PATH_RE.match(str(scope.get("path", "")))
        ):
            await self.app(scope, receive, send)
            return

        received = 0
        limit_exceeded = False
        response_started = False

        async def _bounded_receive() -> Message:
            nonlocal received, limit_exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self._max_bytes:
                    limit_exceeded = True
                    raise _UploadStreamTooLargeError()
            return message

        async def _tracked_send(message: Message) -> None:
            nonlocal response_started
            if limit_exceeded:
                # Suppress any downstream 400 generated by aborted multipart parsing.
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, _bounded_receive, _tracked_send)
        except _UploadStreamTooLargeError:
            limit_exceeded = True

        if not limit_exceeded or response_started:
            return

        request_id = None
        for raw_k, raw_v in scope.get("headers", ()):
            if raw_k.lower() == b"x-request-id":
                request_id = resolve_request_id(raw_v.decode("latin1"))
                break
        payload = ProblemDetails(
            code="DATASET_TOO_LARGE",
            detail="Uploaded stream exceeds configured maximum upload size.",
            request_id=request_id,
            retryable=False,
        )
        body = json.dumps(payload.model_dump()).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status.HTTP_413_CONTENT_TOO_LARGE,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})
