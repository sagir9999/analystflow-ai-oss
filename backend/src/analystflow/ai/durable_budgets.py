"""Durable SQLite/PostgreSQL-ready AI budget ledger (`Phase 5.2`).

Enforces mandatory safety invariants:
1. All reservations and reconciliations run inside short `BEGIN IMMEDIATE` transactions; NEVER
   hold a write transaction open across a provider invocation.
2. Exact `BigInteger` micro-USD (`1 USD = 1_000_000 µUSD`) integer arithmetic with conservative
   ceiling rounding.
3. Truthful overrun accounting: actual usage is NEVER truncated to the reserved amount. Overruns
   are recorded in `overrun_usd_micro`, charged in full to `budgets.spent_usd_micro`, flip budget
   status to `'exhausted'` or `'suspended'`, and emit metadata-only `audit_events`.
4. Concurrency safety: active slot count checks `slot_released == False` across ALL outcomes
   (NOT filtered by `outcome == 'reserved'`). Lease expiration NEVER releases a concurrency slot;
   only confirmed worker exit (`release_slot`) or trusted recovery confirming the owning instance
   cannot execute (`confirmed_dead_instance_ids`) releases the slot.
5. Full intra-transaction tenant ownership verification across workspace, project, workflow, and
   budget rows.
"""

from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from analystflow.ai.budgets import (
    estimate_cost_micro_usd,
    micro_to_usd_str,
    usd_to_micro_ceil,
)
from analystflow.ai.schemas.contracts import AIBudgetLimits, DataClassification, TokenUsage
from analystflow.core.errors import (
    AIBudgetExceededError,
    IdempotencyConflictError,
    ResourceNotFoundError,
)
from analystflow.infrastructure.database.session import immediate_write_session_scope
from analystflow.repositories.ai_models import AIUsageRecordModel, BudgetModel
from analystflow.repositories.preprocessing_models import AuditEventModel, WorkflowModel
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel


def _utc_now() -> datetime:
    return datetime.now(UTC)


def default_instance_id() -> str:
    """Return a non-secret process instance identifier for reservation ownership tracking."""
    host = socket.gethostname()[:32]
    return f"{host}:{os.getpid()}:{uuid4().hex[:8]}"


def current_period_key(now_utc: datetime | None = None) -> str:
    """Return UTC calendar month key (`YYYY-MM`) for workspace monthly budget windows."""
    ref = now_utc or _utc_now()
    return ref.astimezone(UTC).strftime("%Y-%m")


def _emit_audit_tx(
    session: Session,
    *,
    workspace_id: str,
    project_id: str,
    workflow_id: str | None,
    actor_user_id: str,
    event_type: str,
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
            entity_type="ai_usage_record",
            entity_id=entity_id,
            summary=summary[:500],
            details_json=json.dumps(details, sort_keys=True, separators=(",", ":")),
            created_at=now_utc,
        )
    )


def _refresh_budget_status(budget: BudgetModel) -> str:
    """Return updated status (`active` | `exhausted` | `suspended`) without masking overruns."""
    if budget.status == "suspended" and budget.spent_usd_micro > budget.limit_usd_micro:
        return "suspended"
    if budget.spent_usd_micro > budget.limit_usd_micro:
        return "suspended"
    if budget.spent_usd_micro + budget.reserved_usd_micro >= budget.limit_usd_micro:
        return "exhausted"
    return "active"


@dataclass(frozen=True, slots=True)
class DurableReservation:
    """Committed pre-invocation reservation handle bound to an `ai_usage_records` row."""

    reservation_id: str
    request_id: str
    idempotency_key: str
    workspace_id: str
    project_id: str
    workflow_id: str | None
    period_key: str
    budget_workspace_id: str
    budget_project_id: str
    reserved_input_tokens: int
    reserved_output_tokens: int
    reserved_cost_usd_micro: int
    owner_instance_id: str
    lease_expires_at: datetime


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    """Exact durable outcome emitted by idempotent reconciliation."""

    usage_record_id: str
    outcome: str
    actual_input_tokens: int
    actual_output_tokens: int
    actual_cost_usd_micro: int
    overrun_usd_micro: int
    usage_estimated: bool
    slot_released: bool
    workspace_budget_status: str
    project_budget_status: str


@dataclass(frozen=True, slots=True)
class StaleReconciliationSummary:
    """Summary of expired reservations reconciled without prematurely freeing uncertain slots."""

    reconciled_count: int
    slots_released_count: int
    slots_kept_locked_count: int
    retained_usd_micro: int


def verify_tenant_coherence_tx(
    session: Session,
    *,
    workspace_id: str,
    project_id: str,
    workflow_id: str | None,
) -> ProjectModel:
    """Verify matching tenant ownership across workspace, project, and optional workflow."""
    ws = session.get(WorkspaceModel, workspace_id)
    if ws is None or ws.status != "active":
        raise ResourceNotFoundError("Workspace not found.")

    project = session.scalar(
        select(ProjectModel).where(
            ProjectModel.id == project_id,
            ProjectModel.workspace_id == workspace_id,
            ProjectModel.status != "deleted",
        )
    )
    if project is None:
        raise ResourceNotFoundError("Project not found.")

    if workflow_id is not None:
        workflow = session.scalar(
            select(WorkflowModel).where(
                WorkflowModel.id == workflow_id,
                WorkflowModel.workspace_id == workspace_id,
                WorkflowModel.project_id == project_id,
            )
        )
        if workflow is None:
            raise ResourceNotFoundError("Workflow not found in project scope.")

    return project


def get_or_create_budgets_tx(
    session: Session,
    *,
    workspace_id: str,
    project_id: str,
    period_key: str,
    limits: AIBudgetLimits,
    now_utc: datetime,
) -> tuple[BudgetModel, BudgetModel]:
    """Ensure workspace-monthly and project-lifetime `budgets` rows exist (write-tx ONLY)."""
    ws_budget = session.scalar(
        select(BudgetModel).where(
            BudgetModel.workspace_id == workspace_id,
            BudgetModel.project_id.is_(None),
            BudgetModel.period_key == period_key,
        )
    )
    if ws_budget is None:
        ws_budget = BudgetModel(
            id=str(uuid4()),
            workspace_id=workspace_id,
            project_id=None,
            scope_type="workspace_monthly",
            period_key=period_key,
            limit_usd_micro=usd_to_micro_ceil(limits.monthly_budget_usd),
            spent_usd_micro=0,
            reserved_usd_micro=0,
            max_calls_per_workflow=limits.max_calls_per_workflow,
            max_input_tokens_per_workflow=limits.max_input_tokens_per_workflow,
            max_output_tokens_per_workflow=limits.max_output_tokens_per_workflow,
            max_concurrent_calls=limits.max_concurrent_calls,
            status="active",
            row_version=1,
            created_at=now_utc,
            updated_at=now_utc,
        )
        session.add(ws_budget)
        session.flush()

    proj_budget = session.scalar(
        select(BudgetModel).where(
            BudgetModel.workspace_id == workspace_id,
            BudgetModel.project_id == project_id,
            BudgetModel.scope_type == "project",
        )
    )
    if proj_budget is None:
        proj_budget = BudgetModel(
            id=str(uuid4()),
            workspace_id=workspace_id,
            project_id=project_id,
            scope_type="project",
            period_key="lifetime",
            limit_usd_micro=usd_to_micro_ceil(limits.per_project_budget_usd),
            spent_usd_micro=0,
            reserved_usd_micro=0,
            max_calls_per_workflow=limits.max_calls_per_workflow,
            max_input_tokens_per_workflow=limits.max_input_tokens_per_workflow,
            max_output_tokens_per_workflow=limits.max_output_tokens_per_workflow,
            max_concurrent_calls=limits.max_concurrent_calls,
            status="active",
            row_version=1,
            created_at=now_utc,
            updated_at=now_utc,
        )
        session.add(proj_budget)
        session.flush()

    return ws_budget, proj_budget


class DatabaseBackedAIBudgetLedger:
    """Durable DB-backed AI budget reservation, truthful overrun, and slot-tracking ledger."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        limits: AIBudgetLimits,
        instance_id: str | None = None,
        lease_grace_seconds: int = 30,
    ) -> None:
        self._session_factory = session_factory
        self._limits = limits
        self._instance_id = instance_id or default_instance_id()
        self._lease_grace_seconds = max(5, lease_grace_seconds)

    @property
    def limits(self) -> AIBudgetLimits:
        return self._limits

    @property
    def instance_id(self) -> str:
        return self._instance_id

    def reserve_in_tx(
        self,
        session: Session,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str | None,
        actor_user_id: str,
        request_id: str,
        idempotency_key: str,
        purpose: str,
        prompt_version: str,
        policy_version: str,
        provider: str,
        model: str,
        classification: DataClassification,
        request_bytes: int,
        estimated_input_tokens: int,
        max_output_tokens: int,
        input_cost_per_1k_tokens_usd: Decimal,
        output_cost_per_1k_tokens_usd: Decimal,
        timeout_seconds: float,
        now_utc: datetime | None = None,
    ) -> DurableReservation:
        """Reserve budget atomically inside caller's active `BEGIN IMMEDIATE` transaction."""
        now = now_utc or _utc_now()
        verify_tenant_coherence_tx(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            workflow_id=workflow_id,
        )

        # Reject duplicate idempotency_key / request_id reservations.
        existing = session.scalar(
            select(AIUsageRecordModel).where(
                AIUsageRecordModel.workspace_id == workspace_id,
                (AIUsageRecordModel.idempotency_key == idempotency_key)
                | (AIUsageRecordModel.request_id == request_id),
            )
        )
        if existing is not None:
            raise IdempotencyConflictError(
                "Duplicate AI reservation key detected for this workspace."
            )

        if request_bytes > self._limits.max_request_bytes:
            raise AIBudgetExceededError(
                f"AI request size ({request_bytes} bytes) exceeds limit "
                f"({self._limits.max_request_bytes} bytes)."
            )

        period = current_period_key(now)
        ws_budget, proj_budget = get_or_create_budgets_tx(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            period_key=period,
            limits=self._limits,
            now_utc=now,
        )

        if ws_budget.status != "active":
            raise AIBudgetExceededError(
                f"Workspace monthly AI budget is {ws_budget.status}; spending is paused."
            )
        if proj_budget.status != "active":
            raise AIBudgetExceededError(
                f"Project AI budget is {proj_budget.status}; spending is paused."
            )

        # MANDATORY SAFETY: count EVERY unreleased slot regardless of `outcome`!
        unreleased_slots = int(
            session.scalar(
                select(func.count(AIUsageRecordModel.id)).where(
                    AIUsageRecordModel.workspace_id == workspace_id,
                    AIUsageRecordModel.slot_released.is_(False),
                )
            )
            or 0
        )
        effective_max_concurrent = min(
            ws_budget.max_concurrent_calls,
            proj_budget.max_concurrent_calls,
            self._limits.max_concurrent_calls,
        )
        if unreleased_slots >= effective_max_concurrent:
            raise AIBudgetExceededError(
                "Concurrent AI invocation limit reached; an earlier worker slot is still held."
            )

        # Enforce workflow-level limits for BOTH non-null workflow_id and nullable workflow_id.
        if workflow_id is not None:
            scope_filter = (
                AIUsageRecordModel.workspace_id == workspace_id,
                AIUsageRecordModel.workflow_id == workflow_id,
                AIUsageRecordModel.policy_decision == "allowed",
                AIUsageRecordModel.outcome != "released",
            )
        else:
            scope_filter = (
                AIUsageRecordModel.workspace_id == workspace_id,
                AIUsageRecordModel.project_id == project_id,
                AIUsageRecordModel.workflow_id.is_(None),
                AIUsageRecordModel.policy_decision == "allowed",
                AIUsageRecordModel.outcome != "released",
            )

        prior_calls = int(
            session.scalar(select(func.count(AIUsageRecordModel.id)).where(*scope_filter)) or 0
        )
        prior_in_tokens = int(
            session.scalar(
                select(
                    func.coalesce(
                        func.sum(
                            func.coalesce(
                                AIUsageRecordModel.actual_input_tokens,
                                AIUsageRecordModel.reserved_input_tokens,
                            )
                        ),
                        0,
                    )
                ).where(*scope_filter)
            )
            or 0
        )
        prior_out_tokens = int(
            session.scalar(
                select(
                    func.coalesce(
                        func.sum(
                            func.coalesce(
                                AIUsageRecordModel.actual_output_tokens,
                                AIUsageRecordModel.reserved_output_tokens,
                            )
                        ),
                        0,
                    )
                ).where(*scope_filter)
            )
            or 0
        )

        if prior_calls + 1 > proj_budget.max_calls_per_workflow:
            raise AIBudgetExceededError("Workflow AI call limit reached; execution paused.")
        if prior_in_tokens + estimated_input_tokens > proj_budget.max_input_tokens_per_workflow:
            raise AIBudgetExceededError("Workflow AI input token limit exceeded; execution paused.")
        if prior_out_tokens + max_output_tokens > proj_budget.max_output_tokens_per_workflow:
            raise AIBudgetExceededError(
                "Workflow AI output token limit exceeded; execution paused."
            )

        reserved_cost_micro = estimate_cost_micro_usd(
            input_tokens=estimated_input_tokens,
            output_tokens=max_output_tokens,
            input_cost_per_1k_tokens_usd=input_cost_per_1k_tokens_usd,
            output_cost_per_1k_tokens_usd=output_cost_per_1k_tokens_usd,
        )

        if (
            proj_budget.spent_usd_micro + proj_budget.reserved_usd_micro + reserved_cost_micro
            > proj_budget.limit_usd_micro
        ):
            raise AIBudgetExceededError(
                "Project AI expenditure cap exceeded; workflow paused safely."
            )

        if (
            ws_budget.spent_usd_micro + ws_budget.reserved_usd_micro + reserved_cost_micro
            > ws_budget.limit_usd_micro
        ):
            raise AIBudgetExceededError(
                "Monthly workspace AI budget exceeded; workflow paused safely."
            )

        lease_expires = now + timedelta(
            seconds=max(1.0, timeout_seconds) + self._lease_grace_seconds
        )
        record_id = str(uuid4())
        session.add(
            AIUsageRecordModel(
                id=record_id,
                workspace_id=workspace_id,
                project_id=project_id,
                workflow_id=workflow_id,
                actor_user_id=actor_user_id,
                budget_workspace_id=ws_budget.id,
                budget_project_id=proj_budget.id,
                request_id=request_id,
                idempotency_key=idempotency_key,
                period_key=period,
                purpose=purpose,
                prompt_version=prompt_version,
                policy_version=policy_version,
                provider=provider,
                model=model,
                classification=classification.value,
                policy_decision="allowed",
                outcome="reserved",
                reserved_input_tokens=estimated_input_tokens,
                reserved_output_tokens=max_output_tokens,
                reserved_cost_usd_micro=reserved_cost_micro,
                usage_estimated=True,
                duration_ms=0,
                owner_instance_id=self._instance_id,
                lease_expires_at=lease_expires,
                slot_released=False,
                created_at=now,
            )
        )
        ws_budget.reserved_usd_micro += reserved_cost_micro
        ws_budget.row_version += 1
        ws_budget.updated_at = now
        proj_budget.reserved_usd_micro += reserved_cost_micro
        proj_budget.row_version += 1
        proj_budget.updated_at = now

        _emit_audit_tx(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            workflow_id=workflow_id,
            actor_user_id=actor_user_id,
            event_type="ai_usage_reserved",
            entity_id=record_id,
            summary="Reserved AI budget prior to mock provider invocation.",
            details={
                "purpose": purpose,
                "provider": provider,
                "model": model,
                "classification": classification.value,
                "reserved_input_tokens": estimated_input_tokens,
                "reserved_output_tokens": max_output_tokens,
                "reserved_usd": micro_to_usd_str(reserved_cost_micro),
            },
            now_utc=now,
        )
        session.flush()

        return DurableReservation(
            reservation_id=record_id,
            request_id=request_id,
            idempotency_key=idempotency_key,
            workspace_id=workspace_id,
            project_id=project_id,
            workflow_id=workflow_id,
            period_key=period,
            budget_workspace_id=ws_budget.id,
            budget_project_id=proj_budget.id,
            reserved_input_tokens=estimated_input_tokens,
            reserved_output_tokens=max_output_tokens,
            reserved_cost_usd_micro=reserved_cost_micro,
            owner_instance_id=self._instance_id,
            lease_expires_at=lease_expires,
        )

    def reserve(
        self,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str | None,
        actor_user_id: str,
        request_id: str,
        idempotency_key: str,
        purpose: str,
        prompt_version: str,
        policy_version: str,
        provider: str,
        model: str,
        classification: DataClassification,
        request_bytes: int,
        estimated_input_tokens: int,
        max_output_tokens: int,
        input_cost_per_1k_tokens_usd: Decimal,
        output_cost_per_1k_tokens_usd: Decimal,
        timeout_seconds: float,
    ) -> DurableReservation:
        with immediate_write_session_scope(self._session_factory) as session:
            return self.reserve_in_tx(
                session,
                workspace_id=workspace_id,
                project_id=project_id,
                workflow_id=workflow_id,
                actor_user_id=actor_user_id,
                request_id=request_id,
                idempotency_key=idempotency_key,
                purpose=purpose,
                prompt_version=prompt_version,
                policy_version=policy_version,
                provider=provider,
                model=model,
                classification=classification,
                request_bytes=request_bytes,
                estimated_input_tokens=estimated_input_tokens,
                max_output_tokens=max_output_tokens,
                input_cost_per_1k_tokens_usd=input_cost_per_1k_tokens_usd,
                output_cost_per_1k_tokens_usd=output_cost_per_1k_tokens_usd,
                timeout_seconds=timeout_seconds,
            )

    def reconcile(
        self,
        reservation: DurableReservation,
        *,
        outcome: str,
        actual_usage: TokenUsage | None,
        duration_ms: float = 0.0,
        error_code: str | None = None,
        retain_reservation_on_unknown: bool = True,
        release_concurrency_slot: bool = True,
        now_utc: datetime | None = None,
    ) -> ReconciliationResult:
        """Idempotently settle accounting without truncating actuals or dropping active slots."""
        now = now_utc or _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            record = session.scalar(
                select(AIUsageRecordModel).where(
                    AIUsageRecordModel.id == reservation.reservation_id,
                    AIUsageRecordModel.workspace_id == reservation.workspace_id,
                    AIUsageRecordModel.project_id == reservation.project_id,
                )
            )
            if record is None:
                raise ResourceNotFoundError("AI usage reservation not found.")

            ws_budget = session.scalar(
                select(BudgetModel).where(
                    BudgetModel.id == record.budget_workspace_id,
                    BudgetModel.workspace_id == record.workspace_id,
                )
            )
            proj_budget = session.scalar(
                select(BudgetModel).where(
                    BudgetModel.id == record.budget_project_id,
                    BudgetModel.workspace_id == record.workspace_id,
                    BudgetModel.project_id == record.project_id,
                )
            )
            if ws_budget is None or proj_budget is None:
                raise ResourceNotFoundError("Linked AI budget record not found.")

            # Idempotent replay if already settled — EXCEPT when a measured actual overrun arrives
            # for a reservation previously settled conservatively as `stale_reconciled_unknown`.
            if record.outcome != "reserved":
                if release_concurrency_slot and not record.slot_released:
                    record.slot_released = True

                if (
                    record.outcome == "stale_reconciled_unknown"
                    and record.usage_estimated
                    and actual_usage is not None
                ):
                    measured_micro = usd_to_micro_ceil(actual_usage.estimated_cost_usd)
                    prior_charged = record.actual_cost_usd_micro or 0
                    if measured_micro > prior_charged:
                        extra_micro = measured_micro - prior_charged
                        ws_budget.spent_usd_micro += extra_micro
                        ws_budget.status = _refresh_budget_status(ws_budget)
                        ws_budget.row_version += 1
                        ws_budget.updated_at = now

                        proj_budget.spent_usd_micro += extra_micro
                        proj_budget.status = _refresh_budget_status(proj_budget)
                        proj_budget.row_version += 1
                        proj_budget.updated_at = now

                        record.actual_input_tokens = actual_usage.input_tokens
                        record.actual_output_tokens = actual_usage.output_tokens
                        record.actual_cost_usd_micro = measured_micro
                        record.overrun_usd_micro = max(
                            0, measured_micro - record.reserved_cost_usd_micro
                        )
                        record.usage_estimated = False
                        record.reconciled_at = now

                        _emit_audit_tx(
                            session,
                            workspace_id=record.workspace_id,
                            project_id=record.project_id,
                            workflow_id=record.workflow_id,
                            actor_user_id=record.actor_user_id,
                            event_type="ai_budget_overrun_recorded",
                            entity_id=record.id,
                            summary=(
                                "Recorded measured AI budget overrun after stale reconciliation."
                            ),
                            details={
                                "prior_estimated_usd": micro_to_usd_str(prior_charged),
                                "actual_usd": micro_to_usd_str(measured_micro),
                                "overrun_usd": micro_to_usd_str(record.overrun_usd_micro),
                                "ws_budget_status": ws_budget.status,
                                "proj_budget_status": proj_budget.status,
                            },
                            now_utc=now,
                        )

                return ReconciliationResult(
                    usage_record_id=record.id,
                    outcome=record.outcome,
                    actual_input_tokens=record.actual_input_tokens or 0,
                    actual_output_tokens=record.actual_output_tokens or 0,
                    actual_cost_usd_micro=record.actual_cost_usd_micro or 0,
                    overrun_usd_micro=record.overrun_usd_micro,
                    usage_estimated=record.usage_estimated,
                    slot_released=record.slot_released,
                    workspace_budget_status=ws_budget.status,
                    project_budget_status=proj_budget.status,
                )

            if actual_usage is not None:
                actual_in = actual_usage.input_tokens
                actual_out = actual_usage.output_tokens
                actual_cost_micro = usd_to_micro_ceil(actual_usage.estimated_cost_usd)
                estimated_flag = actual_usage.usage_estimated
            elif retain_reservation_on_unknown:
                # Conservative accounting: retain reserved tokens and USD on timeout/unknown.
                actual_in = record.reserved_input_tokens
                actual_out = record.reserved_output_tokens
                actual_cost_micro = record.reserved_cost_usd_micro
                estimated_flag = True
            else:
                actual_in = 0
                actual_out = 0
                actual_cost_micro = 0
                estimated_flag = False

            # NEVER truncate actual usage to reserved amount! Record truthful overrun.
            overrun_micro = max(0, actual_cost_micro - record.reserved_cost_usd_micro)

            ws_budget.reserved_usd_micro = max(
                0, ws_budget.reserved_usd_micro - record.reserved_cost_usd_micro
            )
            ws_budget.spent_usd_micro += actual_cost_micro
            ws_budget.status = _refresh_budget_status(ws_budget)
            ws_budget.row_version += 1
            ws_budget.updated_at = now

            proj_budget.reserved_usd_micro = max(
                0, proj_budget.reserved_usd_micro - record.reserved_cost_usd_micro
            )
            proj_budget.spent_usd_micro += actual_cost_micro
            proj_budget.status = _refresh_budget_status(proj_budget)
            proj_budget.row_version += 1
            proj_budget.updated_at = now

            record.outcome = outcome
            record.actual_input_tokens = actual_in
            record.actual_output_tokens = actual_out
            record.actual_cost_usd_micro = actual_cost_micro
            record.overrun_usd_micro = overrun_micro
            record.usage_estimated = estimated_flag
            record.duration_ms = max(0, round(duration_ms))
            record.error_code = error_code
            record.reconciled_at = now
            if release_concurrency_slot:
                record.slot_released = True

            _emit_audit_tx(
                session,
                workspace_id=record.workspace_id,
                project_id=record.project_id,
                workflow_id=record.workflow_id,
                actor_user_id=record.actor_user_id,
                event_type="ai_usage_reconciled",
                entity_id=record.id,
                summary=f"Reconciled AI usage record with outcome '{outcome}'.",
                details={
                    "outcome": outcome,
                    "error_code": error_code,
                    "actual_input_tokens": actual_in,
                    "actual_output_tokens": actual_out,
                    "actual_usd": micro_to_usd_str(actual_cost_micro),
                    "overrun_usd": micro_to_usd_str(overrun_micro),
                    "usage_estimated": estimated_flag,
                    "slot_released": record.slot_released,
                    "ws_budget_status": ws_budget.status,
                    "proj_budget_status": proj_budget.status,
                },
                now_utc=now,
            )
            if overrun_micro > 0:
                _emit_audit_tx(
                    session,
                    workspace_id=record.workspace_id,
                    project_id=record.project_id,
                    workflow_id=record.workflow_id,
                    actor_user_id=record.actor_user_id,
                    event_type="ai_budget_overrun_recorded",
                    entity_id=record.id,
                    summary="Recorded truthful AI budget overrun without truncation.",
                    details={
                        "reserved_usd": micro_to_usd_str(record.reserved_cost_usd_micro),
                        "actual_usd": micro_to_usd_str(actual_cost_micro),
                        "overrun_usd": micro_to_usd_str(overrun_micro),
                        "ws_budget_status": ws_budget.status,
                        "proj_budget_status": proj_budget.status,
                    },
                    now_utc=now,
                )

            return ReconciliationResult(
                usage_record_id=record.id,
                outcome=record.outcome,
                actual_input_tokens=actual_in,
                actual_output_tokens=actual_out,
                actual_cost_usd_micro=actual_cost_micro,
                overrun_usd_micro=overrun_micro,
                usage_estimated=estimated_flag,
                slot_released=record.slot_released,
                workspace_budget_status=ws_budget.status,
                project_budget_status=proj_budget.status,
            )

    def release_slot(self, reservation_id: str) -> None:
        """Idempotently release a concurrency slot ONLY after confirmed worker exit."""
        with immediate_write_session_scope(self._session_factory) as session:
            record = session.get(AIUsageRecordModel, reservation_id)
            if record is not None and not record.slot_released:
                record.slot_released = True

    def reconcile_stale_reservations(
        self,
        *,
        now_utc: datetime | None = None,
        workspace_id: str | None = None,
        confirmed_dead_instance_ids: frozenset[str] = frozenset(),
    ) -> StaleReconciliationSummary:
        """Reconcile expired `'reserved'` rows conservatively WITHOUT releasing uncertain slots.

        Lease expiration alone NEVER proves a worker stopped. A slot is released ONLY when
        `owner_instance_id` is explicitly in `confirmed_dead_instance_ids`.
        """
        now = now_utc or _utc_now()
        reconciled_count = 0
        slots_released = 0
        slots_kept_locked = 0
        retained_micro = 0

        with immediate_write_session_scope(self._session_factory) as session:
            stmt = select(AIUsageRecordModel).where(
                AIUsageRecordModel.outcome == "reserved",
                AIUsageRecordModel.lease_expires_at.is_not(None),
                AIUsageRecordModel.lease_expires_at < now,
            )
            if workspace_id is not None:
                stmt = stmt.where(AIUsageRecordModel.workspace_id == workspace_id)
            stale_rows = list(session.scalars(stmt).all())

            for row in stale_rows:
                ws_budget = session.get(BudgetModel, row.budget_workspace_id)
                proj_budget = session.get(BudgetModel, row.budget_project_id)
                if ws_budget is None or proj_budget is None:
                    continue

                # Retain full reserved spend conservatively — zero refund!
                charge = row.reserved_cost_usd_micro
                ws_budget.reserved_usd_micro = max(0, ws_budget.reserved_usd_micro - charge)
                ws_budget.spent_usd_micro += charge
                ws_budget.status = _refresh_budget_status(ws_budget)
                ws_budget.row_version += 1
                ws_budget.updated_at = now

                proj_budget.reserved_usd_micro = max(0, proj_budget.reserved_usd_micro - charge)
                proj_budget.spent_usd_micro += charge
                proj_budget.status = _refresh_budget_status(proj_budget)
                proj_budget.row_version += 1
                proj_budget.updated_at = now

                row.outcome = "stale_reconciled_unknown"
                row.actual_input_tokens = row.reserved_input_tokens
                row.actual_output_tokens = row.reserved_output_tokens
                row.actual_cost_usd_micro = charge
                row.overrun_usd_micro = 0
                row.usage_estimated = True
                row.error_code = "RESERVATION_LEASE_EXPIRED"
                row.reconciled_at = now

                owner_confirmed_dead = row.owner_instance_id in confirmed_dead_instance_ids
                if owner_confirmed_dead:
                    row.slot_released = True
                    slots_released += 1
                else:
                    # Fail closed: keep slot locked until worker liveness is resolved!
                    slots_kept_locked += 1

                reconciled_count += 1
                retained_micro += charge
                _emit_audit_tx(
                    session,
                    workspace_id=row.workspace_id,
                    project_id=row.project_id,
                    workflow_id=row.workflow_id,
                    actor_user_id=row.actor_user_id,
                    event_type="ai_reservation_stale_reconciled",
                    entity_id=row.id,
                    summary="Conservatively reconciled expired AI reservation.",
                    details={
                        "retained_usd": micro_to_usd_str(charge),
                        "owner_confirmed_dead": owner_confirmed_dead,
                        "slot_released": row.slot_released,
                        "ws_budget_status": ws_budget.status,
                        "proj_budget_status": proj_budget.status,
                    },
                    now_utc=now,
                )

            # Also allow confirmed-dead instances to release leftover slots on already-reconciled
            # terminal rows whose workers died before running their completion callback.
            if confirmed_dead_instance_ids:
                dead_stmt = select(AIUsageRecordModel).where(
                    AIUsageRecordModel.slot_released.is_(False),
                    AIUsageRecordModel.outcome != "reserved",
                    AIUsageRecordModel.owner_instance_id.in_(confirmed_dead_instance_ids),
                )
                if workspace_id is not None:
                    dead_stmt = dead_stmt.where(AIUsageRecordModel.workspace_id == workspace_id)
                for row in session.scalars(dead_stmt).all():
                    row.slot_released = True
                    slots_released += 1

        return StaleReconciliationSummary(
            reconciled_count=reconciled_count,
            slots_released_count=slots_released,
            slots_kept_locked_count=slots_kept_locked,
            retained_usd_micro=retained_micro,
        )

    def record_denied_attempt(
        self,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str | None,
        actor_user_id: str,
        request_id: str,
        idempotency_key: str,
        purpose: str,
        prompt_version: str,
        policy_version: str,
        provider: str,
        model: str,
        classification: DataClassification,
        outcome: str,
        denial_reason: str,
        error_code: str,
    ) -> None:
        """Persist metadata-only record of denied/budget-exceeded attempts (zero content!)."""
        now = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            verify_tenant_coherence_tx(
                session,
                workspace_id=workspace_id,
                project_id=project_id,
                workflow_id=workflow_id,
            )
            exists = session.scalar(
                select(AIUsageRecordModel.id).where(
                    AIUsageRecordModel.workspace_id == workspace_id,
                    AIUsageRecordModel.idempotency_key == idempotency_key,
                )
            )
            if exists is not None:
                return
            record_id = str(uuid4())
            session.add(
                AIUsageRecordModel(
                    id=record_id,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    workflow_id=workflow_id,
                    actor_user_id=actor_user_id,
                    budget_workspace_id=None,
                    budget_project_id=None,
                    request_id=request_id,
                    idempotency_key=idempotency_key,
                    period_key=current_period_key(now),
                    purpose=purpose,
                    prompt_version=prompt_version,
                    policy_version=policy_version,
                    provider=provider,
                    model=model,
                    classification=classification.value,
                    policy_decision="denied",
                    denial_reason=denial_reason[:128],
                    outcome=outcome,
                    error_code=error_code[:64],
                    reserved_input_tokens=0,
                    reserved_output_tokens=0,
                    reserved_cost_usd_micro=0,
                    actual_input_tokens=0,
                    actual_output_tokens=0,
                    actual_cost_usd_micro=0,
                    overrun_usd_micro=0,
                    usage_estimated=False,
                    duration_ms=0,
                    owner_instance_id=self._instance_id,
                    lease_expires_at=None,
                    slot_released=True,
                    created_at=now,
                    reconciled_at=now,
                )
            )
            _emit_audit_tx(
                session,
                workspace_id=workspace_id,
                project_id=project_id,
                workflow_id=workflow_id,
                actor_user_id=actor_user_id,
                event_type="ai_usage_denied",
                entity_id=record_id,
                summary=f"AI invocation denied ({error_code}).",
                details={
                    "outcome": outcome,
                    "error_code": error_code,
                    "denial_reason": denial_reason[:128],
                    "classification": classification.value,
                },
                now_utc=now,
            )
