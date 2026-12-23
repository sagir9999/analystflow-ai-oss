"""Provider-neutral AI port and offline deterministic mock provider (zero network)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Protocol

from analystflow.ai.prompts.framing import estimate_tokens
from analystflow.ai.schemas.contracts import (
    AIModelConfig,
    AIPurpose,
    FramedPromptEnvelope,
    ProviderInvocationResult,
)
from analystflow.core.config import Settings
from analystflow.core.errors import AIProviderNotAuthorizedError

MockResponder = Callable[[FramedPromptEnvelope, int], str]


class AIProviderPort(Protocol):
    """Framework-neutral AI provider abstraction supporting mock and future authorized adapters."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    @property
    def is_mock(self) -> bool: ...

    def invoke(
        self,
        envelope: FramedPromptEnvelope,
        *,
        max_output_tokens: int,
        timeout_seconds: float,
    ) -> ProviderInvocationResult: ...


class DeterministicMockAIProvider:
    """Offline deterministic mock provider for local development, CI, and gateway tests.

    Guaranteed zero outbound network access and zero paid API consumption.
    """

    def __init__(
        self,
        *,
        model_name: str = "mock-deterministic-v1",
        responses: dict[tuple[AIPurpose, str], str] | None = None,
        default_response: str = '{"summary":"Mock deterministic response."}',
        responder: MockResponder | None = None,
        simulated_delay_seconds: float = 0.0,
        simulated_error: Exception | None = None,
        provider_request_prefix: str = "mock-req",
    ) -> None:
        self._model_name = model_name
        self._responses = dict(responses or {})
        self._default_response = default_response
        self._responder = responder
        self._simulated_delay_seconds = max(0.0, simulated_delay_seconds)
        self._simulated_error = simulated_error
        self._provider_request_prefix = provider_request_prefix
        self._lock = threading.Lock()
        self._call_count = 0

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def is_mock(self) -> bool:
        return True

    @property
    def call_count(self) -> int:
        with self._lock:
            return self._call_count

    def invoke(
        self,
        envelope: FramedPromptEnvelope,
        *,
        max_output_tokens: int,
        timeout_seconds: float,
    ) -> ProviderInvocationResult:
        started = time.perf_counter()
        with self._lock:
            self._call_count += 1
            call_seq = self._call_count

        if self._simulated_delay_seconds > 0.0:
            # Sleep bounded cooperatively by timeout + small margin to avoid lingering test threads.
            sleep_for = min(self._simulated_delay_seconds, max(0.0, timeout_seconds + 0.05))
            time.sleep(sleep_for)

        if self._simulated_error is not None:
            raise self._simulated_error

        if self._responder is not None:
            raw_text = self._responder(envelope, max_output_tokens)
        else:
            raw_text = self._responses.get(
                (envelope.purpose, envelope.prompt_version),
                self._default_response,
            )

        input_tokens = estimate_tokens(envelope.serialized_bytes)
        output_tokens = min(
            max_output_tokens,
            estimate_tokens(len(raw_text.encode("utf-8"))),
        )
        duration_ms = max(0.0, (time.perf_counter() - started) * 1000.0)
        return ProviderInvocationResult(
            raw_text=raw_text,
            provider=self.provider_name,
            model=self.model_name,
            provider_request_id=f"{self._provider_request_prefix}-{call_seq:04d}",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            duration_ms=duration_ms,
        )


def build_ai_provider(
    settings: Settings,
    *,
    model_config: AIModelConfig | None = None,
    mock_provider: DeterministicMockAIProvider | None = None,
) -> AIProviderPort:
    """Resolve an authorized AI provider; fails closed for any non-mock provider in Phase 5.1."""
    effective_config = model_config or AIModelConfig.from_settings(settings)
    if settings.ai_provider != "mock" or effective_config.provider != "mock":
        raise AIProviderNotAuthorizedError(
            "Live external AI providers are disabled in Phase 5.1; "
            "only deterministic 'mock' mode is authorized."
        )
    if effective_config.allow_live_external_calls:
        raise AIProviderNotAuthorizedError(
            "External live AI calls require separate Product Owner authorization "
            "and a reviewed provider adapter."
        )
    if mock_provider is not None:
        return mock_provider
    return DeterministicMockAIProvider(model_name=effective_config.model)
