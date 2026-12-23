"""Metadata-only AI audit event sinks (zero prompts, responses, dataset values, or secrets)."""

from __future__ import annotations

import threading
from typing import Protocol

from analystflow.ai.schemas.contracts import AIAuditRecord
from analystflow.core.logging import get_logger

_logger = get_logger("analystflow.ai.gateway")


class AIAuditSink(Protocol):
    """Port interface for emitting non-sensitive AI gateway audit metadata."""

    def record(self, event: AIAuditRecord) -> None: ...


class InMemoryAIAuditSink:
    """Thread-safe in-memory metadata-only audit sink for local/test inspection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: list[AIAuditRecord] = []

    def record(self, event: AIAuditRecord) -> None:
        with self._lock:
            self._events.append(event)

    @property
    def events(self) -> tuple[AIAuditRecord, ...]:
        with self._lock:
            return tuple(self._events)


class StructuredLogAIAuditSink:
    """Structured console logger emitting strictly metadata-only AI gateway fields."""

    def record(self, event: AIAuditRecord) -> None:
        _logger.info(
            "ai_gateway_invocation",
            audit_id=event.audit_id,
            request_id=event.request_id,
            workspace_id=event.workspace_id,
            project_id=event.project_id,
            workflow_id=event.workflow_id,
            actor_user_id=event.actor_user_id,
            purpose=event.purpose.value,
            prompt_version=event.prompt_version,
            provider=event.provider,
            model=event.model,
            policy_version=event.policy_version,
            classification=event.highest_classification.value,
            decision=event.decision,
            denial_reason=event.denial_reason,
            input_tokens=event.input_tokens,
            output_tokens=event.output_tokens,
            estimated_cost_usd=str(event.estimated_cost_usd),
            duration_ms=round(event.duration_ms, 2),
            outcome=event.outcome,
            error_code=event.error_code,
        )


class CompositeAIAuditSink:
    """Fan out metadata-only AI audit records to multiple sinks."""

    def __init__(self, sinks: tuple[AIAuditSink, ...]) -> None:
        self._sinks = sinks

    def record(self, event: AIAuditRecord) -> None:
        for sink in self._sinks:
            sink.record(event)
