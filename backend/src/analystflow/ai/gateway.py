"""Provider-neutral governed AI gateway (`Phase 5.1`).

Enforces in strict order before any provider call:
1. Deny-by-default authentication, account status, permission, and ownership authorization.
2. Fail-closed provider authorization (`mock` only unless separately authorized).
3. Deny-by-default privacy classification, secret/path scanning, and small-group guards.
4. Instruction/data-separated prompt framing (`NFR-SEC-010`, `AI-011`).
5. Atomic request-size, call, token, USD cost, and concurrency budget reservation.
6. Bounded-timeout provider execution with zero automatic retries on policy/validation failures.
7. Strict JSON + Pydantic structured-output validation + registered tool-allowlist verification.
8. Conservative budget reconciliation on timeout/unknown failure.
9. Metadata-only structured audit emission (zero raw prompts, responses, rows, or secrets).
"""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ValidationError

from analystflow.ai.audit import AIAuditSink, StructuredLogAIAuditSink
from analystflow.ai.budgets import AIBudgetLedger, InMemoryAIBudgetLedger, estimate_cost_usd
from analystflow.ai.privacy import PrivacyPolicy, evaluate_privacy_policy, sanitize_error_detail
from analystflow.ai.prompts.framing import build_framed_prompt, estimate_tokens
from analystflow.ai.providers.base import AIProviderPort, DeterministicMockAIProvider
from analystflow.ai.schemas.contracts import (
    AIAuditRecord,
    AIBudgetLimits,
    AIGatewayRequest,
    AIGatewayResponse,
    AIModelConfig,
    DataClassification,
    StructuredPlanDraft,
    TokenUsage,
    highest_classification,
)
from analystflow.analytical.contracts import ReleaseScope
from analystflow.analytical.engine.runner import AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS
from analystflow.analytical.registry import (
    AnalyticalToolRegistry,
    UnknownToolError,
    UnsupportedToolVersionError,
    build_default_analytical_registry,
)
from analystflow.core.errors import (
    AccountDisabledError,
    AIBudgetExceededError,
    AIOutputValidationError,
    AIPrivacyPolicyDeniedError,
    AIProviderError,
    AIProviderNotAuthorizedError,
    AIProviderTimeoutError,
    AppError,
    AuthenticationError,
    AuthorizationDeniedError,
)
from analystflow.domain.identity import AuthenticatedUser, ResourceOwnershipContext
from analystflow.services.authorization import require_authorized

_FORBIDDEN_CODE_KEYS: frozenset[str] = frozenset(
    {
        "sql",
        "query",
        "python",
        "python_code",
        "code",
        "script",
        "shell",
        "bash",
        "command",
        "cmd",
        "eval",
        "exec",
    }
)

_FORBIDDEN_SQL_EXEC_RE = re.compile(
    r"(?is)\b(?:drop\s+table|delete\s+from|insert\s+into|update\s+\w+\s+set|"
    r"alter\s+table|create\s+table|union\s+select|import\s+os|import\s+subprocess|"
    r"__import__|eval\s*\(|exec\s*\(|os\.system\s*\()"
)


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON object key '{key}' is forbidden.")
        result[key] = value
    return result


def _reject_non_finite_constant(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant '{token}' is forbidden.")


def _scan_payload_for_forbidden_code(value: Any, *, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            lowered_key = str(key).strip().lower()
            if lowered_key in _FORBIDDEN_CODE_KEYS:
                raise AIOutputValidationError(
                    f"AI output field '{lowered_key}' is forbidden (arbitrary code/SQL blocked)."
                )
            _scan_payload_for_forbidden_code(item, path=f"{path}.{key}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _scan_payload_for_forbidden_code(item, path=f"{path}[{idx}]")
    elif isinstance(value, str) and _FORBIDDEN_SQL_EXEC_RE.search(value):
        raise AIOutputValidationError(
            "AI output contains disallowed executable code or SQL directive patterns."
        )


def _validate_plan_draft_tools(
    plan: StructuredPlanDraft,
    *,
    tool_registry: AnalyticalToolRegistry,
    authorized_scopes: frozenset[ReleaseScope],
) -> None:
    allowed_ai_tools = {
        (desc.tool_id, desc.version)
        for desc in tool_registry.list_ai_proposable_tools(authorized_scopes=authorized_scopes)
    }
    step_ids: set[str] = set()
    for step in plan.steps:
        if step.step_id in step_ids:
            raise AIOutputValidationError(f"Duplicate step_id '{step.step_id}' in AI plan draft.")
        step_ids.add(step.step_id)

        if step.tool_id in AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS:
            raise AIOutputValidationError(
                f"Tool '{step.tool_id}' is Conditional V1 / disabled and cannot be proposed."
            )

        try:
            tool_registry.get_descriptor(step.tool_id, step.tool_version)
        except (UnknownToolError, UnsupportedToolVersionError) as exc:
            raise AIOutputValidationError(
                f"Tool '{step.tool_id}@{step.tool_version}' is not registered."
            ) from exc

        if (step.tool_id, step.tool_version) not in allowed_ai_tools:
            raise AIOutputValidationError(
                f"Tool '{step.tool_id}@{step.tool_version}' is not enabled for AI proposals."
            )

    for step in plan.steps:
        for dep in step.depends_on:
            if dep == step.step_id or dep not in step_ids:
                raise AIOutputValidationError(
                    f"Step '{step.step_id}' has invalid dependency '{dep}'."
                )


def validate_structured_output[OutputT: BaseModel](
    raw_text: str,
    output_model: type[OutputT],
    *,
    max_output_bytes: int,
    tool_registry: AnalyticalToolRegistry | None = None,
    authorized_scopes: frozenset[ReleaseScope] = frozenset({ReleaseScope.CORE_MVP}),
) -> OutputT:
    """Parse and strictly validate untrusted AI output JSON against schema and safety rules."""
    encoded_len = len(raw_text.encode("utf-8"))
    if encoded_len > max_output_bytes:
        raise AIOutputValidationError(
            f"AI output size ({encoded_len} bytes) exceeds limit ({max_output_bytes} bytes)."
        )

    try:
        parsed = json.loads(
            raw_text,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_non_finite_constant,
        )
    except (ValueError, json.JSONDecodeError) as exc:
        raise AIOutputValidationError("AI output is not valid strict JSON.") from exc

    if not isinstance(parsed, dict):
        raise AIOutputValidationError("AI structured output must be a JSON object.")

    _scan_payload_for_forbidden_code(parsed)

    try:
        validated = output_model.model_validate(parsed, strict=False)
    except ValidationError as exc:
        raise AIOutputValidationError(
            "AI output failed strict structured schema validation."
        ) from exc

    if isinstance(validated, StructuredPlanDraft):
        active_registry = tool_registry or build_default_analytical_registry()
        _validate_plan_draft_tools(
            validated,
            tool_registry=active_registry,
            authorized_scopes=authorized_scopes,
        )

    return validated


class GovernedAIGateway:
    """Single governed gateway mediating all AI provider calls, privacy, budgets, and audits."""

    def __init__(
        self,
        *,
        provider: AIProviderPort,
        model_config: AIModelConfig,
        budget_limits: AIBudgetLimits | None = None,
        budget_ledger: AIBudgetLedger | None = None,
        privacy_policy: PrivacyPolicy | None = None,
        audit_sink: AIAuditSink | None = None,
        tool_registry: AnalyticalToolRegistry | None = None,
        secret_values: tuple[str, ...] = (),
    ) -> None:
        if (
            model_config.provider != "mock"
            or model_config.allow_live_external_calls
            or not provider.is_mock
            or provider.provider_name != "mock"
            or not isinstance(provider, DeterministicMockAIProvider)
        ):
            raise AIProviderNotAuthorizedError(
                "External or unapproved AI providers cannot be bound in Phase 5.1; "
                "only DeterministicMockAIProvider in mock mode is authorized."
            )
        self._provider = provider
        self._model_config = model_config
        self._budget_limits = budget_limits or AIBudgetLimits()
        self._budget_ledger: AIBudgetLedger = budget_ledger or InMemoryAIBudgetLedger(
            self._budget_limits
        )
        self._privacy_policy = privacy_policy or PrivacyPolicy()
        self._audit_sink: AIAuditSink = audit_sink or StructuredLogAIAuditSink()
        self._tool_registry = tool_registry or build_default_analytical_registry()
        self._secret_values = secret_values

    @property
    def budget_ledger(self) -> AIBudgetLedger:
        return self._budget_ledger

    def _emit_audit(
        self,
        *,
        request: AIGatewayRequest,
        actor_user_id: str | None,
        classification: DataClassification,
        decision: str,
        outcome: str,
        denial_reason: str | None = None,
        error_code: str | None = None,
        usage: TokenUsage | None = None,
        duration_ms: float = 0.0,
    ) -> AIAuditRecord:
        record = AIAuditRecord(
            request_id=request.request_id,
            workspace_id=request.workspace_id,
            project_id=request.project_id,
            workflow_id=request.workflow_id,
            actor_user_id=actor_user_id,
            purpose=request.purpose,
            prompt_version=request.prompt_version,
            provider=self._model_config.provider,
            model=self._model_config.model,
            policy_version=self._privacy_policy.policy_version,
            highest_classification=classification,
            decision="allowed" if decision == "allowed" else "denied",
            denial_reason=(
                sanitize_error_detail(denial_reason, known_secrets=self._secret_values)
                if denial_reason is not None
                else None
            ),
            input_tokens=usage.input_tokens if usage is not None else 0,
            output_tokens=usage.output_tokens if usage is not None else 0,
            estimated_cost_usd=(usage.estimated_cost_usd if usage is not None else Decimal("0")),
            duration_ms=duration_ms,
            outcome=outcome,  # type: ignore[arg-type]
            error_code=error_code,
        )
        self._audit_sink.record(record)
        return record

    def invoke_structured[OutputT: BaseModel](
        self,
        *,
        user: AuthenticatedUser | None,
        request: AIGatewayRequest,
        output_model: type[OutputT],
    ) -> AIGatewayResponse[OutputT]:
        """Authorize, screen, budget, invoke, validate, and audit one structured AI request."""
        started = time.perf_counter()
        classification = highest_classification(request.context_items)
        actor_id = user.user_id if user is not None else None

        # 1. Explicit deny-by-default authorization & workspace/project ownership check.
        ownership = ResourceOwnershipContext(
            owner_user_id=request.owner_user_id,
            workspace_id=request.workspace_id,
            require_workspace_match=True,
        )
        try:
            require_authorized(user, request.required_permission, ownership=ownership)
        except (AuthenticationError, AccountDisabledError, AuthorizationDeniedError) as exc:
            self._emit_audit(
                request=request,
                actor_user_id=actor_id,
                classification=classification,
                decision="denied",
                outcome="denied",
                denial_reason=exc.code,
                error_code=exc.code,
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            raise

        # 2. Fail-closed provider authorization (`mock` only unless separately authorized).
        if (
            self._model_config.provider != "mock"
            or not self._provider.is_mock
            or self._provider.provider_name != "mock"
            or not isinstance(self._provider, DeterministicMockAIProvider)
            or self._model_config.allow_live_external_calls
        ):
            self._emit_audit(
                request=request,
                actor_user_id=actor_id,
                classification=classification,
                decision="denied",
                outcome="denied",
                denial_reason="provider_not_authorized",
                error_code="AI_PROVIDER_NOT_AUTHORIZED",
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            raise AIProviderNotAuthorizedError(
                "External live AI provider calls are blocked until explicitly authorized."
            )

        # 3. Deny-by-default outbound privacy policy check.
        privacy_decision = evaluate_privacy_policy(request, policy=self._privacy_policy)
        if not privacy_decision.allowed:
            self._emit_audit(
                request=request,
                actor_user_id=actor_id,
                classification=classification,
                decision="denied",
                outcome="denied",
                denial_reason=privacy_decision.rule_code or "privacy_policy_denied",
                error_code="AI_PRIVACY_POLICY_DENIED",
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            raise AIPrivacyPolicyDeniedError(
                sanitize_error_detail(privacy_decision.reason, known_secrets=self._secret_values)
            )

        # 4. Instruction/data-separated prompt framing.
        envelope = build_framed_prompt(request)
        effective_max_output = min(
            request.requested_max_output_tokens,
            self._model_config.max_output_tokens,
        )
        estimated_in = max(
            estimate_tokens(envelope.serialized_bytes),
            request.expected_input_tokens or 0,
        )

        # 5. Atomic budget reservation (size, calls, tokens, USD cost, concurrency).
        try:
            reservation = self._budget_ledger.reserve(
                workspace_id=request.workspace_id,
                project_id=request.project_id,
                workflow_id=request.workflow_id,
                request_bytes=envelope.serialized_bytes,
                estimated_input_tokens=estimated_in,
                max_output_tokens=effective_max_output,
                input_cost_per_1k_tokens_usd=self._model_config.input_cost_per_1k_tokens_usd,
                output_cost_per_1k_tokens_usd=self._model_config.output_cost_per_1k_tokens_usd,
            )
        except AIBudgetExceededError as exc:
            self._emit_audit(
                request=request,
                actor_user_id=actor_id,
                classification=classification,
                decision="denied",
                outcome="budget_exceeded",
                denial_reason="budget_exceeded",
                error_code=exc.code,
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            raise

        # 6. Bounded-timeout provider call (zero automatic retries).
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(
                self._provider.invoke,
                envelope,
                max_output_tokens=effective_max_output,
                timeout_seconds=self._model_config.timeout_seconds,
            )
            try:
                raw_result = future.result(timeout=self._model_config.timeout_seconds)
            except FuturesTimeoutError as exc:
                usage = self._budget_ledger.reconcile(
                    reservation,
                    actual_usage=None,
                    retain_reservation_on_unknown=True,
                    release_concurrency_slot=False,
                )
                # Hold the concurrency slot until the background worker actually terminates so
                # timed-out invocations cannot accumulate overlapping executions.
                future.add_done_callback(
                    lambda _fut: self._budget_ledger.release_slot(reservation.reservation_id)
                )
                self._emit_audit(
                    request=request,
                    actor_user_id=actor_id,
                    classification=classification,
                    decision="allowed",
                    outcome="timeout",
                    error_code="AI_PROVIDER_TIMEOUT",
                    usage=usage,
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                )
                raise AIProviderTimeoutError(
                    "AI provider call timed out; reservation retained conservatively."
                ) from exc
            except AppError:
                usage = self._budget_ledger.reconcile(
                    reservation,
                    actual_usage=None,
                    retain_reservation_on_unknown=True,
                )
                self._emit_audit(
                    request=request,
                    actor_user_id=actor_id,
                    classification=classification,
                    decision="allowed",
                    outcome="provider_error",
                    error_code="AI_PROVIDER_ERROR",
                    usage=usage,
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                )
                raise
            except Exception as exc:
                usage = self._budget_ledger.reconcile(
                    reservation,
                    actual_usage=None,
                    retain_reservation_on_unknown=True,
                )
                self._emit_audit(
                    request=request,
                    actor_user_id=actor_id,
                    classification=classification,
                    decision="allowed",
                    outcome="provider_error",
                    error_code="AI_PROVIDER_ERROR",
                    usage=usage,
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                )
                raise AIProviderError("AI provider invocation failed safely.") from exc
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

        # 7. Compute actual usage & reconcile budget (even if output fails validation).
        actual_cost = estimate_cost_usd(
            input_tokens=raw_result.input_tokens,
            output_tokens=raw_result.output_tokens,
            input_cost_per_1k_tokens_usd=self._model_config.input_cost_per_1k_tokens_usd,
            output_cost_per_1k_tokens_usd=self._model_config.output_cost_per_1k_tokens_usd,
        )
        reconciled_usage = self._budget_ledger.reconcile(
            reservation,
            actual_usage=TokenUsage(
                input_tokens=raw_result.input_tokens,
                output_tokens=raw_result.output_tokens,
                estimated_cost_usd=actual_cost,
                usage_estimated=False,
            ),
            retain_reservation_on_unknown=True,
        )

        # 8. Strict structured-output + safety + registered tool-allowlist validation.
        try:
            validated_output = validate_structured_output(
                raw_result.raw_text,
                output_model,
                max_output_bytes=self._budget_limits.max_output_bytes,
                tool_registry=self._tool_registry,
            )
        except AIOutputValidationError as exc:
            self._emit_audit(
                request=request,
                actor_user_id=actor_id,
                classification=classification,
                decision="allowed",
                outcome="invalid_output",
                error_code=exc.code,
                usage=reconciled_usage,
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            raise

        # 9. Emit metadata-only audit event and return typed non-authoritative response.
        duration_ms = max(0.0, (time.perf_counter() - started) * 1000.0)
        audit_record = self._emit_audit(
            request=request,
            actor_user_id=actor_id,
            classification=classification,
            decision="allowed",
            outcome="succeeded",
            usage=reconciled_usage,
            duration_ms=duration_ms,
        )
        return AIGatewayResponse(
            request_id=request.request_id,
            purpose=request.purpose,
            provider=raw_result.provider,
            model=raw_result.model,
            prompt_version=request.prompt_version,
            policy_version=self._privacy_policy.policy_version,
            output=validated_output,
            usage=reconciled_usage,
            duration_ms=duration_ms,
            audit_id=audit_record.audit_id,
            is_mock=self._provider.is_mock,
        )

    def invoke_with_external_reservation[OutputT: BaseModel](
        self,
        *,
        user: AuthenticatedUser | None,
        request: AIGatewayRequest,
        output_model: type[OutputT],
        on_timeout_slot_release: Any = None,
    ) -> tuple[OutputT | None, str, str | None, TokenUsage | None, float, bool]:
        """Run framing, mock invocation, timeout guard, and strict validation outside DB tx.

        Returns `(validated_output, outcome, error_code, actual_usage, duration_ms, slot_released)`.
        The caller owns durable DB reservation (before) and reconciliation (after) so NO write
        transaction is ever held open during provider invocation.
        """
        started = time.perf_counter()
        ownership = ResourceOwnershipContext(
            owner_user_id=request.owner_user_id,
            workspace_id=request.workspace_id,
            require_workspace_match=True,
        )
        require_authorized(user, request.required_permission, ownership=ownership)

        if (
            self._model_config.provider != "mock"
            or not self._provider.is_mock
            or self._provider.provider_name != "mock"
            or not isinstance(self._provider, DeterministicMockAIProvider)
            or self._model_config.allow_live_external_calls
        ):
            raise AIProviderNotAuthorizedError(
                "External live AI provider calls are blocked until explicitly authorized."
            )

        privacy_decision = evaluate_privacy_policy(request, policy=self._privacy_policy)
        if not privacy_decision.allowed:
            raise AIPrivacyPolicyDeniedError(
                sanitize_error_detail(privacy_decision.reason, known_secrets=self._secret_values)
            )

        envelope = build_framed_prompt(request)
        effective_max_output = min(
            request.requested_max_output_tokens,
            self._model_config.max_output_tokens,
        )

        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(
                self._provider.invoke,
                envelope,
                max_output_tokens=effective_max_output,
                timeout_seconds=self._model_config.timeout_seconds,
            )
            try:
                raw_result = future.result(timeout=self._model_config.timeout_seconds)
            except FuturesTimeoutError:
                if callable(on_timeout_slot_release):
                    future.add_done_callback(lambda _fut: on_timeout_slot_release())
                duration_ms = max(0.0, (time.perf_counter() - started) * 1000.0)
                return None, "timeout", "AI_PROVIDER_TIMEOUT", None, duration_ms, False
            except Exception:
                duration_ms = max(0.0, (time.perf_counter() - started) * 1000.0)
                return None, "provider_error", "AI_PROVIDER_ERROR", None, duration_ms, True
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

        actual_cost = estimate_cost_usd(
            input_tokens=raw_result.input_tokens,
            output_tokens=raw_result.output_tokens,
            input_cost_per_1k_tokens_usd=self._model_config.input_cost_per_1k_tokens_usd,
            output_cost_per_1k_tokens_usd=self._model_config.output_cost_per_1k_tokens_usd,
        )
        actual_usage = TokenUsage(
            input_tokens=raw_result.input_tokens,
            output_tokens=raw_result.output_tokens,
            estimated_cost_usd=actual_cost,
            usage_estimated=False,
        )
        duration_ms = max(0.0, (time.perf_counter() - started) * 1000.0)
        try:
            validated_output = validate_structured_output(
                raw_result.raw_text,
                output_model,
                max_output_bytes=self._budget_limits.max_output_bytes,
                tool_registry=self._tool_registry,
            )
        except AIOutputValidationError:
            return (
                None,
                "invalid_output",
                "AI_OUTPUT_VALIDATION_FAILED",
                actual_usage,
                duration_ms,
                True,
            )

        return validated_output, "succeeded", None, actual_usage, duration_ms, True
