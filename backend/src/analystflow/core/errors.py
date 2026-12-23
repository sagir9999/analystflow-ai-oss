"""Centralized problem-details error contracts and safe FastAPI exception handlers."""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from analystflow.core.logging import get_logger

_logger = get_logger("analystflow.errors")


class ProblemDetails(BaseModel):
    """Sanitized problem-details payload aligned with API_SPECIFICATION.md."""

    code: str
    detail: str
    request_id: str | None = None
    retryable: bool = False


class AppError(Exception):
    """Base application exception mapped to a sanitized HTTP problem-details response."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        detail: str,
        retryable: bool = False,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.retryable = retryable
        self.headers = headers


class ResourceNotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(self, detail: str = "Requested resource was not found.") -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RESOURCE_NOT_FOUND",
            detail=detail,
            retryable=False,
        )


class AuthenticationError(AppError):
    """Raised when identity authentication is missing, invalid, or unsupported."""

    def __init__(self, detail: str = "Authentication credentials are missing or invalid.") -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHORIZED",
            detail=detail,
            retryable=False,
        )


class AccountDisabledError(AppError):
    """Raised when the resolved user account is disabled or suspended."""

    def __init__(self, detail: str = "User account is disabled.") -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ACCOUNT_DISABLED",
            detail=detail,
            retryable=False,
        )


class AuthorizationDeniedError(AppError):
    """Raised when the active user lacks authorization for the target resource or action."""

    def __init__(self, detail: str = "Access to the requested resource is denied.") -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            code="RESOURCE_ACCESS_DENIED",
            detail=detail,
            retryable=False,
        )


class IdentityConflictError(AppError):
    """Raised when persistent user/identity provisioning detects conflicting mappings."""

    def __init__(self, detail: str = "Identity mapping conflict detected.") -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="IDENTITY_CONFLICT",
            detail=detail,
            retryable=False,
        )


class StaleVersionConflictError(AppError):
    """Raised when optimistic row_version concurrency check fails on update."""

    def __init__(
        self, detail: str = "Resource version conflict; reload and retry with latest row_version."
    ) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="STALE_VERSION_CONFLICT",
            detail=detail,
            retryable=False,
        )


class WorkflowStateConflictError(AppError):
    """Raised when an entity or write-ahead intent is in an incompatible lifecycle state."""

    def __init__(self, detail: str = "Resource is in an incompatible lifecycle state.") -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="WORKFLOW_STATE_CONFLICT",
            detail=detail,
            retryable=False,
        )


class ArtifactIntegrityError(AppError):
    """Raised when a committed artifact is missing, unreadable, or fails hash/parse checks."""

    def __init__(
        self,
        detail: str = "Dataset artifact is unavailable or failed integrity verification.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="ARTIFACT_INTEGRITY_FAILURE",
            detail=detail,
            retryable=False,
        )


class ApprovalRequiredError(AppError):
    """Raised when a material operation lacks an active authorized human gate approval."""

    def __init__(
        self,
        detail: str = "Explicit Gate G2 human approval is required before execution.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="APPROVAL_REQUIRED",
            detail=detail,
            retryable=False,
        )


class StaleApprovalError(AppError):
    """Raised when an approval hash, proposal version, or dependency no longer matches."""

    def __init__(
        self,
        detail: str = "Approval or proposal hash is stale; request fresh review.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="STALE_APPROVAL",
            detail=detail,
            retryable=False,
        )


class IdempotencyConflictError(AppError):
    """Raised when reusing an Idempotency-Key with a different request payload fingerprint."""

    def __init__(
        self,
        detail: str = "Idempotency-Key was already used with a different request payload.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="IDEMPOTENCY_CONFLICT",
            detail=detail,
            retryable=False,
        )


class ValidationAppError(AppError):
    """Raised when semantic request parameters (such as cursor or empty patch) are invalid."""

    def __init__(
        self,
        detail: str = "Request validation failed.",
        *,
        code: str = "VALIDATION_ERROR",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=code,
            detail=detail,
            retryable=False,
        )


class PayloadTooLargeError(AppError):
    """Raised when uploaded stream size exceeds configured upload byte bounds."""

    def __init__(
        self, detail: str = "Uploaded payload exceeds configured maximum upload size."
    ) -> None:
        super().__init__(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="DATASET_TOO_LARGE",
            detail=detail,
            retryable=False,
        )


class UnsupportedDatasetMediaError(AppError):
    """Raised when uploaded file extension or media type is disallowed."""

    def __init__(self, detail: str = "Unsupported dataset media type or file format.") -> None:
        super().__init__(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="UNSUPPORTED_MEDIA_TYPE",
            detail=detail,
            retryable=False,
        )


class DatasetValidationError(ValidationAppError):
    """Raised when uploaded tabular dataset content fails structural or security checks."""

    def __init__(
        self,
        detail: str = "Uploaded dataset failed structural or security validation.",
        *,
        code: str = "VALIDATION_ERROR",
    ) -> None:
        super().__init__(detail=detail, code=code)


class ServiceUnavailableError(AppError):
    """Raised when a required service readiness check fails."""

    def __init__(self, detail: str = "Service is not ready.") -> None:
        super().__init__(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="SERVICE_UNAVAILABLE",
            detail=detail,
            retryable=True,
        )


class AIBudgetExceededError(AppError):
    """Raised when an AI call would exceed configured request, token, call, or USD budgets."""

    def __init__(
        self,
        detail: str = "AI usage budget exceeded; workflow paused safely pending authorization.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="AI_BUDGET_EXCEEDED",
            detail=detail,
            retryable=False,
        )


class AIPrivacyPolicyDeniedError(AppError):
    """Raised when outbound AI context violates deny-by-default privacy or redaction rules."""

    def __init__(
        self,
        detail: str = "Outbound AI payload denied by privacy transmission policy.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            code="AI_PRIVACY_POLICY_DENIED",
            detail=detail,
            retryable=False,
        )


class AIProviderNotAuthorizedError(AppError):
    """Raised when a non-mock or unauthorized AI provider/model invocation is attempted."""

    def __init__(
        self,
        detail: str = "Requested AI provider or model is not authorized in this environment.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            code="AI_PROVIDER_NOT_AUTHORIZED",
            detail=detail,
            retryable=False,
        )


class AIProviderTimeoutError(AppError):
    """Raised when an AI provider call exceeds its bounded execution timeout."""

    def __init__(
        self,
        detail: str = "AI provider request exceeded the configured timeout.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            code="AI_PROVIDER_TIMEOUT",
            detail=detail,
            retryable=True,
        )


class AIProviderError(AppError):
    """Raised when an AI provider returns a transport or runtime failure."""

    def __init__(
        self,
        detail: str = "AI provider request failed safely.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="AI_PROVIDER_ERROR",
            detail=detail,
            retryable=False,
        )


class AIOutputValidationError(AppError):
    """Raised when AI output fails strict JSON, schema, safety, or tool-registry validation."""

    def __init__(
        self,
        detail: str = "AI structured output failed strict backend validation.",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="AI_OUTPUT_VALIDATION_FAILED",
            detail=detail,
            retryable=False,
        )


def _get_request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _merge_request_id_header(
    request_id: str | None, extra_headers: dict[str, str] | None = None
) -> dict[str, str]:
    headers = dict(extra_headers or {})
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return headers


def _http_status_to_code(status_code: int) -> str:
    mapping = {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "RESOURCE_ACCESS_DENIED",
        404: "RESOURCE_NOT_FOUND",
        405: "METHOD_NOT_ALLOWED",
        409: "WORKFLOW_STATE_CONFLICT",
        413: "DATASET_TOO_LARGE",
        415: "UNSUPPORTED_MEDIA_TYPE",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMIT_EXCEEDED",
        503: "SERVICE_UNAVAILABLE",
    }
    return mapping.get(status_code, f"HTTP_{status_code}")


def register_exception_handlers(app: FastAPI) -> None:
    """Register centralized exception handlers ensuring zero secret or traceback leakage."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        request_id = _get_request_id(request)
        _logger.warning(
            "application_error",
            error_category=exc.code,
            status_code=exc.status_code,
            request_id=request_id,
        )
        payload = ProblemDetails(
            code=exc.code,
            detail=exc.detail,
            request_id=request_id,
            retryable=exc.retryable,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=_merge_request_id_header(request_id, exc.headers),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = _get_request_id(request)
        safe_locations = [
            ".".join(str(part) for part in err.get("loc", ())) for err in exc.errors()
        ]
        _logger.warning(
            "request_validation_error",
            error_category="VALIDATION_ERROR",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            field_locations=safe_locations,
            request_id=request_id,
        )
        detail = "Request validation failed."
        if safe_locations:
            detail = f"Request validation failed for: {', '.join(safe_locations)}."
        payload = ProblemDetails(
            code="VALIDATION_ERROR",
            detail=detail,
            request_id=request_id,
            retryable=False,
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=payload.model_dump(),
            headers=_merge_request_id_header(request_id),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        request_id = _get_request_id(request)
        code = _http_status_to_code(exc.status_code)
        detail = exc.detail if isinstance(exc.detail, str) else "HTTP error."
        _logger.warning(
            "http_exception",
            error_category=code,
            status_code=exc.status_code,
            request_id=request_id,
        )
        raw_headers = dict(exc.headers) if exc.headers else None
        payload = ProblemDetails(
            code=code,
            detail=detail,
            request_id=request_id,
            retryable=exc.status_code >= 500,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=_merge_request_id_header(request_id, raw_headers),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(request: Request, exc: Exception) -> JSONResponse:
        request_id = _get_request_id(request)
        _logger.error(
            "unhandled_internal_error",
            error_category="INTERNAL_SERVER_ERROR",
            exception_type=type(exc).__name__,
            request_id=request_id,
        )
        payload = ProblemDetails(
            code="INTERNAL_SERVER_ERROR",
            detail="An unexpected internal error occurred.",
            request_id=request_id,
            retryable=False,
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=payload.model_dump(),
            headers=_merge_request_id_header(request_id),
        )
