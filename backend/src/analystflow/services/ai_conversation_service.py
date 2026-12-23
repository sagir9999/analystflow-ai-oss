"""Governed AI conversation, message, durable usage, and read-only budget service (`Phase 5.2`).

Key safety guarantees:
- Authoritative actor identity, role (`user`/`assistant`), and `trust_level` are server-derived.
- Conversation titles and messages pass privacy policy screening BEFORE persistence.
- `Idempotency-Key` is required on `POST` mutations and bound to
  `(actor_user_id, operation, target_id, idempotency_key)` + canonical SHA-256 fingerprint.
- No DB write transaction is ever held open during provider invocation (`Tx1` -> `mock gateway` ->
  `Tx2a reconcile` -> `Tx2b assistant message + idempotency`).
- Failure to persist an assistant reply NEVER erases committed usage accounting.
- Read-only `GET` endpoints NEVER create `budgets` rows or any other DB references.
- Zero message content, titles, prompts, responses, or secrets enter `ai_usage_records` or
  `audit_events`.
"""

from __future__ import annotations

import base64
import json
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from analystflow.ai.budgets import micro_to_usd_str, usd_to_micro_ceil
from analystflow.ai.durable_budgets import (
    DatabaseBackedAIBudgetLedger,
    DurableReservation,
    ReconciliationResult,
    verify_tenant_coherence_tx,
)
from analystflow.ai.gateway import GovernedAIGateway
from analystflow.ai.privacy import PrivacyPolicy, evaluate_privacy_policy
from analystflow.ai.prompts.framing import build_framed_prompt, estimate_tokens
from analystflow.ai.providers.base import DeterministicMockAIProvider
from analystflow.ai.schemas.contracts import (
    AIBudgetLimits,
    AIContextItem,
    AIGatewayRequest,
    AIModelConfig,
    AIPurpose,
    DataClassification,
    PayloadKind,
)
from analystflow.analytical.canonical_jcs import compute_request_fingerprint
from analystflow.core.config import Settings
from analystflow.core.errors import (
    AIBudgetExceededError,
    AIPrivacyPolicyDeniedError,
    IdempotencyConflictError,
    ResourceNotFoundError,
    StaleVersionConflictError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.domain.ai_persistence import (
    BudgetListResponse,
    BudgetResponse,
    ConversationCreateRequest,
    ConversationListResponse,
    ConversationResponse,
    MessageCreateRequest,
    MessageListResponse,
    MessageResponse,
    MessageSubmissionResponse,
    MessageUsageRead,
    UsageBreakdownItem,
    UsageSummaryResponse,
)
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.infrastructure.database.session import immediate_write_session_scope
from analystflow.repositories.ai_models import (
    AIUsageRecordModel,
    BudgetModel,
    ConversationModel,
    MessageModel,
)
from analystflow.repositories.preprocessing_models import (
    AuditEventModel,
    IdempotencyRecordModel,
    WorkflowModel,
)
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.authorization import require_authorized

_IDEM_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_MOCK_REPLY_NOTICE = (
    "Mock-generated non-authoritative advisory reply; cannot execute analytical tools, "
    "modify datasets, or bypass Gates G1-G4."
)
_PROMPT_VERSION = "conversation-mock-v1"
_IDEM_TTL = timedelta(hours=24)


class _MockReplyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reply: str = Field(min_length=1, max_length=4000)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _validate_idempotency_key(raw: str | None) -> str:
    if raw is None or not raw.strip():
        raise ValidationAppError("Idempotency-Key header is required.")
    cleaned = raw.strip()
    if not _IDEM_KEY_PATTERN.match(cleaned):
        raise ValidationAppError(
            "Idempotency-Key must be 8-128 characters matching [A-Za-z0-9._:-]."
        )
    return cleaned


def _encode_conv_cursor(created_at: datetime, conv_id: str) -> str:
    payload = {"t": created_at.astimezone(UTC).isoformat(), "id": conv_id}
    return base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")


def _decode_conv_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
        return datetime.fromisoformat(str(data["t"])), str(data["id"])
    except Exception as exc:
        raise ValidationAppError("Invalid pagination cursor.") from exc


def _to_conversation_response(row: ConversationModel) -> ConversationResponse:
    return ConversationResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        project_id=row.project_id,
        workflow_id=row.workflow_id,
        created_by_user_id=row.created_by_user_id,
        title=row.title,
        status=row.status,  # type: ignore[arg-type]
        row_version=row.row_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_message_response(
    row: MessageModel,
    usage_row: AIUsageRecordModel | None = None,
) -> MessageResponse:
    is_mock = bool(usage_row is not None and usage_row.provider == "mock")
    notice = _MOCK_REPLY_NOTICE if (row.role == "assistant" and is_mock) else None
    return MessageResponse(
        id=row.id,
        conversation_id=row.conversation_id,
        workspace_id=row.workspace_id,
        project_id=row.project_id,
        actor_user_id=row.actor_user_id,
        ai_usage_record_id=row.ai_usage_record_id,
        role=row.role,  # type: ignore[arg-type]
        sequence_number=row.sequence_number,
        content=row.content,
        classification=DataClassification(row.classification),
        contains_pii_flag=row.contains_pii_flag,
        trust_level=row.trust_level,  # type: ignore[arg-type]
        is_mock=is_mock,
        provider=usage_row.provider if usage_row is not None else None,
        model=usage_row.model if usage_row is not None else None,
        governance_notice=notice,
        created_at=row.created_at,
    )


def _to_budget_response(row: BudgetModel) -> BudgetResponse:
    remaining = max(0, row.limit_usd_micro - row.spent_usd_micro - row.reserved_usd_micro)
    return BudgetResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        project_id=row.project_id,
        scope_type=row.scope_type,  # type: ignore[arg-type]
        period_key=row.period_key,
        limit_usd=micro_to_usd_str(row.limit_usd_micro),
        spent_usd=micro_to_usd_str(row.spent_usd_micro),
        reserved_usd=micro_to_usd_str(row.reserved_usd_micro),
        remaining_usd=micro_to_usd_str(remaining),
        max_calls_per_workflow=row.max_calls_per_workflow,
        max_input_tokens_per_workflow=row.max_input_tokens_per_workflow,
        max_output_tokens_per_workflow=row.max_output_tokens_per_workflow,
        max_concurrent_calls=row.max_concurrent_calls,
        status=row.status,  # type: ignore[arg-type]
        row_version=row.row_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _audit_conversation_tx(
    session: Session,
    *,
    workspace_id: str,
    project_id: str,
    workflow_id: str | None,
    actor_user_id: str,
    event_type: str,
    entity_type: str,
    entity_id: str,
    summary: str,
    details: dict[str, Any],
    now_utc: datetime,
) -> None:
    session.add(
        AuditEventModel(
            id=str(uuid4()),
            workspace_id=workspace_id,
            project_id=project_id,
            workflow_id=workflow_id,
            actor_user_id=actor_user_id,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            summary=summary[:500],
            details_json=json.dumps(details, sort_keys=True, separators=(",", ":")),
            created_at=now_utc,
        )
    )


def _check_idempotency_tx(
    session: Session,
    *,
    actor_user_id: str,
    operation: str,
    target_id: str,
    idempotency_key: str,
    fingerprint: str,
) -> IdempotencyRecordModel | None:
    existing = session.scalar(
        select(IdempotencyRecordModel).where(
            IdempotencyRecordModel.actor_user_id == actor_user_id,
            IdempotencyRecordModel.operation == operation,
            IdempotencyRecordModel.target_id == target_id,
            IdempotencyRecordModel.idempotency_key == idempotency_key,
        )
    )
    if existing is None:
        return None
    if existing.request_fingerprint != fingerprint:
        raise IdempotencyConflictError(
            "Idempotency-Key was already used with a different request payload."
        )
    return existing


def _build_usage_summary(
    *,
    scope_type: Literal["workspace", "project", "workflow"],
    scope_id: str,
    period_key: str | None,
    rows: list[AIUsageRecordModel],
) -> UsageSummaryResponse:
    total_calls = len(rows)
    allowed_calls = sum(1 for r in rows if r.policy_decision == "allowed")
    denied_calls = total_calls - allowed_calls
    unreleased_slots = sum(1 for r in rows if not r.slot_released)
    reserved_micro = sum(r.reserved_cost_usd_micro for r in rows if r.outcome == "reserved")
    spent_micro = sum(r.actual_cost_usd_micro or 0 for r in rows if r.outcome != "reserved")
    overrun_micro = sum(r.overrun_usd_micro for r in rows)
    total_in = sum(
        (r.actual_input_tokens if r.actual_input_tokens is not None else r.reserved_input_tokens)
        for r in rows
    )
    total_out = sum(
        (r.actual_output_tokens if r.actual_output_tokens is not None else r.reserved_output_tokens)
        for r in rows
    )

    def _group(key_fn: Any) -> list[UsageBreakdownItem]:
        buckets: dict[str, dict[str, int]] = defaultdict(
            lambda: {"calls": 0, "in": 0, "out": 0, "usd": 0, "overrun": 0}
        )
        for row in rows:
            k = str(key_fn(row))
            b = buckets[k]
            b["calls"] += 1
            b["in"] += (
                row.actual_input_tokens
                if row.actual_input_tokens is not None
                else row.reserved_input_tokens
            )
            b["out"] += (
                row.actual_output_tokens
                if row.actual_output_tokens is not None
                else row.reserved_output_tokens
            )
            b["usd"] += row.actual_cost_usd_micro or 0
            b["overrun"] += row.overrun_usd_micro
        return [
            UsageBreakdownItem(
                key=k,
                calls=v["calls"],
                input_tokens=v["in"],
                output_tokens=v["out"],
                actual_usd=micro_to_usd_str(v["usd"]),
                overrun_usd=micro_to_usd_str(v["overrun"]),
            )
            for k, v in sorted(buckets.items())
        ]

    return UsageSummaryResponse(
        scope_type=scope_type,
        scope_id=scope_id,
        period_key=period_key,
        total_calls=total_calls,
        allowed_calls=allowed_calls,
        denied_calls=denied_calls,
        unreleased_slots=unreleased_slots,
        reserved_usd=micro_to_usd_str(reserved_micro),
        spent_usd=micro_to_usd_str(spent_micro),
        overrun_usd=micro_to_usd_str(overrun_micro),
        total_input_tokens=total_in,
        total_output_tokens=total_out,
        by_outcome=_group(lambda r: r.outcome),
        by_purpose=_group(lambda r: r.purpose),
        by_model=_group(lambda r: r.model),
    )


class AIConversationService:
    """Application service for Phase 5.2 durable AI conversations, usage, and read-only budgets."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        mock_provider: DeterministicMockAIProvider | None = None,
        model_config: AIModelConfig | None = None,
        budget_limits: AIBudgetLimits | None = None,
        privacy_policy: PrivacyPolicy | None = None,
        instance_id: str | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._limits = budget_limits or AIBudgetLimits.from_settings(settings)
        self._model_config = model_config or AIModelConfig.from_settings(settings)
        self._privacy_policy = privacy_policy or PrivacyPolicy()
        self._provider = mock_provider or DeterministicMockAIProvider(
            model_name=self._model_config.model,
            default_response=json.dumps(
                {
                    "reply": (
                        "Mock acknowledgment received. No analytical tools were executed and "
                        "no executable plan was created."
                    )
                }
            ),
        )
        self._ledger = DatabaseBackedAIBudgetLedger(
            session_factory=session_factory,
            limits=self._limits,
            instance_id=instance_id,
        )
        self._gateway = GovernedAIGateway(
            provider=self._provider,
            model_config=self._model_config,
            budget_limits=self._limits,
            privacy_policy=self._privacy_policy,
        )

    @property
    def ledger(self) -> DatabaseBackedAIBudgetLedger:
        return self._ledger

    def _require_owned_workspace(
        self, session: Session, user: AuthenticatedUser, workspace_id: str
    ) -> WorkspaceModel:
        ws = session.get(WorkspaceModel, workspace_id)
        if (
            ws is None
            or ws.status != "active"
            or ws.owner_user_id != user.user_id
            or ws.id != user.configured_workspace_id
        ):
            raise ResourceNotFoundError("Workspace not found.")
        require_authorized(
            user,
            Permission.WORKSPACE_READ,
            ownership=ResourceOwnershipContext(
                owner_user_id=ws.owner_user_id,
                workspace_id=ws.id,
                require_workspace_match=True,
            ),
        )
        return ws

    def _require_owned_project(
        self, session: Session, user: AuthenticatedUser, project_id: str, permission: str
    ) -> tuple[WorkspaceModel, ProjectModel]:
        project = session.scalar(
            select(ProjectModel).where(
                ProjectModel.id == project_id,
                ProjectModel.status != "deleted",
            )
        )
        if project is None:
            raise ResourceNotFoundError("Project not found.")
        ws = session.get(WorkspaceModel, project.workspace_id)
        if ws is None or ws.owner_user_id != user.user_id or ws.id != user.configured_workspace_id:
            raise ResourceNotFoundError("Project not found.")
        require_authorized(
            user,
            permission,
            ownership=ResourceOwnershipContext(
                owner_user_id=ws.owner_user_id,
                workspace_id=ws.id,
                require_workspace_match=True,
            ),
        )
        return ws, project

    def _require_owned_workflow(
        self, session: Session, user: AuthenticatedUser, workflow_id: str, permission: str
    ) -> tuple[WorkspaceModel, ProjectModel, WorkflowModel]:
        workflow = session.get(WorkflowModel, workflow_id)
        if workflow is None:
            raise ResourceNotFoundError("Workflow not found.")
        ws, project = self._require_owned_project(session, user, workflow.project_id, permission)
        if workflow.workspace_id != ws.id:
            raise ResourceNotFoundError("Workflow not found.")
        return ws, project, workflow

    def _validate_text_privacy(
        self,
        *,
        user: AuthenticatedUser,
        workspace_id: str,
        project_id: str,
        workflow_id: str | None,
        label: str,
        content: str,
        classification: DataClassification,
        contains_pii_flag: bool,
    ) -> None:
        probe_req = AIGatewayRequest(
            workspace_id=workspace_id,
            project_id=project_id,
            workflow_id=workflow_id or "pre-workflow",
            purpose=AIPurpose.OBJECTIVE_INTERPRETATION,
            prompt_version=_PROMPT_VERSION,
            system_instruction="Validate user communication payload against privacy policy.",
            context_items=(
                AIContextItem(
                    label=label,
                    kind=PayloadKind.OBJECTIVE_METADATA,
                    classification=classification,
                    content=content,
                    trusted=False,
                    contains_pii_flag=contains_pii_flag,
                ),
            ),
            owner_user_id=user.user_id,
            required_permission=Permission.PROJECT_WRITE,
        )
        decision = evaluate_privacy_policy(probe_req, policy=self._privacy_policy)
        if not decision.allowed:
            raise AIPrivacyPolicyDeniedError(decision.reason)

    def create_conversation(
        self,
        user: AuthenticatedUser,
        *,
        project_id: str,
        payload: ConversationCreateRequest,
        idempotency_key: str | None,
    ) -> tuple[ConversationResponse, bool]:
        """Create a project-scoped conversation with required Idempotency-Key and privacy check."""
        idem_key = _validate_idempotency_key(idempotency_key)
        clean_title = payload.title.strip()
        if not clean_title:
            raise ValidationAppError("Conversation title must not be blank.")

        fingerprint = compute_request_fingerprint(
            {"title": clean_title, "workflow_id": payload.workflow_id}
        )
        now = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            ws, project = self._require_owned_project(
                session, user, project_id, Permission.PROJECT_WRITE
            )
            if payload.workflow_id is not None:
                verify_tenant_coherence_tx(
                    session,
                    workspace_id=ws.id,
                    project_id=project.id,
                    workflow_id=payload.workflow_id,
                )

            replayed = _check_idempotency_tx(
                session,
                actor_user_id=user.user_id,
                operation="create_conversation",
                target_id=project.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                return ConversationResponse.model_validate_json(replayed.response_body_json), True

            self._validate_text_privacy(
                user=user,
                workspace_id=ws.id,
                project_id=project.id,
                workflow_id=payload.workflow_id,
                label="conversation_title",
                content=clean_title,
                classification=DataClassification.INTERNAL,
                contains_pii_flag=False,
            )

            conv = ConversationModel(
                id=str(uuid4()),
                workspace_id=ws.id,
                project_id=project.id,
                workflow_id=payload.workflow_id,
                created_by_user_id=user.user_id,
                title=clean_title,
                status="active",
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            session.add(conv)
            response = _to_conversation_response(conv)
            session.add(
                IdempotencyRecordModel(
                    id=str(uuid4()),
                    workspace_id=ws.id,
                    actor_user_id=user.user_id,
                    operation="create_conversation",
                    target_id=project.id,
                    idempotency_key=idem_key,
                    request_fingerprint=fingerprint,
                    response_status_code=201,
                    response_body_json=response.model_dump_json(),
                    created_at=now,
                    expires_at=now + _IDEM_TTL,
                )
            )
            _audit_conversation_tx(
                session,
                workspace_id=ws.id,
                project_id=project.id,
                workflow_id=payload.workflow_id,
                actor_user_id=user.user_id,
                event_type="conversation_created",
                entity_type="conversation",
                entity_id=conv.id,
                summary="Created project-scoped conversation.",
                details={"status": "active", "has_workflow": payload.workflow_id is not None},
                now_utc=now,
            )
            return response, False

    def list_conversations(
        self,
        user: AuthenticatedUser,
        *,
        project_id: str,
        cursor: str | None = None,
        limit: int = 20,
    ) -> ConversationListResponse:
        """Read-only keyset-paginated list of project conversations."""
        session = self._session_factory()
        try:
            ws, project = self._require_owned_project(
                session, user, project_id, Permission.PROJECT_READ
            )
            stmt = select(ConversationModel).where(
                ConversationModel.workspace_id == ws.id,
                ConversationModel.project_id == project.id,
            )
            if cursor:
                cursor_ts, cursor_id = _decode_conv_cursor(cursor)
                stmt = stmt.where(
                    (ConversationModel.created_at < cursor_ts)
                    | (
                        (ConversationModel.created_at == cursor_ts)
                        & (ConversationModel.id < cursor_id)
                    )
                )
            stmt = stmt.order_by(
                ConversationModel.created_at.desc(), ConversationModel.id.desc()
            ).limit(limit + 1)
            rows = list(session.scalars(stmt).all())
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            next_cursor = (
                _encode_conv_cursor(page_rows[-1].created_at, page_rows[-1].id)
                if has_more and page_rows
                else None
            )
            return ConversationListResponse(
                items=[_to_conversation_response(r) for r in page_rows],
                cursor=next_cursor,
                limit=limit,
                has_more=has_more,
            )
        finally:
            session.close()

    def get_conversation(
        self, user: AuthenticatedUser, *, conversation_id: str
    ) -> ConversationResponse:
        """Read-only retrieval of an owned conversation (404 across tenants)."""
        session = self._session_factory()
        try:
            conv = session.get(ConversationModel, conversation_id)
            if conv is None:
                raise ResourceNotFoundError("Conversation not found.")
            ws, project = self._require_owned_project(
                session, user, conv.project_id, Permission.PROJECT_READ
            )
            if conv.workspace_id != ws.id or conv.project_id != project.id:
                raise ResourceNotFoundError("Conversation not found.")
            return _to_conversation_response(conv)
        finally:
            session.close()

    def list_messages(
        self,
        user: AuthenticatedUser,
        *,
        conversation_id: str,
        cursor: str | None = None,
        limit: int = 50,
    ) -> MessageListResponse:
        """Read-only sequence-ordered list of messages joined with non-sensitive usage metadata."""
        session = self._session_factory()
        try:
            conv = session.get(ConversationModel, conversation_id)
            if conv is None:
                raise ResourceNotFoundError("Conversation not found.")
            ws, project = self._require_owned_project(
                session, user, conv.project_id, Permission.PROJECT_READ
            )
            if conv.workspace_id != ws.id or conv.project_id != project.id:
                raise ResourceNotFoundError("Conversation not found.")

            stmt = select(MessageModel).where(
                MessageModel.conversation_id == conv.id,
                MessageModel.workspace_id == ws.id,
                MessageModel.project_id == project.id,
            )
            if cursor is not None:
                try:
                    after_seq = int(cursor)
                except ValueError as exc:
                    raise ValidationAppError("Invalid message sequence cursor.") from exc
                stmt = stmt.where(MessageModel.sequence_number > after_seq)
            stmt = stmt.order_by(MessageModel.sequence_number.asc()).limit(limit + 1)
            rows = list(session.scalars(stmt).all())
            has_more = len(rows) > limit
            page_rows = rows[:limit]

            usage_ids = [r.ai_usage_record_id for r in page_rows if r.ai_usage_record_id]
            usage_map: dict[str, AIUsageRecordModel] = {}
            if usage_ids:
                for u in session.scalars(
                    select(AIUsageRecordModel).where(
                        AIUsageRecordModel.id.in_(usage_ids),
                        AIUsageRecordModel.workspace_id == ws.id,
                    )
                ).all():
                    usage_map[u.id] = u

            items = [
                _to_message_response(r, usage_map.get(r.ai_usage_record_id or ""))
                for r in page_rows
            ]
            next_cursor = str(page_rows[-1].sequence_number) if has_more and page_rows else None
            return MessageListResponse(
                items=items,
                cursor=next_cursor,
                limit=limit,
                has_more=has_more,
            )
        finally:
            session.close()

    def submit_message(
        self,
        user: AuthenticatedUser,
        *,
        conversation_id: str,
        payload: MessageCreateRequest,
        idempotency_key: str | None,
    ) -> tuple[MessageSubmissionResponse, bool]:
        """Submit user message using 3-phase non-locking Tx lifecycle + governed mock gateway."""
        idem_key = _validate_idempotency_key(idempotency_key)
        clean_content = payload.content.strip()
        if not clean_content:
            raise ValidationAppError("Message content must not be blank.")

        fingerprint = compute_request_fingerprint(
            {
                "content": clean_content,
                "expected_row_version": payload.expected_row_version,
                "classification": payload.classification.value,
                "contains_pii_flag": payload.contains_pii_flag,
            }
        )
        now = _utc_now()
        request_id = str(uuid4())
        replayed_resp: MessageSubmissionResponse | None = None

        # --- Tx 1: Short atomic write (authz, idempotency, CAS, privacy, user msg, reserve) ---
        denied_to_record: dict[str, Any] | None = None
        denied_exc: AIPrivacyPolicyDeniedError | AIBudgetExceededError | None = None
        gw_request: AIGatewayRequest | None = None
        reservation: DurableReservation | None = None
        user_msg_resp: MessageResponse | None = None
        conv_id = ""
        ws_id = ""
        proj_id = ""
        wf_id: str | None = None
        with immediate_write_session_scope(self._session_factory) as session:
            conv = session.get(ConversationModel, conversation_id)
            if conv is None:
                raise ResourceNotFoundError("Conversation not found.")
            ws, project = self._require_owned_project(
                session, user, conv.project_id, Permission.PROJECT_WRITE
            )
            if conv.workspace_id != ws.id or conv.project_id != project.id:
                raise ResourceNotFoundError("Conversation not found.")

            replayed = _check_idempotency_tx(
                session,
                actor_user_id=user.user_id,
                operation="submit_message",
                target_id=conv.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                if replayed.response_status_code != 201:
                    raise WorkflowStateConflictError(
                        "Message submission with this Idempotency-Key is already in progress "
                        "or ended with an uncertain outcome; inspect conversation and usage state "
                        "before retrying with a new Idempotency-Key."
                    )
                replayed_resp = MessageSubmissionResponse.model_validate_json(
                    replayed.response_body_json
                )
            else:
                if conv.status != "active":
                    raise WorkflowStateConflictError("Conversation is closed.")
                if conv.row_version != payload.expected_row_version:
                    raise StaleVersionConflictError(
                        "Conversation row_version mismatch; reload latest conversation state."
                    )

                try:
                    self._validate_text_privacy(
                        user=user,
                        workspace_id=ws.id,
                        project_id=project.id,
                        workflow_id=conv.workflow_id,
                        label="user_message",
                        content=clean_content,
                        classification=payload.classification,
                        contains_pii_flag=payload.contains_pii_flag,
                    )
                except AIPrivacyPolicyDeniedError as exc:
                    denied_exc = exc
                    denied_to_record = {
                        "workspace_id": ws.id,
                        "project_id": project.id,
                        "workflow_id": conv.workflow_id,
                        "actor_user_id": user.user_id,
                        "request_id": request_id,
                        "idempotency_key": idem_key,
                        "purpose": AIPurpose.OBJECTIVE_INTERPRETATION.value,
                        "prompt_version": _PROMPT_VERSION,
                        "policy_version": self._privacy_policy.policy_version,
                        "provider": self._model_config.provider,
                        "model": self._model_config.model,
                        "classification": payload.classification,
                        "outcome": "denied",
                        "denial_reason": "privacy_policy_denied",
                        "error_code": exc.code,
                    }
                    gw_request = None
                else:
                    gw_request = AIGatewayRequest(
                        request_id=request_id,
                        workspace_id=ws.id,
                        project_id=project.id,
                        workflow_id=conv.workflow_id or "pre-workflow",
                        purpose=AIPurpose.OBJECTIVE_INTERPRETATION,
                        prompt_version=_PROMPT_VERSION,
                        system_instruction=(
                            "Respond concisely as a non-authoritative mock JSON object "
                            "{'reply': '...'}."
                        ),
                        context_items=(
                            AIContextItem(
                                label="user_message",
                                kind=PayloadKind.OBJECTIVE_METADATA,
                                classification=payload.classification,
                                content=clean_content,
                                trusted=False,
                                contains_pii_flag=payload.contains_pii_flag,
                            ),
                        ),
                        requested_max_output_tokens=min(512, self._model_config.max_output_tokens),
                        owner_user_id=user.user_id,
                        required_permission=Permission.PROJECT_WRITE,
                    )
                    envelope = build_framed_prompt(gw_request)
                    est_in_tokens = estimate_tokens(envelope.serialized_bytes)

                    try:
                        reservation = self._ledger.reserve_in_tx(
                            session,
                            workspace_id=ws.id,
                            project_id=project.id,
                            workflow_id=conv.workflow_id,
                            actor_user_id=user.user_id,
                            request_id=request_id,
                            idempotency_key=idem_key,
                            purpose=gw_request.purpose.value,
                            prompt_version=gw_request.prompt_version,
                            policy_version=self._privacy_policy.policy_version,
                            provider=self._model_config.provider,
                            model=self._model_config.model,
                            classification=payload.classification,
                            request_bytes=envelope.serialized_bytes,
                            estimated_input_tokens=est_in_tokens,
                            max_output_tokens=gw_request.requested_max_output_tokens,
                            input_cost_per_1k_tokens_usd=(
                                self._model_config.input_cost_per_1k_tokens_usd
                            ),
                            output_cost_per_1k_tokens_usd=(
                                self._model_config.output_cost_per_1k_tokens_usd
                            ),
                            timeout_seconds=self._model_config.timeout_seconds,
                            now_utc=now,
                        )
                    except AIBudgetExceededError as exc:
                        session.rollback()
                        denied_exc = exc
                        denied_to_record = {
                            "workspace_id": ws.id,
                            "project_id": project.id,
                            "workflow_id": conv.workflow_id,
                            "actor_user_id": user.user_id,
                            "request_id": request_id,
                            "idempotency_key": idem_key,
                            "purpose": gw_request.purpose.value,
                            "prompt_version": gw_request.prompt_version,
                            "policy_version": self._privacy_policy.policy_version,
                            "provider": self._model_config.provider,
                            "model": self._model_config.model,
                            "classification": payload.classification,
                            "outcome": "budget_exceeded",
                            "denial_reason": "budget_exceeded",
                            "error_code": exc.code,
                        }
                    else:
                        max_seq = int(
                            session.scalar(
                                select(
                                    func.coalesce(func.max(MessageModel.sequence_number), 0)
                                ).where(MessageModel.conversation_id == conv.id)
                            )
                            or 0
                        )
                        user_msg = MessageModel(
                            id=str(uuid4()),
                            conversation_id=conv.id,
                            workspace_id=ws.id,
                            project_id=project.id,
                            actor_user_id=user.user_id,
                            ai_usage_record_id=None,
                            role="user",
                            sequence_number=max_seq + 1,
                            content=clean_content,
                            classification=payload.classification.value,
                            contains_pii_flag=payload.contains_pii_flag,
                            trust_level="untrusted",
                            created_at=now,
                        )
                        session.add(user_msg)
                        conv.row_version += 1
                        conv.updated_at = now
                        _audit_conversation_tx(
                            session,
                            workspace_id=ws.id,
                            project_id=project.id,
                            workflow_id=conv.workflow_id,
                            actor_user_id=user.user_id,
                            event_type="conversation_message_recorded",
                            entity_type="message",
                            entity_id=user_msg.id,
                            summary="Recorded user message metadata.",
                            details={
                                "conversation_id": conv.id,
                                "role": "user",
                                "sequence_number": user_msg.sequence_number,
                                "classification": payload.classification.value,
                                "contains_pii_flag": payload.contains_pii_flag,
                            },
                            now_utc=now,
                        )
                        session.flush()
                        # Persist durable idempotency claim BEFORE releasing Tx 1 or invoking
                        # provider so concurrent/interrupted duplicates NEVER invoke twice.
                        session.add(
                            IdempotencyRecordModel(
                                id=str(uuid4()),
                                workspace_id=ws.id,
                                actor_user_id=user.user_id,
                                operation="submit_message",
                                target_id=conv.id,
                                idempotency_key=idem_key,
                                request_fingerprint=fingerprint,
                                response_status_code=202,
                                response_body_json=json.dumps(
                                    {
                                        "state": "in_progress",
                                        "usage_record_id": reservation.reservation_id,
                                        "user_message_id": user_msg.id,
                                    },
                                    sort_keys=True,
                                    separators=(",", ":"),
                                ),
                                created_at=now,
                                expires_at=now + _IDEM_TTL,
                            )
                        )
                        user_msg_resp = _to_message_response(user_msg)
                        conv_id = conv.id
                        ws_id = ws.id
                        proj_id = project.id
                        wf_id = conv.workflow_id

        if denied_to_record is not None and denied_exc is not None:
            self._ledger.record_denied_attempt(**denied_to_record)
            raise denied_exc

        if replayed_resp is not None:
            return replayed_resp, True

        if gw_request is None or reservation is None or user_msg_resp is None:
            raise RuntimeError("Missing reservation state after transaction.")

        # --- Phase 2: Invoke governed mock gateway OUTSIDE any DB write transaction ---
        validated_reply, outcome, error_code, actual_usage, duration_ms, slot_released = (
            self._gateway.invoke_with_external_reservation(
                user=user,
                request=gw_request,
                output_model=_MockReplyPayload,
                on_timeout_slot_release=lambda: self._ledger.release_slot(
                    reservation.reservation_id
                ),
            )
        )

        # --- Tx 2a: Durably reconcile usage & budget (NEVER lost if reply insert fails!) ---
        reconciled: ReconciliationResult = self._ledger.reconcile(
            reservation,
            outcome=outcome,
            actual_usage=actual_usage,
            duration_ms=duration_ms,
            error_code=error_code,
            retain_reservation_on_unknown=True,
            release_concurrency_slot=slot_released,
        )

        usage_read = MessageUsageRead(
            usage_record_id=reconciled.usage_record_id,
            outcome=reconciled.outcome,
            provider=self._model_config.provider,
            model=self._model_config.model,
            is_mock=True,
            input_tokens=reconciled.actual_input_tokens,
            output_tokens=reconciled.actual_output_tokens,
            reserved_usd=micro_to_usd_str(reservation.reserved_cost_usd_micro),
            actual_usd=micro_to_usd_str(reconciled.actual_cost_usd_micro),
            overrun_usd=micro_to_usd_str(reconciled.overrun_usd_micro),
            usage_estimated=reconciled.usage_estimated,
            slot_released=reconciled.slot_released,
            workspace_budget_status=reconciled.workspace_budget_status,
            project_budget_status=reconciled.project_budget_status,
        )

        # --- Tx 2b: Persist assistant reply (if any) + idempotency record independently ---
        assistant_resp: MessageResponse | None = None
        reply_error: str | None = None
        tx2_now = _utc_now()
        try:
            with immediate_write_session_scope(self._session_factory) as session:
                conv_row = session.scalar(
                    select(ConversationModel).where(
                        ConversationModel.id == conv_id,
                        ConversationModel.workspace_id == ws_id,
                        ConversationModel.project_id == proj_id,
                    )
                )
                if conv_row is None:
                    raise ResourceNotFoundError("Conversation not found during reply persistence.")

                if validated_reply is not None:
                    self._persist_assistant_message_tx(
                        session,
                        conv=conv_row,
                        usage_record_id=reconciled.usage_record_id,
                        reply_text=validated_reply.reply,
                        classification=payload.classification,
                        actor_user_id=user.user_id,
                        now_utc=tx2_now,
                    )
                    usage_row = session.get(AIUsageRecordModel, reconciled.usage_record_id)
                    assistant_row = session.scalar(
                        select(MessageModel).where(
                            MessageModel.conversation_id == conv_row.id,
                            MessageModel.ai_usage_record_id == reconciled.usage_record_id,
                        )
                    )
                    if assistant_row is not None:
                        assistant_resp = _to_message_response(assistant_row, usage_row)

                conv_resp = _to_conversation_response(conv_row)
                final_resp = MessageSubmissionResponse(
                    conversation=conv_resp,
                    user_message=user_msg_resp,
                    assistant_message=assistant_resp,
                    usage=usage_read,
                    reply_persistence_error=None,
                )
                idem_row = session.scalar(
                    select(IdempotencyRecordModel).where(
                        IdempotencyRecordModel.actor_user_id == user.user_id,
                        IdempotencyRecordModel.operation == "submit_message",
                        IdempotencyRecordModel.target_id == conv_id,
                        IdempotencyRecordModel.idempotency_key == idem_key,
                    )
                )
                if idem_row is not None:
                    idem_row.response_status_code = 201
                    idem_row.response_body_json = final_resp.model_dump_json()
                else:
                    session.add(
                        IdempotencyRecordModel(
                            id=str(uuid4()),
                            workspace_id=ws_id,
                            actor_user_id=user.user_id,
                            operation="submit_message",
                            target_id=conv_id,
                            idempotency_key=idem_key,
                            request_fingerprint=fingerprint,
                            response_status_code=201,
                            response_body_json=final_resp.model_dump_json(),
                            created_at=tx2_now,
                            expires_at=tx2_now + _IDEM_TTL,
                        )
                    )
                return final_resp, False
        except Exception as exc:
            # Usage accounting in Tx 2a is ALREADY durably committed and preserved!
            reply_error = f"Assistant reply could not be persisted ({type(exc).__name__})."
            session_read = self._session_factory()
            try:
                conv_row = session_read.get(ConversationModel, conv_id)
                conv_resp = (
                    _to_conversation_response(conv_row)
                    if conv_row is not None
                    else ConversationResponse(
                        id=conv_id,
                        workspace_id=ws_id,
                        project_id=proj_id,
                        workflow_id=wf_id,
                        created_by_user_id=user.user_id,
                        title="(unavailable)",
                        status="active",
                        row_version=payload.expected_row_version + 1,
                        created_at=now,
                        updated_at=tx2_now,
                    )
                )
            finally:
                session_read.close()
            return (
                MessageSubmissionResponse(
                    conversation=conv_resp,
                    user_message=user_msg_resp,
                    assistant_message=None,
                    usage=usage_read,
                    reply_persistence_error=reply_error,
                ),
                False,
            )

    def _persist_assistant_message_tx(
        self,
        session: Session,
        *,
        conv: ConversationModel,
        usage_record_id: str,
        reply_text: str,
        classification: DataClassification,
        actor_user_id: str,
        now_utc: datetime,
    ) -> MessageModel:
        max_seq = int(
            session.scalar(
                select(func.coalesce(func.max(MessageModel.sequence_number), 0)).where(
                    MessageModel.conversation_id == conv.id
                )
            )
            or 0
        )
        msg = MessageModel(
            id=str(uuid4()),
            conversation_id=conv.id,
            workspace_id=conv.workspace_id,
            project_id=conv.project_id,
            actor_user_id=None,
            ai_usage_record_id=usage_record_id,
            role="assistant",
            sequence_number=max_seq + 1,
            content=reply_text,
            classification=classification.value,
            contains_pii_flag=False,
            trust_level="untrusted",
            created_at=now_utc,
        )
        session.add(msg)
        conv.row_version += 1
        conv.updated_at = now_utc
        _audit_conversation_tx(
            session,
            workspace_id=conv.workspace_id,
            project_id=conv.project_id,
            workflow_id=conv.workflow_id,
            actor_user_id=actor_user_id,
            event_type="conversation_message_recorded",
            entity_type="message",
            entity_id=msg.id,
            summary="Recorded mock assistant reply metadata.",
            details={
                "conversation_id": conv.id,
                "role": "assistant",
                "sequence_number": msg.sequence_number,
                "is_mock": True,
                "trust_level": "untrusted",
                "ai_usage_record_id": usage_record_id,
            },
            now_utc=now_utc,
        )
        session.flush()
        return msg

    # --- Strictly read-only usage & budget endpoints (ZERO writes / ZERO lazy seeding!) ---

    def get_workspace_usage(
        self,
        user: AuthenticatedUser,
        *,
        workspace_id: str,
        period_key: str | None = None,
    ) -> UsageSummaryResponse:
        session = self._session_factory()
        try:
            ws = self._require_owned_workspace(session, user, workspace_id)
            stmt = select(AIUsageRecordModel).where(AIUsageRecordModel.workspace_id == ws.id)
            if period_key:
                stmt = stmt.where(AIUsageRecordModel.period_key == period_key)
            rows = list(session.scalars(stmt).all())
            return _build_usage_summary(
                scope_type="workspace", scope_id=ws.id, period_key=period_key, rows=rows
            )
        finally:
            session.close()

    def get_project_usage(
        self, user: AuthenticatedUser, *, project_id: str
    ) -> UsageSummaryResponse:
        session = self._session_factory()
        try:
            ws, project = self._require_owned_project(
                session, user, project_id, Permission.PROJECT_READ
            )
            rows = list(
                session.scalars(
                    select(AIUsageRecordModel).where(
                        AIUsageRecordModel.workspace_id == ws.id,
                        AIUsageRecordModel.project_id == project.id,
                    )
                ).all()
            )
            return _build_usage_summary(
                scope_type="project", scope_id=project.id, period_key=None, rows=rows
            )
        finally:
            session.close()

    def get_workflow_usage(
        self, user: AuthenticatedUser, *, workflow_id: str
    ) -> UsageSummaryResponse:
        session = self._session_factory()
        try:
            ws, project, workflow = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_READ
            )
            rows = list(
                session.scalars(
                    select(AIUsageRecordModel).where(
                        AIUsageRecordModel.workspace_id == ws.id,
                        AIUsageRecordModel.project_id == project.id,
                        AIUsageRecordModel.workflow_id == workflow.id,
                    )
                ).all()
            )
            return _build_usage_summary(
                scope_type="workflow", scope_id=workflow.id, period_key=None, rows=rows
            )
        finally:
            session.close()

    def list_workspace_budgets(
        self,
        user: AuthenticatedUser,
        *,
        workspace_id: str,
        limit: int = 50,
    ) -> BudgetListResponse:
        """Strictly read-only budget listing; NEVER lazily creates budget rows."""
        session = self._session_factory()
        try:
            ws = self._require_owned_workspace(session, user, workspace_id)
            rows = list(
                session.scalars(
                    select(BudgetModel)
                    .where(BudgetModel.workspace_id == ws.id)
                    .order_by(BudgetModel.created_at.desc(), BudgetModel.id.desc())
                    .limit(limit + 1)
                ).all()
            )
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            return BudgetListResponse(
                items=[_to_budget_response(r) for r in page_rows],
                cursor=page_rows[-1].id if has_more and page_rows else None,
                limit=limit,
                has_more=has_more,
            )
        finally:
            session.close()

    @staticmethod
    def default_configured_limits_summary(settings: Settings) -> dict[str, str]:
        return {
            "monthly_limit_usd": micro_to_usd_str(
                usd_to_micro_ceil(settings.ai_monthly_dev_budget_usd)
            ),
            "project_limit_usd": micro_to_usd_str(
                usd_to_micro_ceil(settings.ai_per_project_budget_usd)
            ),
        }
