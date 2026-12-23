"""Approved Phase 5.2 AI conversations, messages, usage, and read-only budget API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Response, status

from analystflow.api.dependencies import get_ai_conversation_service, get_current_user
from analystflow.domain.ai_persistence import (
    BudgetListResponse,
    ConversationCreateRequest,
    ConversationListResponse,
    ConversationResponse,
    MessageCreateRequest,
    MessageListResponse,
    MessageSubmissionResponse,
    UsageSummaryResponse,
)
from analystflow.domain.identity import AuthenticatedUser
from analystflow.services.ai_conversation_service import AIConversationService

ai_router = APIRouter(tags=["ai"])


def _set_no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, max-age=0"


@ai_router.post(
    "/projects/{project_id}/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project-scoped AI conversation (requires Idempotency-Key)",
)
def create_conversation_endpoint(
    project_id: str,
    payload: ConversationCreateRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> ConversationResponse:
    _set_no_store(response)
    created, _replayed = service.create_conversation(
        current_user,
        project_id=project_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return created


@ai_router.get(
    "/projects/{project_id}/conversations",
    response_model=ConversationListResponse,
    summary="List conversations for an owned project",
)
def list_project_conversations_endpoint(
    project_id: str,
    response: Response,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> ConversationListResponse:
    _set_no_store(response)
    return service.list_conversations(
        current_user, project_id=project_id, cursor=cursor, limit=limit
    )


@ai_router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationResponse,
    summary="Retrieve metadata for an owned conversation",
)
def get_conversation_endpoint(
    conversation_id: str,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> ConversationResponse:
    _set_no_store(response)
    return service.get_conversation(current_user, conversation_id=conversation_id)


@ai_router.get(
    "/conversations/{conversation_id}/messages",
    response_model=MessageListResponse,
    summary="List messages in an owned conversation ordered by sequence number",
)
def list_conversation_messages_endpoint(
    conversation_id: str,
    response: Response,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> MessageListResponse:
    _set_no_store(response)
    return service.list_messages(
        current_user, conversation_id=conversation_id, cursor=cursor, limit=limit
    )


@ai_router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageSubmissionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a user message and receive a governed mock-mode non-authoritative reply",
)
def submit_conversation_message_endpoint(
    conversation_id: str,
    payload: MessageCreateRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> MessageSubmissionResponse:
    _set_no_store(response)
    result, _replayed = service.submit_message(
        current_user,
        conversation_id=conversation_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return result


@ai_router.get(
    "/workspaces/{workspace_id}/usage",
    response_model=UsageSummaryResponse,
    summary="Retrieve read-only aggregated AI usage metadata for an owned workspace",
)
def get_workspace_usage_endpoint(
    workspace_id: str,
    response: Response,
    period_key: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> UsageSummaryResponse:
    _set_no_store(response)
    return service.get_workspace_usage(
        current_user, workspace_id=workspace_id, period_key=period_key
    )


@ai_router.get(
    "/projects/{project_id}/usage",
    response_model=UsageSummaryResponse,
    summary="Retrieve read-only aggregated AI usage metadata for an owned project",
)
def get_project_usage_endpoint(
    project_id: str,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> UsageSummaryResponse:
    _set_no_store(response)
    return service.get_project_usage(current_user, project_id=project_id)


@ai_router.get(
    "/workspaces/{workspace_id}/budgets",
    response_model=BudgetListResponse,
    summary="List read-only persisted AI budgets for an owned workspace",
)
def list_workspace_budgets_endpoint(
    workspace_id: str,
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> BudgetListResponse:
    _set_no_store(response)
    return service.list_workspace_budgets(current_user, workspace_id=workspace_id, limit=limit)


@ai_router.get(
    "/workflows/{workflow_id}/usage",
    response_model=UsageSummaryResponse,
    summary="Retrieve read-only aggregated AI usage metadata for an owned workflow",
)
def get_workflow_usage_endpoint(
    workflow_id: str,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    service: AIConversationService = Depends(get_ai_conversation_service),  # noqa: B008
) -> UsageSummaryResponse:
    _set_no_store(response)
    return service.get_workflow_usage(current_user, workflow_id=workflow_id)
