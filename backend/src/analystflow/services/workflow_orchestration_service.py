"""Authoritative LangGraph workflow orchestration service (`Phase 5.3`).

Core architectural rules:
- The primary application database is the SOLE source of truth for permissions, approvals,
  budgets, jobs, and lifecycle state. Checkpoints are strictly continuation cursors.
- App DB commits FIRST inside short `BEGIN IMMEDIATE` transactions; isolated SQLite checkpoint
  updates happen AFTER commit. Resume always reloads authoritative DB state to reconcile
  stale checkpoints without duplicating side effects.
- G1 approval already atomically enqueues `execute_analytical_plan`; workflow resume OBSERVES
  that existing job and NEVER creates a duplicate.
- G2 approval alone NEVER executes a transformation; explicit G2 execution endpoint remains
  mandatory.
- Cancellation cancels queued jobs and fences running jobs without falsely claiming a running
  worker has terminated.
- Automated OS-level process-death detection and crash-restart rescheduling remain unimplemented
  and are explicitly disclosed.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from langgraph.types import Command
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from analystflow.ai.graph.checkpointer import (
    IsolatedSqliteCheckpointer,
    resolve_sqlite_checkpoint_path,
)
from analystflow.ai.graph.state import (
    GRAPH_SCHEMA_VERSION,
    TERMINAL_WORKFLOW_STATUSES,
    WorkflowGraphState,
    is_legal_transition,
)
from analystflow.ai.graph.workflow_graph import GraphCallbacks, build_workflow_graph
from analystflow.analytical.canonical_jcs import compute_request_fingerprint
from analystflow.core.config import Settings
from analystflow.core.errors import (
    AIBudgetExceededError,
    IdempotencyConflictError,
    ResourceNotFoundError,
    StaleApprovalError,
    StaleVersionConflictError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.domain.workflow_control import (
    JobCancelRequest,
    JobCancelResponse,
    WorkflowCancelRequest,
    WorkflowControlResponse,
    WorkflowEventListResponse,
    WorkflowEventResponse,
    WorkflowJobItemResponse,
    WorkflowJobListResponse,
    WorkflowPauseRequest,
    WorkflowProgressResponse,
    WorkflowResumeRequest,
    WorkflowRetryRequest,
    WorkflowStartRequest,
    WorkflowStepListResponse,
    WorkflowStepResponse,
)
from analystflow.infrastructure.database.session import immediate_write_session_scope
from analystflow.repositories.ai_models import BudgetModel
from analystflow.repositories.analytical_models import PlanVersionModel
from analystflow.repositories.preprocessing_models import (
    ApprovalDecisionModel,
    ApprovalInvalidationModel,
    ApprovalRequestModel,
    AuditEventModel,
    IdempotencyRecordModel,
    TransformationProposalModel,
    WorkflowModel,
    WorkflowStepModel,
)
from analystflow.repositories.profiling_models import JobModel
from analystflow.repositories.storage_models import DatasetVersionModel
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.services.authorization import require_authorized

_IDEM_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_IDEM_TTL = timedelta(hours=24)

_NON_RETRYABLE_ERROR_CODES: frozenset[str] = frozenset(
    {
        "STALE_APPROVAL",
        "APPROVAL_REQUIRED",
        "AI_PRIVACY_POLICY_DENIED",
        "AI_BUDGET_EXCEEDED",
        "CRITICAL_VALIDATION_FAILURE",
        "VALIDATION_ERROR",
        "POLICY_VIOLATION",
        "UNCERTAIN_SIDE_EFFECT",
        "REJECTED",
        "GRAPH_SCHEMA_MISMATCH",
    }
)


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


def _emit_audit_tx(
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


def _upsert_step_tx(
    session: Session,
    *,
    workflow: WorkflowModel,
    step_key: str,
    node_name: str,
    status: str,
    idempotency_key: str,
    now_utc: datetime,
    job_id: str | None = None,
    approval_request_id: str | None = None,
    error_code: str | None = None,
    error_detail: str | None = None,
) -> WorkflowStepModel:
    step = session.scalar(
        select(WorkflowStepModel).where(
            WorkflowStepModel.workflow_id == workflow.id,
            WorkflowStepModel.step_key == step_key,
        )
    )
    if step is None:
        max_seq = int(
            session.scalar(
                select(func.coalesce(func.max(WorkflowStepModel.sequence_number), 0)).where(
                    WorkflowStepModel.workflow_id == workflow.id
                )
            )
            or 0
        )
        step = WorkflowStepModel(
            id=str(uuid4()),
            workspace_id=workflow.workspace_id,
            project_id=workflow.project_id,
            workflow_id=workflow.id,
            step_key=step_key,
            node_name=node_name,
            sequence_number=max_seq + 1,
            status=status,
            job_id=job_id,
            approval_request_id=approval_request_id,
            attempt_count=1 if status in ("running", "succeeded", "failed", "interrupted") else 0,
            idempotency_key=idempotency_key,
            error_code=error_code,
            error_detail=(error_detail[:500] if error_detail else None),
            started_at=now_utc if status in ("running", "succeeded", "interrupted") else None,
            completed_at=now_utc
            if status in ("succeeded", "failed", "cancelled", "skipped")
            else None,
            created_at=now_utc,
            updated_at=now_utc,
        )
        session.add(step)
    else:
        step.status = status
        step.updated_at = now_utc
        if job_id is not None:
            step.job_id = job_id
        if approval_request_id is not None:
            step.approval_request_id = approval_request_id
        if error_code is not None:
            step.error_code = error_code
        if error_detail is not None:
            step.error_detail = error_detail[:500]
        if status in ("running", "succeeded", "failed", "interrupted"):
            step.attempt_count += 1
        if status in ("succeeded", "failed", "cancelled", "skipped"):
            step.completed_at = now_utc
    session.flush()
    return step


def _to_control_response(
    wf: WorkflowModel,
    *,
    active_job_id: str | None = None,
    running_jobs_remaining: int = 0,
    note: str | None = None,
) -> WorkflowControlResponse:
    return WorkflowControlResponse(
        id=wf.id,
        workspace_id=wf.workspace_id,
        project_id=wf.project_id,
        created_by_user_id=wf.created_by_user_id,
        status=wf.status,  # type: ignore[arg-type]
        stage=wf.stage,  # type: ignore[arg-type]
        thread_id=wf.thread_id,
        lineage_id=wf.lineage_id,
        graph_schema_version=wf.graph_schema_version,
        retry_count=wf.retry_count,
        max_retries=wf.max_retries,
        pause_reason=wf.pause_reason,
        last_error_code=wf.last_error_code,
        cancel_requested_at=wf.cancel_requested_at,
        row_version=wf.row_version,
        active_job_id=active_job_id,
        running_jobs_remaining=running_jobs_remaining,
        note=note,
        created_at=wf.created_at,
        updated_at=wf.updated_at,
    )


def _assert_transition(current: str, target: str) -> None:
    if not is_legal_transition(current, target):
        raise WorkflowStateConflictError(
            f"Illegal workflow transition from '{current}' to '{target}'."
        )


def _has_blocked_budget(session: Session, *, workspace_id: str, project_id: str) -> bool:
    blocked = session.scalar(
        select(BudgetModel.id).where(
            BudgetModel.workspace_id == workspace_id,
            BudgetModel.status.in_(("exhausted", "suspended")),
            (BudgetModel.project_id.is_(None)) | (BudgetModel.project_id == project_id),
        )
    )
    return blocked is not None


class WorkflowOrchestrationService:
    """Deterministic LangGraph workflow lifecycle service backed by authoritative DB state."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        checkpoint_db_path: str | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        resolved_path = resolve_sqlite_checkpoint_path(
            checkpoint_db_path or settings.checkpoint_database_url.get_secret_value()
        )
        self._checkpointer = IsolatedSqliteCheckpointer(resolved_path)

    @property
    def checkpointer(self) -> IsolatedSqliteCheckpointer:
        return self._checkpointer

    def close(self) -> None:
        """Close isolated SQLite checkpoint connection cleanly."""
        self._checkpointer.close()

    def _require_owned_workflow(
        self, session: Session, user: AuthenticatedUser, workflow_id: str, permission: str
    ) -> tuple[WorkspaceModel, ProjectModel, WorkflowModel]:
        wf = session.get(WorkflowModel, workflow_id)
        if wf is None:
            raise ResourceNotFoundError("Workflow not found.")
        project = session.scalar(
            select(ProjectModel).where(
                ProjectModel.id == wf.project_id,
                ProjectModel.workspace_id == wf.workspace_id,
                ProjectModel.status != "deleted",
            )
        )
        if project is None:
            raise ResourceNotFoundError("Workflow not found.")
        ws = session.get(WorkspaceModel, wf.workspace_id)
        if ws is None or ws.owner_user_id != user.user_id or ws.id != user.configured_workspace_id:
            raise ResourceNotFoundError("Workflow not found.")
        require_authorized(
            user,
            permission,
            ownership=ResourceOwnershipContext(
                owner_user_id=ws.owner_user_id,
                workspace_id=ws.id,
                require_workspace_match=True,
            ),
        )
        return ws, project, wf

    def _run_graph_checkpoint(
        self,
        *,
        thread_id: str,
        initial_state: WorkflowGraphState,
        resume_payload: dict[str, Any] | None = None,
        callbacks: GraphCallbacks,
    ) -> dict[str, Any]:
        """Advance isolated SQLite checkpoint AFTER authoritative app DB commit."""
        saver = self._checkpointer.ensure_initialized()
        graph = build_workflow_graph(checkpointer=saver, callbacks=callbacks)
        config: dict[str, Any] = {"configurable": {"thread_id": thread_id}}
        with self._checkpointer.lock:
            existing_snap = graph.get_state(config)
            if resume_payload is not None and existing_snap.next:
                result = graph.invoke(Command(resume=resume_payload), config=config)
            else:
                result = graph.invoke(initial_state, config=config)
        return dict(result) if isinstance(result, dict) else {}

    def _build_noop_callbacks(self, *, next_action: str, status: str) -> GraphCallbacks:
        """Pure state-recording callbacks (no uncommitted DB side effects inside graph)."""

        def _validate(_state: WorkflowGraphState) -> dict[str, Any]:
            return {"next_action": next_action, "status": status}

        def _verify(_state: WorkflowGraphState, _resume: Any) -> dict[str, Any]:
            return {"next_action": next_action, "status": status}

        def _observe(_state: WorkflowGraphState) -> dict[str, Any]:
            return {"next_action": "finalize", "status": status}

        def _terminal(_state: WorkflowGraphState) -> dict[str, Any]:
            return {"status": status}

        return GraphCallbacks(
            validate_context=_validate,
            verify_decision=_verify,
            observe_or_dispatch=_observe,
            record_pause=_terminal,
            record_failure=_terminal,
            record_cancel=_terminal,
            record_finalize=_terminal,
        )

    def _record_idempotency_tx(
        self,
        session: Session,
        *,
        workspace_id: str,
        actor_user_id: str,
        operation: str,
        target_id: str,
        idempotency_key: str,
        fingerprint: str,
        status_code: int,
        response: WorkflowControlResponse | JobCancelResponse,
        now_utc: datetime,
    ) -> None:
        session.add(
            IdempotencyRecordModel(
                id=str(uuid4()),
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                operation=operation,
                target_id=target_id,
                idempotency_key=idempotency_key,
                request_fingerprint=fingerprint,
                response_status_code=status_code,
                response_body_json=response.model_dump_json(),
                created_at=now_utc,
                expires_at=now_utc + _IDEM_TTL,
            )
        )

    def start_workflow(
        self,
        user: AuthenticatedUser,
        *,
        workflow_id: str,
        payload: WorkflowStartRequest,
        idempotency_key: str | None,
    ) -> tuple[WorkflowControlResponse, bool]:
        """Start a workflow durably (`202`), committing app DB before LangGraph checkpoint."""
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(payload.model_dump(mode="json"))
        now = _utc_now()
        graph_state: WorkflowGraphState | None = None
        next_action = "finalize"
        target_status = "queued"

        with immediate_write_session_scope(self._session_factory) as session:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_WRITE
            )
            replayed = _check_idempotency_tx(
                session,
                actor_user_id=user.user_id,
                operation="start_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                return WorkflowControlResponse.model_validate_json(
                    replayed.response_body_json
                ), True

            if wf.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Workflow row_version mismatch; reload latest workflow state."
                )
            _assert_transition(wf.status, "queued")

            # Verify referenced IDs belong strictly to the same tenant/project.
            if payload.dataset_version_id is not None:
                dv = session.scalar(
                    select(DatasetVersionModel).where(
                        DatasetVersionModel.id == payload.dataset_version_id,
                        DatasetVersionModel.workspace_id == ws.id,
                        DatasetVersionModel.project_id == project.id,
                    )
                )
                if dv is None:
                    raise ResourceNotFoundError("Dataset version not found in project scope.")
            if payload.plan_version_id is not None:
                pv = session.scalar(
                    select(PlanVersionModel).where(
                        PlanVersionModel.id == payload.plan_version_id,
                        PlanVersionModel.workspace_id == ws.id,
                        PlanVersionModel.project_id == project.id,
                    )
                )
                if pv is None:
                    raise ResourceNotFoundError("Plan version not found in project scope.")
            if payload.transformation_proposal_id is not None:
                tp = session.scalar(
                    select(TransformationProposalModel).where(
                        TransformationProposalModel.id == payload.transformation_proposal_id,
                        TransformationProposalModel.workspace_id == ws.id,
                        TransformationProposalModel.project_id == project.id,
                    )
                )
                if tp is None:
                    raise ResourceNotFoundError(
                        "Transformation proposal not found in project scope."
                    )

            # Server-derived tenant-bound identifiers (never client-supplied).
            if wf.thread_id is None:
                wf.thread_id = str(uuid4())
            if wf.lineage_id is None:
                wf.lineage_id = str(uuid4())
            wf.graph_schema_version = GRAPH_SCHEMA_VERSION
            wf.status = "queued"
            wf.pause_reason = None
            wf.last_error_code = None
            wf.row_version += 1
            wf.updated_at = now

            _upsert_step_tx(
                session,
                workflow=wf,
                step_key="initialize_workflow",
                node_name="initialize_workflow",
                status="succeeded",
                idempotency_key=f"{idem_key}:init",
                now_utc=now,
            )

            # Deterministic budget pause check.
            if _has_blocked_budget(session, workspace_id=ws.id, project_id=project.id):
                wf.status = "paused"
                wf.pause_reason = "AI_BUDGET_EXCEEDED"
                wf.last_error_code = "AI_BUDGET_EXCEEDED"
                target_status = "paused"
                next_action = "pause"
                note: str | None = (
                    "Workflow paused safely because AI budget is exhausted/suspended."
                )
                _upsert_step_tx(
                    session,
                    workflow=wf,
                    step_key="budget_check",
                    node_name="pause_for_budget",
                    status="interrupted",
                    idempotency_key=f"{idem_key}:budget",
                    now_utc=now,
                    error_code="AI_BUDGET_EXCEEDED",
                )
                pending_req = None
            else:
                pending_req = session.scalar(
                    select(ApprovalRequestModel)
                    .where(
                        ApprovalRequestModel.workspace_id == ws.id,
                        ApprovalRequestModel.project_id == project.id,
                        ApprovalRequestModel.workflow_id == wf.id,
                        ApprovalRequestModel.status == "pending",
                    )
                    .order_by(ApprovalRequestModel.created_at.desc())
                )
                if pending_req is not None:
                    wf.status = "awaiting_approval"
                    target_status = "awaiting_approval"
                    next_action = "interrupt"
                    note = (
                        f"Paused at mandatory Gate {pending_req.gate} interrupt; "
                        "explicit human approval required."
                    )
                    _upsert_step_tx(
                        session,
                        workflow=wf,
                        step_key=f"gate_{pending_req.gate.lower()}_{pending_req.id[:8]}",
                        node_name="await_gate_interrupt",
                        status="interrupted",
                        idempotency_key=f"{idem_key}:gate",
                        now_utc=now,
                        approval_request_id=pending_req.id,
                    )
                else:
                    target_status = "queued"
                    next_action = "dispatch"
                    note = (
                        "Workflow queued deterministically; no separate OS worker daemon "
                        "or automatic crash-restart rescheduler is active in local mode."
                    )
                    _upsert_step_tx(
                        session,
                        workflow=wf,
                        step_key="validate_context",
                        node_name="validate_project_context",
                        status="succeeded",
                        idempotency_key=f"{idem_key}:validate",
                        now_utc=now,
                    )

            existing_job = session.scalar(
                select(JobModel)
                .where(
                    JobModel.workspace_id == ws.id,
                    JobModel.project_id == project.id,
                    JobModel.workflow_id == wf.id,
                    JobModel.status.in_(("queued", "running")),
                )
                .order_by(JobModel.created_at.desc())
            )
            running_count = int(
                session.scalar(
                    select(func.count(JobModel.id)).where(
                        JobModel.workspace_id == ws.id,
                        JobModel.project_id == project.id,
                        JobModel.workflow_id == wf.id,
                        JobModel.status == "running",
                    )
                )
                or 0
            )
            response = _to_control_response(
                wf,
                active_job_id=existing_job.id if existing_job is not None else None,
                running_jobs_remaining=running_count,
                note=note,
            )
            self._record_idempotency_tx(
                session,
                workspace_id=ws.id,
                actor_user_id=user.user_id,
                operation="start_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=202,
                response=response,
                now_utc=now,
            )
            _emit_audit_tx(
                session,
                workspace_id=ws.id,
                project_id=project.id,
                workflow_id=wf.id,
                actor_user_id=user.user_id,
                event_type="workflow_started",
                entity_type="workflow",
                entity_id=wf.id,
                summary=f"Workflow started (status='{wf.status}').",
                details={
                    "status": wf.status,
                    "stage": wf.stage,
                    "graph_schema_version": wf.graph_schema_version,
                    "pending_approval_request_id": (
                        pending_req.id if pending_req is not None else None
                    ),
                },
                now_utc=now,
            )
            graph_state = WorkflowGraphState(
                graph_schema_version=GRAPH_SCHEMA_VERSION,
                workflow_id=wf.id,
                workspace_id=ws.id,
                project_id=project.id,
                lineage_id=wf.lineage_id,
                thread_id=wf.thread_id,
                stage=wf.stage,
                status=wf.status,
                dataset_version_id=payload.dataset_version_id,
                plan_version_id=payload.plan_version_id,
                transformation_proposal_id=payload.transformation_proposal_id,
                pending_approval_request_id=pending_req.id if pending_req is not None else None,
                expected_canonical_hash=(
                    pending_req.canonical_hash if pending_req is not None else None
                ),
                gate_target_type=pending_req.target_type if pending_req is not None else None,
                active_job_id=existing_job.id if existing_job is not None else None,
                retry_count=wf.retry_count,
                max_retries=wf.max_retries,
                pause_reason=wf.pause_reason,
                last_error_code=wf.last_error_code,
                cancel_requested=False,
                next_action=next_action,
            )

        # Checkpoint update happens strictly AFTER authoritative app DB commit!
        if graph_state is not None:
            cp_thread_id = graph_state.get("thread_id")
            if cp_thread_id is not None:
                self._run_graph_checkpoint(
                    thread_id=cp_thread_id,
                    initial_state=graph_state,
                    callbacks=self._build_noop_callbacks(
                        next_action=next_action, status=target_status
                    ),
                )
        return response, False

    def pause_workflow(
        self,
        user: AuthenticatedUser,
        *,
        workflow_id: str,
        payload: WorkflowPauseRequest,
        idempotency_key: str | None,
    ) -> tuple[WorkflowControlResponse, bool]:
        """Safely pause a queued or running workflow, preserving checkpoint cursor."""
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(payload.model_dump(mode="json"))
        now = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_WRITE
            )
            replayed = _check_idempotency_tx(
                session,
                actor_user_id=user.user_id,
                operation="pause_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                return WorkflowControlResponse.model_validate_json(
                    replayed.response_body_json
                ), True

            if wf.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Workflow row_version mismatch; reload latest workflow state."
                )
            _assert_transition(wf.status, "paused")
            wf.status = "paused"
            wf.pause_reason = payload.reason.strip()
            wf.row_version += 1
            wf.updated_at = now
            response = _to_control_response(
                wf, note="Workflow paused safely; checkpoint cursor preserved."
            )
            self._record_idempotency_tx(
                session,
                workspace_id=ws.id,
                actor_user_id=user.user_id,
                operation="pause_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=200,
                response=response,
                now_utc=now,
            )
            _emit_audit_tx(
                session,
                workspace_id=ws.id,
                project_id=project.id,
                workflow_id=wf.id,
                actor_user_id=user.user_id,
                event_type="workflow_paused",
                entity_type="workflow",
                entity_id=wf.id,
                summary="Workflow paused safely.",
                details={"reason": wf.pause_reason},
                now_utc=now,
            )
            return response, False

    def resume_workflow(
        self,
        user: AuthenticatedUser,
        *,
        workflow_id: str,
        payload: WorkflowResumeRequest,
        idempotency_key: str | None,
    ) -> tuple[WorkflowControlResponse, bool]:
        """Resume an interrupted/paused workflow after revalidating authoritative DB state.

        - Never trusts a bare boolean; reloads exact `approval_decision_id`, `canonical_hash`,
          and checks `approval_invalidations`.
        - G1 approval: OBSERVES existing atomically enqueued `execute_analytical_plan` job
          (NEVER enqueues a duplicate).
        - G2 approval: advances to await explicit G2 execution endpoint (NEVER auto-executes).
        """
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(payload.model_dump(mode="json"))
        now = _utc_now()
        graph_state: WorkflowGraphState | None = None
        resume_payload: dict[str, Any] | None = None
        next_action = "finalize"
        target_status = "queued"

        with immediate_write_session_scope(self._session_factory) as session:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_WRITE
            )
            replayed = _check_idempotency_tx(
                session,
                actor_user_id=user.user_id,
                operation="resume_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                return WorkflowControlResponse.model_validate_json(
                    replayed.response_body_json
                ), True

            if wf.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Workflow row_version mismatch; reload latest workflow state."
                )
            if wf.status in TERMINAL_WORKFLOW_STATUSES or wf.status == "cancelling":
                raise WorkflowStateConflictError(f"Cannot resume workflow in '{wf.status}' state.")
            if (
                wf.graph_schema_version is not None
                and wf.graph_schema_version != GRAPH_SCHEMA_VERSION
            ):
                raise WorkflowStateConflictError(
                    f"Incompatible workflow graph_schema_version '{wf.graph_schema_version}'."
                )
            if _has_blocked_budget(session, workspace_id=ws.id, project_id=project.id):
                # Do not mutate `wf` inside the rolling-back transaction; fail closed cleanly.
                raise AIBudgetExceededError(
                    "Cannot resume workflow while AI budget is exhausted or suspended."
                )

            _assert_transition(wf.status, "queued")

            observed_job_id: str | None = None
            note = "Workflow resumed from authoritative database state."
            gate_req: ApprovalRequestModel | None = None
            decision_row: ApprovalDecisionModel | None = None

            if payload.approval_decision_id is not None:
                decision_row = session.scalar(
                    select(ApprovalDecisionModel).where(
                        ApprovalDecisionModel.id == payload.approval_decision_id,
                        ApprovalDecisionModel.workspace_id == ws.id,
                        ApprovalDecisionModel.project_id == project.id,
                    )
                )
                if decision_row is None:
                    raise ResourceNotFoundError("Approval decision not found in project scope.")
                gate_req = session.scalar(
                    select(ApprovalRequestModel).where(
                        ApprovalRequestModel.id == decision_row.approval_request_id,
                        ApprovalRequestModel.workspace_id == ws.id,
                        ApprovalRequestModel.project_id == project.id,
                        ApprovalRequestModel.workflow_id == wf.id,
                    )
                )
                if gate_req is None:
                    raise ResourceNotFoundError("Linked approval request not found for workflow.")
                invalidation_exists = session.scalar(
                    select(ApprovalInvalidationModel.id).where(
                        ApprovalInvalidationModel.approval_request_id == gate_req.id
                    )
                )
                if gate_req.status == "invalidated" or invalidation_exists is not None:
                    raise StaleApprovalError(
                        "Approval was invalidated during suspension; fresh review is required."
                    )
                if decision_row.decision != "approve" or gate_req.status != "approved":
                    raise WorkflowStateConflictError(
                        "Workflow cannot resume execution from a non-approved gate decision."
                    )
                if (
                    payload.expected_canonical_hash is not None
                    and payload.expected_canonical_hash != decision_row.canonical_hash
                ):
                    raise StaleApprovalError("Canonical hash mismatch on approval decision.")
                if decision_row.canonical_hash != gate_req.canonical_hash:
                    raise StaleApprovalError(
                        "Approval decision hash does not match approval request."
                    )

                if gate_req.gate == "G1":
                    # G1 approval ALREADY atomically enqueued `execute_analytical_plan` —
                    # strictly observe it and NEVER enqueue a duplicate!
                    g1_job = session.scalar(
                        select(JobModel)
                        .where(
                            JobModel.workspace_id == ws.id,
                            JobModel.project_id == project.id,
                            JobModel.workflow_id == wf.id,
                            JobModel.job_type == "execute_analytical_plan",
                        )
                        .order_by(JobModel.created_at.desc(), JobModel.id.desc())
                    )
                    observed_job_id = g1_job.id if g1_job is not None else None
                    next_action = "dispatch"
                    note = (
                        "Observed existing G1-enqueued analytical execution job without "
                        "creating a duplicate."
                    )
                    _upsert_step_tx(
                        session,
                        workflow=wf,
                        step_key=f"gate_g1_{gate_req.id[:8]}",
                        node_name="verify_human_decision",
                        status="succeeded",
                        idempotency_key=f"{idem_key}:g1_verify",
                        now_utc=now,
                        job_id=observed_job_id,
                        approval_request_id=gate_req.id,
                    )
                elif gate_req.gate == "G2":
                    # G2 approval alone does NOT auto-execute transformations!
                    next_action = "finalize"
                    note = (
                        "G2 approval verified; explicit POST /transformations/{id}/executions "
                        "action is still required to execute transformation."
                    )
                    _upsert_step_tx(
                        session,
                        workflow=wf,
                        step_key=f"gate_g2_{gate_req.id[:8]}",
                        node_name="verify_human_decision",
                        status="succeeded",
                        idempotency_key=f"{idem_key}:g2_verify",
                        now_utc=now,
                        approval_request_id=gate_req.id,
                    )
                resume_payload = {
                    "approval_decision_id": decision_row.id,
                    "canonical_hash": decision_row.canonical_hash,
                }
            elif wf.status == "awaiting_approval":
                raise StaleApprovalError(
                    "Resuming from 'awaiting_approval' requires an authoritative "
                    "approval_decision_id."
                )

            if wf.thread_id is None:
                wf.thread_id = str(uuid4())
            if wf.lineage_id is None:
                wf.lineage_id = str(uuid4())
            wf.graph_schema_version = GRAPH_SCHEMA_VERSION
            wf.status = "queued"
            wf.pause_reason = None
            wf.row_version += 1
            wf.updated_at = now
            target_status = wf.status

            running_count = int(
                session.scalar(
                    select(func.count(JobModel.id)).where(
                        JobModel.workspace_id == ws.id,
                        JobModel.project_id == project.id,
                        JobModel.workflow_id == wf.id,
                        JobModel.status == "running",
                    )
                )
                or 0
            )
            response = _to_control_response(
                wf,
                active_job_id=observed_job_id,
                running_jobs_remaining=running_count,
                note=note,
            )
            self._record_idempotency_tx(
                session,
                workspace_id=ws.id,
                actor_user_id=user.user_id,
                operation="resume_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=200,
                response=response,
                now_utc=now,
            )
            _emit_audit_tx(
                session,
                workspace_id=ws.id,
                project_id=project.id,
                workflow_id=wf.id,
                actor_user_id=user.user_id,
                event_type="workflow_resumed",
                entity_type="workflow",
                entity_id=wf.id,
                summary="Workflow resumed after authoritative state revalidation.",
                details={
                    "approval_decision_id": (decision_row.id if decision_row is not None else None),
                    "observed_job_id": observed_job_id,
                    "gate": gate_req.gate if gate_req is not None else None,
                },
                now_utc=now,
            )
            graph_state = WorkflowGraphState(
                graph_schema_version=GRAPH_SCHEMA_VERSION,
                workflow_id=wf.id,
                workspace_id=ws.id,
                project_id=project.id,
                lineage_id=wf.lineage_id,
                thread_id=wf.thread_id,
                stage=wf.stage,
                status=wf.status,
                last_approval_decision_id=(decision_row.id if decision_row is not None else None),
                expected_canonical_hash=(
                    decision_row.canonical_hash if decision_row is not None else None
                ),
                active_job_id=observed_job_id,
                retry_count=wf.retry_count,
                max_retries=wf.max_retries,
                cancel_requested=False,
                next_action=next_action,
            )

        if graph_state is not None:
            cp_thread_id = graph_state.get("thread_id")
            if cp_thread_id is not None:
                self._run_graph_checkpoint(
                    thread_id=cp_thread_id,
                    initial_state=graph_state,
                    resume_payload=resume_payload,
                    callbacks=self._build_noop_callbacks(
                        next_action=next_action, status=target_status
                    ),
                )
        return response, False

    def cancel_workflow(
        self,
        user: AuthenticatedUser,
        *,
        workflow_id: str,
        payload: WorkflowCancelRequest,
        idempotency_key: str | None,
    ) -> tuple[WorkflowControlResponse, bool]:
        """Cancel queued jobs, fence running jobs, and avoid fabricating running termination."""
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(payload.model_dump(mode="json"))
        now = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_WRITE
            )
            replayed = _check_idempotency_tx(
                session,
                actor_user_id=user.user_id,
                operation="cancel_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                return WorkflowControlResponse.model_validate_json(
                    replayed.response_body_json
                ), True

            if wf.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Workflow row_version mismatch; reload latest workflow state."
                )
            if wf.status in TERMINAL_WORKFLOW_STATUSES:
                raise WorkflowStateConflictError(
                    f"Cannot cancel workflow already in terminal state '{wf.status}'."
                )
            _assert_transition(wf.status, "cancelling")

            wf.cancel_requested_at = now
            wf.status = "cancelling"
            wf.pause_reason = payload.reason.strip()
            wf.row_version += 1
            wf.updated_at = now

            # Cancel pending approvals for this workflow.
            for req in session.scalars(
                select(ApprovalRequestModel).where(
                    ApprovalRequestModel.workspace_id == ws.id,
                    ApprovalRequestModel.project_id == project.id,
                    ApprovalRequestModel.workflow_id == wf.id,
                    ApprovalRequestModel.status == "pending",
                )
            ).all():
                req.status = "cancelled"
                req.row_version += 1
                req.updated_at = now

            # Cancel queued jobs immediately and increment fencing_token on both queued & running.
            queued_cancelled = 0
            running_remaining = 0
            for job in session.scalars(
                select(JobModel).where(
                    JobModel.workspace_id == ws.id,
                    JobModel.project_id == project.id,
                    JobModel.workflow_id == wf.id,
                    JobModel.status.in_(("queued", "running")),
                )
            ).all():
                job.fencing_token += 1
                job.row_version += 1
                job.updated_at = now
                if job.status == "queued":
                    job.status = "cancelled"
                    job.completed_at = now
                    queued_cancelled += 1
                else:
                    running_remaining += 1

            # Only transition to terminal `cancelled` when ZERO running jobs remain!
            if running_remaining == 0:
                wf.status = "cancelled"
                note = f"Workflow cancelled; {queued_cancelled} queued job(s) cancelled."
            else:
                note = (
                    f"Workflow in 'cancelling': {queued_cancelled} queued job(s) cancelled and "
                    f"{running_remaining} running job(s) fenced; termination is not yet confirmed."
                )

            _upsert_step_tx(
                session,
                workflow=wf,
                step_key="cancellation",
                node_name="handle_cancellation",
                status="cancelled" if running_remaining == 0 else "running",
                idempotency_key=f"{idem_key}:cancel",
                now_utc=now,
            )

            response = _to_control_response(wf, running_jobs_remaining=running_remaining, note=note)
            self._record_idempotency_tx(
                session,
                workspace_id=ws.id,
                actor_user_id=user.user_id,
                operation="cancel_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=200,
                response=response,
                now_utc=now,
            )
            _emit_audit_tx(
                session,
                workspace_id=ws.id,
                project_id=project.id,
                workflow_id=wf.id,
                actor_user_id=user.user_id,
                event_type="workflow_cancelled"
                if running_remaining == 0
                else "workflow_cancelling",
                entity_type="workflow",
                entity_id=wf.id,
                summary=note,
                details={
                    "reason": wf.pause_reason,
                    "queued_jobs_cancelled": queued_cancelled,
                    "running_jobs_fenced": running_remaining,
                },
                now_utc=now,
            )
            return response, False

    def retry_workflow(
        self,
        user: AuthenticatedUser,
        *,
        workflow_id: str,
        payload: WorkflowRetryRequest,
        idempotency_key: str | None,
    ) -> tuple[WorkflowControlResponse, bool]:
        """Bounded retry (`failed -> queued`) strictly within max_retries=2."""
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(payload.model_dump(mode="json"))
        now = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_WRITE
            )
            replayed = _check_idempotency_tx(
                session,
                actor_user_id=user.user_id,
                operation="retry_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                return WorkflowControlResponse.model_validate_json(
                    replayed.response_body_json
                ), True

            if wf.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Workflow row_version mismatch; reload latest workflow state."
                )
            if wf.status != "failed":
                raise WorkflowStateConflictError(
                    f"Only 'failed' workflows may be retried (current status: '{wf.status}')."
                )
            if wf.last_error_code in _NON_RETRYABLE_ERROR_CODES:
                raise WorkflowStateConflictError(
                    f"Error '{wf.last_error_code}' is non-retryable by governance policy."
                )
            if wf.retry_count >= wf.max_retries:
                raise WorkflowStateConflictError(
                    f"Retry limit reached ({wf.retry_count}/{wf.max_retries})."
                )
            if _has_blocked_budget(session, workspace_id=ws.id, project_id=project.id):
                raise AIBudgetExceededError(
                    "Cannot retry workflow while AI budget is exhausted or suspended."
                )

            wf.retry_count += 1
            wf.status = "queued"
            wf.last_error_code = None
            wf.pause_reason = None
            wf.row_version += 1
            wf.updated_at = now

            _upsert_step_tx(
                session,
                workflow=wf,
                step_key=f"retry_{wf.retry_count}",
                node_name="handle_recoverable_failure",
                status="queued",
                idempotency_key=f"{idem_key}:retry",
                now_utc=now,
            )

            response = _to_control_response(
                wf, note=f"Retry {wf.retry_count}/{wf.max_retries} queued deterministically."
            )
            self._record_idempotency_tx(
                session,
                workspace_id=ws.id,
                actor_user_id=user.user_id,
                operation="retry_workflow",
                target_id=wf.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=202,
                response=response,
                now_utc=now,
            )
            _emit_audit_tx(
                session,
                workspace_id=ws.id,
                project_id=project.id,
                workflow_id=wf.id,
                actor_user_id=user.user_id,
                event_type="workflow_retried",
                entity_type="workflow",
                entity_id=wf.id,
                summary=f"Workflow retry {wf.retry_count}/{wf.max_retries} queued.",
                details={"retry_count": wf.retry_count, "max_retries": wf.max_retries},
                now_utc=now,
            )
            return response, False

    def cancel_job(
        self,
        user: AuthenticatedUser,
        *,
        job_id: str,
        payload: JobCancelRequest,
        idempotency_key: str | None,
    ) -> tuple[JobCancelResponse, bool]:
        """Cancel a queued job or fence a running job without fabricating termination."""
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(payload.model_dump(mode="json"))
        now = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            job = session.get(JobModel, job_id)
            if job is None:
                raise ResourceNotFoundError("Job not found.")
            if job.project_id is not None:
                project = session.scalar(
                    select(ProjectModel).where(
                        ProjectModel.id == job.project_id,
                        ProjectModel.workspace_id == job.workspace_id,
                        ProjectModel.status != "deleted",
                    )
                )
                if project is None:
                    raise ResourceNotFoundError("Job not found.")
            ws = session.get(WorkspaceModel, job.workspace_id)
            if (
                ws is None
                or ws.owner_user_id != user.user_id
                or ws.id != user.configured_workspace_id
            ):
                raise ResourceNotFoundError("Job not found.")
            require_authorized(
                user,
                Permission.JOB_WRITE,
                ownership=ResourceOwnershipContext(
                    owner_user_id=ws.owner_user_id,
                    workspace_id=ws.id,
                    require_workspace_match=True,
                ),
            )
            replayed = _check_idempotency_tx(
                session,
                actor_user_id=user.user_id,
                operation="cancel_job",
                target_id=job.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                return JobCancelResponse.model_validate_json(replayed.response_body_json), True

            if job.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Job row_version mismatch; reload latest job state."
                )
            if job.status in ("succeeded", "failed", "cancelled"):
                raise WorkflowStateConflictError(
                    f"Cannot cancel job already in terminal state '{job.status}'."
                )

            job.fencing_token += 1
            job.row_version += 1
            job.updated_at = now

            if job.status == "queued":
                job.status = "cancelled"
                job.completed_at = now
                terminated = True
                detail = "Queued job cancelled and fenced against late claims."
                event_type = "job_cancelled"
            else:
                terminated = False
                detail = (
                    "Running job fencing_token incremented to block publication; "
                    "worker termination is not yet confirmed."
                )
                event_type = "job_cancel_requested"

            response = JobCancelResponse(
                job_id=job.id,
                workflow_id=job.workflow_id,
                status=job.status,
                fencing_token=job.fencing_token,
                row_version=job.row_version,
                termination_confirmed=terminated,
                detail=detail,
            )
            self._record_idempotency_tx(
                session,
                workspace_id=ws.id,
                actor_user_id=user.user_id,
                operation="cancel_job",
                target_id=job.id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=200,
                response=response,
                now_utc=now,
            )
            _emit_audit_tx(
                session,
                workspace_id=ws.id,
                project_id=job.project_id,
                workflow_id=job.workflow_id,
                actor_user_id=user.user_id,
                event_type=event_type,
                entity_type="job",
                entity_id=job.id,
                summary=detail,
                details={
                    "reason": payload.reason.strip(),
                    "fencing_token": job.fencing_token,
                    "termination_confirmed": terminated,
                },
                now_utc=now,
            )
            return response, False

    # --- Strictly read-only monitoring endpoints ---

    def list_workflow_steps(
        self,
        user: AuthenticatedUser,
        *,
        workflow_id: str,
        cursor: str | None = None,
        limit: int = 50,
    ) -> WorkflowStepListResponse:
        session = self._session_factory()
        try:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_READ
            )
            stmt = select(WorkflowStepModel).where(
                WorkflowStepModel.workspace_id == ws.id,
                WorkflowStepModel.project_id == project.id,
                WorkflowStepModel.workflow_id == wf.id,
            )
            if cursor is not None:
                try:
                    after_seq = int(cursor)
                except ValueError as exc:
                    raise ValidationAppError("Invalid step cursor.") from exc
                stmt = stmt.where(WorkflowStepModel.sequence_number > after_seq)
            rows = list(
                session.scalars(
                    stmt.order_by(WorkflowStepModel.sequence_number.asc()).limit(limit + 1)
                ).all()
            )
            has_more = len(rows) > limit
            page = rows[:limit]
            return WorkflowStepListResponse(
                items=[
                    WorkflowStepResponse(
                        id=r.id,
                        workspace_id=r.workspace_id,
                        project_id=r.project_id,
                        workflow_id=r.workflow_id,
                        step_key=r.step_key,
                        node_name=r.node_name,
                        sequence_number=r.sequence_number,
                        status=r.status,  # type: ignore[arg-type]
                        job_id=r.job_id,
                        approval_request_id=r.approval_request_id,
                        attempt_count=r.attempt_count,
                        error_code=r.error_code,
                        error_detail=r.error_detail,
                        started_at=r.started_at,
                        completed_at=r.completed_at,
                        created_at=r.created_at,
                        updated_at=r.updated_at,
                    )
                    for r in page
                ],
                cursor=str(page[-1].sequence_number) if has_more and page else None,
                limit=limit,
                has_more=has_more,
            )
        finally:
            session.close()

    def list_workflow_events(
        self,
        user: AuthenticatedUser,
        *,
        workflow_id: str,
        limit: int = 50,
    ) -> WorkflowEventListResponse:
        session = self._session_factory()
        try:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_READ
            )
            rows = list(
                session.scalars(
                    select(AuditEventModel)
                    .where(
                        AuditEventModel.workspace_id == ws.id,
                        AuditEventModel.project_id == project.id,
                        AuditEventModel.workflow_id == wf.id,
                    )
                    .order_by(AuditEventModel.created_at.asc(), AuditEventModel.id.asc())
                    .limit(limit + 1)
                ).all()
            )
            has_more = len(rows) > limit
            page = rows[:limit]
            return WorkflowEventListResponse(
                items=[
                    WorkflowEventResponse(
                        id=r.id,
                        workspace_id=r.workspace_id,
                        project_id=r.project_id,
                        workflow_id=r.workflow_id,
                        actor_user_id=r.actor_user_id,
                        event_type=r.event_type,
                        entity_type=r.entity_type,
                        entity_id=r.entity_id,
                        summary=r.summary,
                        details=json.loads(r.details_json),
                        created_at=r.created_at,
                    )
                    for r in page
                ],
                cursor=page[-1].id if has_more and page else None,
                limit=limit,
                has_more=has_more,
            )
        finally:
            session.close()

    def get_workflow_progress(
        self, user: AuthenticatedUser, *, workflow_id: str
    ) -> WorkflowProgressResponse:
        session = self._session_factory()
        try:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.PROJECT_READ
            )
            steps = list(
                session.scalars(
                    select(WorkflowStepModel).where(
                        WorkflowStepModel.workspace_id == ws.id,
                        WorkflowStepModel.project_id == project.id,
                        WorkflowStepModel.workflow_id == wf.id,
                    )
                ).all()
            )
            jobs = list(
                session.scalars(
                    select(JobModel).where(
                        JobModel.workspace_id == ws.id,
                        JobModel.project_id == project.id,
                        JobModel.workflow_id == wf.id,
                    )
                ).all()
            )
            return WorkflowProgressResponse(
                workflow_id=wf.id,
                status=wf.status,  # type: ignore[arg-type]
                stage=wf.stage,  # type: ignore[arg-type]
                graph_schema_version=wf.graph_schema_version,
                total_steps=len(steps),
                pending_steps=sum(1 for s in steps if s.status == "pending"),
                interrupted_steps=sum(1 for s in steps if s.status == "interrupted"),
                running_steps=sum(1 for s in steps if s.status == "running"),
                succeeded_steps=sum(1 for s in steps if s.status == "succeeded"),
                failed_steps=sum(1 for s in steps if s.status == "failed"),
                cancelled_steps=sum(1 for s in steps if s.status == "cancelled"),
                queued_jobs=sum(1 for j in jobs if j.status == "queued"),
                running_jobs=sum(1 for j in jobs if j.status == "running"),
                succeeded_jobs=sum(1 for j in jobs if j.status == "succeeded"),
                failed_jobs=sum(1 for j in jobs if j.status == "failed"),
                cancelled_jobs=sum(1 for j in jobs if j.status == "cancelled"),
                retry_count=wf.retry_count,
                max_retries=wf.max_retries,
                updated_at=wf.updated_at,
            )
        finally:
            session.close()

    def list_workflow_jobs(
        self, user: AuthenticatedUser, *, workflow_id: str, limit: int = 50
    ) -> WorkflowJobListResponse:
        session = self._session_factory()
        try:
            ws, project, wf = self._require_owned_workflow(
                session, user, workflow_id, Permission.JOB_READ
            )
            rows = list(
                session.scalars(
                    select(JobModel)
                    .where(
                        JobModel.workspace_id == ws.id,
                        JobModel.project_id == project.id,
                        JobModel.workflow_id == wf.id,
                    )
                    .order_by(JobModel.created_at.desc(), JobModel.id.desc())
                    .limit(limit + 1)
                ).all()
            )
            has_more = len(rows) > limit
            page = rows[:limit]
            return WorkflowJobListResponse(
                items=[
                    WorkflowJobItemResponse(
                        id=j.id,
                        job_type=j.job_type,
                        status=j.status,
                        fencing_token=j.fencing_token,
                        attempt_count=j.attempt_count,
                        max_attempts=j.max_attempts,
                        dataset_version_id=j.dataset_version_id,
                        error_code=j.error_code,
                        error_detail=j.error_detail,
                        row_version=j.row_version,
                        created_at=j.created_at,
                        started_at=j.started_at,
                        completed_at=j.completed_at,
                        updated_at=j.updated_at,
                    )
                    for j in page
                ],
                cursor=page[-1].id if has_more and page else None,
                limit=limit,
                has_more=has_more,
            )
        finally:
            session.close()
