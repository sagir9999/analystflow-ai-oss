"""Strict RFC 8785 JSON pre-parser middleware for governed preprocessing & G2 mutations.

Rejects duplicate JSON object keys, non-finite constants (`NaN`/`Infinity`), unpaired UTF-16
surrogates, integers outside IEEE-754 safe range, and Unicode NFC normalization-induced key
collisions BEFORE FastAPI/Pydantic parses the request body via stdlib `json.loads`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from analystflow.analytical.canonical_jcs import (
    CanonicalSerializationError,
    normalize_proposal_domain_value,
    parse_json_strict_no_duplicates,
)

_STRICT_JSON_POST_PATTERNS = (
    re.compile(r"^/api/v1/projects/[^/]+/workflows$"),
    re.compile(r"^/api/v1/workflows/[^/]+/transformations$"),
    re.compile(r"^/api/v1/transformations/[^/]+/review-requests$"),
    re.compile(r"^/api/v1/transformations/[^/]+/executions$"),
    re.compile(r"^/api/v1/approval-requests/[^/]+/decisions$"),
    re.compile(r"^/api/v1/projects/[^/]+/analytical-plans$"),
    re.compile(r"^/api/v1/analytical-plans/[^/]+/revisions$"),
    re.compile(r"^/api/v1/plan-versions/[^/]+/review-requests$"),
    re.compile(r"^/api/v1/datasets/[^/]+/restorations$"),
    re.compile(r"^/api/v1/projects/[^/]+/conversations$"),
    re.compile(r"^/api/v1/conversations/[^/]+/messages$"),
    re.compile(r"^/api/v1/workflows/[^/]+/start$"),
    re.compile(r"^/api/v1/workflows/[^/]+/pause$"),
    re.compile(r"^/api/v1/workflows/[^/]+/resume$"),
    re.compile(r"^/api/v1/workflows/[^/]+/cancel$"),
    re.compile(r"^/api/v1/workflows/[^/]+/retry$"),
    re.compile(r"^/api/v1/jobs/[^/]+/cancel$"),
)
_STRICT_JSON_PATCH_PATTERNS = (re.compile(r"^/api/v1/datasets/[^/]+$"),)
_MAX_STRICT_JSON_BYTES = 1024 * 1024


def _is_strict_json_target(scope: Scope) -> bool:
    if scope.get("type") != "http":
        return False
    method = scope.get("method")
    path = str(scope.get("path", ""))
    if method == "POST":
        return any(pattern.match(path) for pattern in _STRICT_JSON_POST_PATTERNS)
    if method == "PATCH":
        return any(pattern.match(path) for pattern in _STRICT_JSON_PATCH_PATTERNS)
    return False


def _validation_error_response(detail: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "code": "VALIDATION_ERROR",
            "detail": detail,
            "request_id": request_id,
            "retryable": False,
        },
        headers={"X-Request-ID": request_id} if request_id else None,
    )


class StrictCanonicalJsonMiddleware:
    """Pure-ASGI guard blocking RFC 8785 canonicalization bypasses on mutation payloads."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not _is_strict_json_target(scope):
            await self._app(scope, receive, send)
            return

        state = scope.get("state")
        request_id = str(state.get("request_id", "")) if isinstance(state, dict) else ""

        chunks: list[bytes] = []
        total = 0
        more_body = True
        while more_body:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > _MAX_STRICT_JSON_BYTES:
                response = JSONResponse(
                    status_code=413,
                    content={
                        "code": "PAYLOAD_TOO_LARGE",
                        "detail": "JSON request body exceeds maximum allowed size.",
                        "request_id": request_id,
                        "retryable": False,
                    },
                    headers={"X-Request-ID": request_id} if request_id else None,
                )
                await response(scope, receive, send)
                return
            chunks.append(chunk)
            more_body = bool(message.get("more_body", False))

        raw_bytes = b"".join(chunks)
        if raw_bytes:
            try:
                raw_text = raw_bytes.decode("utf-8")
                parsed: Any = parse_json_strict_no_duplicates(raw_text)
                normalize_proposal_domain_value(parsed)
            except (UnicodeDecodeError, json.JSONDecodeError, CanonicalSerializationError) as exc:
                msg = (
                    str(exc)
                    if isinstance(exc, CanonicalSerializationError)
                    else "Request body is not valid strict UTF-8 JSON."
                )
                response = _validation_error_response(msg, request_id)
                await response(scope, receive, send)
                return

        sent = False

        async def _replay_receive() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": raw_bytes, "more_body": False}
            return await receive()

        await self._app(scope, _replay_receive, send)
