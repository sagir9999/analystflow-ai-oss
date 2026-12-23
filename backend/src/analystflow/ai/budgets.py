"""Thread-safe in-memory AI budget enforcement foundation (Phase 5.1).

Phase 5.2 replaces/backs `AIBudgetLedger` with transactional DB tables (`ai_usage_records` and
`budgets`) once Alembic migration `0009` is explicitly authorized. This in-process ledger does
NOT persist across server restarts and explicitly discloses that boundary.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Protocol
from uuid import uuid4

from analystflow.ai.schemas.contracts import AIBudgetLimits, TokenUsage
from analystflow.core.errors import AIBudgetExceededError

_COST_QUANT = Decimal("0.000001")
MICRO_USD_PER_USD = 1_000_000


def usd_to_micro_ceil(amount_usd: Decimal) -> int:
    """Convert non-negative Decimal USD to exact integer micro-USD, rounding conservatively up."""
    if amount_usd < Decimal("0"):
        raise ValueError("USD amount must be non-negative.")
    scaled = amount_usd * Decimal(MICRO_USD_PER_USD)
    return int(scaled.to_integral_value(rounding=ROUND_CEILING))


def micro_to_usd_str(amount_micro: int) -> str:
    """Format exact integer micro-USD as a fixed 6-decimal USD string (e.g. '0.250000')."""
    if amount_micro < 0:
        raise ValueError("Micro-USD amount must be non-negative.")
    dollars, remainder = divmod(amount_micro, MICRO_USD_PER_USD)
    return f"{dollars}.{remainder:06d}"


def estimate_cost_micro_usd(
    *,
    input_tokens: int,
    output_tokens: int,
    input_cost_per_1k_tokens_usd: Decimal,
    output_cost_per_1k_tokens_usd: Decimal,
) -> int:
    """Compute exact integer micro-USD cost rounded conservatively up."""
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("Token counts must be non-negative.")
    raw_usd = (
        Decimal(input_tokens) * input_cost_per_1k_tokens_usd
        + Decimal(output_tokens) * output_cost_per_1k_tokens_usd
    ) / Decimal("1000")
    return usd_to_micro_ceil(raw_usd)


def estimate_cost_usd(
    *,
    input_tokens: int,
    output_tokens: int,
    input_cost_per_1k_tokens_usd: Decimal,
    output_cost_per_1k_tokens_usd: Decimal,
) -> Decimal:
    """Compute conservative rounded-up USD cost estimate with fixed decimal precision."""
    micro = estimate_cost_micro_usd(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        input_cost_per_1k_tokens_usd=input_cost_per_1k_tokens_usd,
        output_cost_per_1k_tokens_usd=output_cost_per_1k_tokens_usd,
    )
    return (Decimal(micro) / Decimal(MICRO_USD_PER_USD)).quantize(_COST_QUANT)


@dataclass(frozen=True, slots=True)
class BudgetReservation:
    """Atomic pre-call budget hold released or reconciled after provider invocation."""

    reservation_id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    reserved_input_tokens: int
    reserved_output_tokens: int
    reserved_cost_usd: Decimal


@dataclass(frozen=True, slots=True)
class BudgetSnapshot:
    """Immutable view of accumulated AI usage across workflow, project, and monthly scopes."""

    workflow_calls: int
    workflow_input_tokens: int
    workflow_output_tokens: int
    project_cost_usd: Decimal
    monthly_cost_usd: Decimal
    in_flight_calls: int


class AIBudgetLedger(Protocol):
    """Port interface enabling swap from Phase 5.1 in-memory to Phase 5.2 DB-backed ledger."""

    def reserve(
        self,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str,
        request_bytes: int,
        estimated_input_tokens: int,
        max_output_tokens: int,
        input_cost_per_1k_tokens_usd: Decimal,
        output_cost_per_1k_tokens_usd: Decimal,
    ) -> BudgetReservation: ...

    def reconcile(
        self,
        reservation: BudgetReservation,
        *,
        actual_usage: TokenUsage | None,
        retain_reservation_on_unknown: bool,
        release_concurrency_slot: bool = True,
    ) -> TokenUsage: ...

    def release_slot(self, reservation_id: str) -> None: ...

    def snapshot(
        self,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str,
    ) -> BudgetSnapshot: ...


class InMemoryAIBudgetLedger:
    """Thread-safe reserve/reconcile AI budget tracker enforcing conservative timeout accounting."""

    def __init__(self, limits: AIBudgetLimits) -> None:
        self._limits = limits
        self._lock = threading.Lock()
        self._held_slots: set[str] = set()
        self._workflow_calls: dict[tuple[str, str], int] = {}
        self._workflow_input_tokens: dict[tuple[str, str], int] = {}
        self._workflow_output_tokens: dict[tuple[str, str], int] = {}
        self._project_cost_usd: dict[tuple[str, str], Decimal] = {}
        self._monthly_cost_usd: dict[str, Decimal] = {}
        self._active_reservations: dict[str, BudgetReservation] = {}

    @property
    def limits(self) -> AIBudgetLimits:
        return self._limits

    def reserve(
        self,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str,
        request_bytes: int,
        estimated_input_tokens: int,
        max_output_tokens: int,
        input_cost_per_1k_tokens_usd: Decimal,
        output_cost_per_1k_tokens_usd: Decimal,
    ) -> BudgetReservation:
        if request_bytes > self._limits.max_request_bytes:
            raise AIBudgetExceededError(
                f"AI request size ({request_bytes} bytes) exceeds limit "
                f"({self._limits.max_request_bytes} bytes)."
            )
        if estimated_input_tokens < 0 or max_output_tokens < 0:
            raise AIBudgetExceededError("AI token reservation bounds must be non-negative.")

        reserved_cost = estimate_cost_usd(
            input_tokens=estimated_input_tokens,
            output_tokens=max_output_tokens,
            input_cost_per_1k_tokens_usd=input_cost_per_1k_tokens_usd,
            output_cost_per_1k_tokens_usd=output_cost_per_1k_tokens_usd,
        )

        wf_key = (workspace_id, workflow_id)
        proj_key = (workspace_id, project_id)

        with self._lock:
            if len(self._held_slots) >= self._limits.max_concurrent_calls:
                raise AIBudgetExceededError(
                    "Concurrent AI invocation limit reached; retry after current call completes."
                )

            current_calls = self._workflow_calls.get(wf_key, 0)
            if current_calls + 1 > self._limits.max_calls_per_workflow:
                raise AIBudgetExceededError(
                    "Workflow AI call limit reached; workflow paused safely."
                )

            current_in = self._workflow_input_tokens.get(wf_key, 0)
            if current_in + estimated_input_tokens > self._limits.max_input_tokens_per_workflow:
                raise AIBudgetExceededError(
                    "Workflow AI input token limit exceeded; workflow paused safely."
                )

            current_out = self._workflow_output_tokens.get(wf_key, 0)
            if current_out + max_output_tokens > self._limits.max_output_tokens_per_workflow:
                raise AIBudgetExceededError(
                    "Workflow AI output token limit exceeded; workflow paused safely."
                )

            current_proj_cost = self._project_cost_usd.get(proj_key, Decimal("0"))
            if current_proj_cost + reserved_cost > self._limits.per_project_budget_usd:
                raise AIBudgetExceededError(
                    "Project AI expenditure cap exceeded; workflow paused safely."
                )

            current_monthly_cost = self._monthly_cost_usd.get(workspace_id, Decimal("0"))
            if current_monthly_cost + reserved_cost > self._limits.monthly_budget_usd:
                raise AIBudgetExceededError(
                    "Monthly AI development budget exceeded; workflow paused safely."
                )

            reservation = BudgetReservation(
                reservation_id=str(uuid4()),
                workspace_id=workspace_id,
                project_id=project_id,
                workflow_id=workflow_id,
                reserved_input_tokens=estimated_input_tokens,
                reserved_output_tokens=max_output_tokens,
                reserved_cost_usd=reserved_cost,
            )
            self._held_slots.add(reservation.reservation_id)
            self._workflow_calls[wf_key] = current_calls + 1
            self._workflow_input_tokens[wf_key] = current_in + estimated_input_tokens
            self._workflow_output_tokens[wf_key] = current_out + max_output_tokens
            self._project_cost_usd[proj_key] = current_proj_cost + reserved_cost
            self._monthly_cost_usd[workspace_id] = current_monthly_cost + reserved_cost
            self._active_reservations[reservation.reservation_id] = reservation
            return reservation

    def release_slot(self, reservation_id: str) -> None:
        """Idempotently release a held concurrency slot once the worker thread exits."""
        with self._lock:
            self._held_slots.discard(reservation_id)

    def reconcile(
        self,
        reservation: BudgetReservation,
        *,
        actual_usage: TokenUsage | None,
        retain_reservation_on_unknown: bool,
        release_concurrency_slot: bool = True,
    ) -> TokenUsage:
        with self._lock:
            if release_concurrency_slot:
                self._held_slots.discard(reservation.reservation_id)
            existing = self._active_reservations.pop(reservation.reservation_id, None)
            if existing is None:
                return actual_usage or TokenUsage(
                    input_tokens=reservation.reserved_input_tokens,
                    output_tokens=reservation.reserved_output_tokens,
                    estimated_cost_usd=reservation.reserved_cost_usd,
                    usage_estimated=True,
                )

            wf_key = (existing.workspace_id, existing.workflow_id)
            proj_key = (existing.workspace_id, existing.project_id)

            if actual_usage is None:
                if retain_reservation_on_unknown:
                    # Conservative accounting: retain reserved tokens and USD on timeout/unknown.
                    return TokenUsage(
                        input_tokens=existing.reserved_input_tokens,
                        output_tokens=existing.reserved_output_tokens,
                        estimated_cost_usd=existing.reserved_cost_usd,
                        usage_estimated=True,
                    )
                self._workflow_calls[wf_key] = max(0, self._workflow_calls.get(wf_key, 0) - 1)
                self._workflow_input_tokens[wf_key] = max(
                    0,
                    self._workflow_input_tokens.get(wf_key, 0) - existing.reserved_input_tokens,
                )
                self._workflow_output_tokens[wf_key] = max(
                    0,
                    self._workflow_output_tokens.get(wf_key, 0) - existing.reserved_output_tokens,
                )
                self._project_cost_usd[proj_key] = max(
                    Decimal("0"),
                    self._project_cost_usd.get(proj_key, Decimal("0")) - existing.reserved_cost_usd,
                )
                self._monthly_cost_usd[existing.workspace_id] = max(
                    Decimal("0"),
                    self._monthly_cost_usd.get(existing.workspace_id, Decimal("0"))
                    - existing.reserved_cost_usd,
                )
                return TokenUsage(
                    input_tokens=0,
                    output_tokens=0,
                    estimated_cost_usd=Decimal("0"),
                    usage_estimated=False,
                )

            in_delta = actual_usage.input_tokens - existing.reserved_input_tokens
            out_delta = actual_usage.output_tokens - existing.reserved_output_tokens
            cost_delta = actual_usage.estimated_cost_usd - existing.reserved_cost_usd

            self._workflow_input_tokens[wf_key] = max(
                0, self._workflow_input_tokens.get(wf_key, 0) + in_delta
            )
            self._workflow_output_tokens[wf_key] = max(
                0, self._workflow_output_tokens.get(wf_key, 0) + out_delta
            )
            self._project_cost_usd[proj_key] = max(
                Decimal("0"), self._project_cost_usd.get(proj_key, Decimal("0")) + cost_delta
            )
            self._monthly_cost_usd[existing.workspace_id] = max(
                Decimal("0"),
                self._monthly_cost_usd.get(existing.workspace_id, Decimal("0")) + cost_delta,
            )
            return actual_usage

    def snapshot(
        self,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str,
    ) -> BudgetSnapshot:
        wf_key = (workspace_id, workflow_id)
        proj_key = (workspace_id, project_id)
        with self._lock:
            return BudgetSnapshot(
                workflow_calls=self._workflow_calls.get(wf_key, 0),
                workflow_input_tokens=self._workflow_input_tokens.get(wf_key, 0),
                workflow_output_tokens=self._workflow_output_tokens.get(wf_key, 0),
                project_cost_usd=self._project_cost_usd.get(proj_key, Decimal("0")),
                monthly_cost_usd=self._monthly_cost_usd.get(workspace_id, Decimal("0")),
                in_flight_calls=len(self._held_slots),
            )
