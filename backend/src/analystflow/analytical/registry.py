"""Controlled deterministic analytical tool registry and lifecycle guards."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from analystflow.analytical.catalog import PLANNED_ANALYTICAL_CATALOG
from analystflow.analytical.contracts import (
    LIFECYCLE_ORDER,
    EligibilityResult,
    EligibilityStatus,
    ExecutionRequest,
    ExecutionResult,
    ReleaseScope,
    ToolDescriptor,
    ToolLifecycle,
)

ToolHandler = Callable[[ExecutionRequest], ExecutionResult]


class RegistryError(Exception):
    """Base error for controlled analytical registry operations."""


class DuplicateToolRegistrationError(RegistryError):
    """Raised when registering an already-registered `(tool_id, version)` pair."""


class UnknownToolError(RegistryError):
    """Raised when looking up an unregistered tool identifier."""


class UnsupportedToolVersionError(RegistryError):
    """Raised when looking up an unregistered version of a registered tool."""


class ToolLifecycleTransitionError(RegistryError):
    """Raised when attempting an invalid lifecycle promotion or attachment."""


class ToolExecutionBlockedError(RegistryError):
    """Raised when invoking a planned, disabled, or out-of-scope analytical tool."""


@dataclass(frozen=True, slots=True)
class RegisteredToolEntry:
    """Internal immutable registry slot pairing metadata with optional validated callable."""

    descriptor: ToolDescriptor
    handler: ToolHandler | None = None


class AnalyticalToolRegistry:
    """Deterministic registry forbidding dynamic imports, unvalidated promotion, and scope leaks.

    In Phase 4.1, `get_default_analytical_registry()` holds the `87` declarative `PLANNED`
    descriptors with zero attached callables and zero `ENABLED` production tools.
    """

    def __init__(self, *, locked: bool = False) -> None:
        self._entries: dict[tuple[str, str], RegisteredToolEntry] = {}
        self._locked = locked

    def freeze(self) -> None:
        """Lock this registry against further registrations or lifecycle promotions."""
        self._locked = True

    def register(
        self,
        descriptor: ToolDescriptor,
        *,
        handler: ToolHandler | None = None,
    ) -> None:
        """Register an immutable `(tool_id, version)` descriptor and optional typed callable."""
        if self._locked:
            raise ToolLifecycleTransitionError(
                "Registry is frozen; cannot register additional analytical tools."
            )
        key = (descriptor.tool_id, descriptor.version)
        if key in self._entries:
            raise DuplicateToolRegistrationError(
                f"Duplicate analytical tool registration for "
                f"{descriptor.tool_id}@{descriptor.version}."
            )
        if descriptor.lifecycle == ToolLifecycle.PLANNED and handler is not None:
            raise ToolLifecycleTransitionError(
                "Planned tools cannot attach executable handlers before implementation."
            )
        if descriptor.lifecycle != ToolLifecycle.PLANNED and handler is None:
            raise ToolLifecycleTransitionError(
                f"Tool {descriptor.tool_id}@{descriptor.version} with lifecycle "
                f"{descriptor.lifecycle.value!r} requires an explicit callable handler."
            )
        if handler is not None and not callable(handler):
            raise ToolLifecycleTransitionError("Registered handler must be callable.")
        self._entries[key] = RegisteredToolEntry(descriptor=descriptor, handler=handler)

    def promote_lifecycle(
        self,
        tool_id: str,
        version: str,
        target: ToolLifecycle,
        *,
        handler: ToolHandler | None = None,
        validation_evidence_ref: str | None = None,
        authorization_ref: str | None = None,
    ) -> ToolDescriptor:
        """Advance a registered tool strictly one ordered stage with explicit evidence."""
        if self._locked:
            raise ToolLifecycleTransitionError(
                "Registry is frozen; production catalog tools cannot be promoted at runtime."
            )
        entry = self._get_entry(tool_id, version)
        current = entry.descriptor.lifecycle
        if LIFECYCLE_ORDER[target] != LIFECYCLE_ORDER[current] + 1:
            raise ToolLifecycleTransitionError(
                f"Invalid lifecycle transition for {tool_id}@{version}: "
                f"{current.value} -> {target.value}."
            )
        resolved_handler = handler if handler is not None else entry.handler
        if target != ToolLifecycle.PLANNED and resolved_handler is None:
            raise ToolLifecycleTransitionError(
                f"Cannot promote {tool_id}@{version} to {target.value} without a callable handler."
            )
        if target == ToolLifecycle.VALIDATED and (
            not validation_evidence_ref or not validation_evidence_ref.strip()
        ):
            raise ToolLifecycleTransitionError(
                "Promoting to 'validated' requires explicit validation_evidence_ref."
            )
        if target == ToolLifecycle.ENABLED and (
            not authorization_ref or not authorization_ref.strip()
        ):
            raise ToolLifecycleTransitionError(
                "Promoting to 'enabled' requires explicit authorization_ref."
            )
        updated = entry.descriptor.model_copy(update={"lifecycle": target})
        self._entries[(tool_id, version)] = RegisteredToolEntry(
            descriptor=updated,
            handler=resolved_handler,
        )
        return updated

    def _get_entry(self, tool_id: str, version: str) -> RegisteredToolEntry:
        matching_versions = [
            entry for (tid, _ver), entry in self._entries.items() if tid == tool_id
        ]
        if not matching_versions:
            raise UnknownToolError(f"Unknown analytical tool {tool_id!r}.")
        entry = self._entries.get((tool_id, version))
        if entry is None:
            raise UnsupportedToolVersionError(
                f"Unsupported version {version!r} for registered tool {tool_id!r}."
            )
        return entry

    def get_descriptor(self, tool_id: str, version: str = "1.0.0") -> ToolDescriptor:
        """Return immutable descriptor for exact `(tool_id, version)` or fail closed."""
        return self._get_entry(tool_id, version).descriptor

    def list_tools(
        self,
        *,
        lifecycle: ToolLifecycle | None = None,
        release_scope: ReleaseScope | None = None,
    ) -> tuple[ToolDescriptor, ...]:
        """Return deterministic sorted catalog entries matching optional filters."""
        items = [
            entry.descriptor
            for entry in self._entries.values()
            if (lifecycle is None or entry.descriptor.lifecycle == lifecycle)
            and (release_scope is None or entry.descriptor.release_scope == release_scope)
        ]
        items.sort(key=lambda d: (d.tool_id, d.version))
        return tuple(items)

    def list_ai_proposable_tools(
        self,
        *,
        authorized_scopes: frozenset[ReleaseScope] = frozenset({ReleaseScope.CORE_MVP}),
        authorized_conditional_tools: frozenset[str] = frozenset(),
    ) -> tuple[ToolDescriptor, ...]:
        """AI may propose ONLY `enabled` tools within active release authorization."""
        items = [
            entry.descriptor
            for entry in self._entries.values()
            if entry.descriptor.lifecycle == ToolLifecycle.ENABLED
            and self._is_scope_authorized(
                entry.descriptor,
                authorized_scopes=authorized_scopes,
                authorized_conditional_tools=authorized_conditional_tools,
            )
        ]
        items.sort(key=lambda d: (d.tool_id, d.version))
        return tuple(items)

    @staticmethod
    def _is_scope_authorized(
        descriptor: ToolDescriptor,
        *,
        authorized_scopes: frozenset[ReleaseScope],
        authorized_conditional_tools: frozenset[str],
    ) -> bool:
        if descriptor.release_scope == ReleaseScope.LATER:
            return False
        if descriptor.release_scope == ReleaseScope.CORE_MVP:
            return ReleaseScope.CORE_MVP in authorized_scopes
        return (
            ReleaseScope.CONDITIONAL_V1 in authorized_scopes
            and descriptor.tool_id in authorized_conditional_tools
        )

    def check_eligibility(self, request: ExecutionRequest) -> EligibilityResult:
        """Evaluate lifecycle, release scope, and governance prerequisites without executing."""
        descriptor = self.get_descriptor(request.tool_id, request.version)
        reasons: list[str] = []
        blocked_lifecycle = descriptor.lifecycle != ToolLifecycle.ENABLED
        blocked_scope = not self._is_scope_authorized(
            descriptor,
            authorized_scopes=request.context.authorized_scopes,
            authorized_conditional_tools=request.context.authorized_conditional_tools,
        )
        if blocked_lifecycle:
            reasons.append(
                f"Tool lifecycle is {descriptor.lifecycle.value!r}; only 'enabled' tools may run."
            )
        if blocked_scope:
            reasons.append(
                f"Release scope {descriptor.release_scope.value!r} is disabled in active context."
            )
        if descriptor.resource_budget.deterministic_seed_required and request.seed is None:
            reasons.append("Deterministic seed is required for this analytical method.")

        if reasons:
            return EligibilityResult(
                tool_id=descriptor.tool_id,
                version=descriptor.version,
                status=EligibilityStatus.INELIGIBLE,
                reasons=tuple(reasons),
                required_gates=descriptor.required_gates,
                blocked_by_lifecycle=blocked_lifecycle,
                blocked_by_release_scope=blocked_scope,
            )

        status = (
            EligibilityStatus.REQUIRES_REVIEW
            if descriptor.required_gates
            else EligibilityStatus.ELIGIBLE
        )
        return EligibilityResult(
            tool_id=descriptor.tool_id,
            version=descriptor.version,
            status=status,
            reasons=(),
            required_gates=descriptor.required_gates,
            blocked_by_lifecycle=False,
            blocked_by_release_scope=False,
        )

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """Execute a registered, enabled, scope-authorized analytical callable synchronously."""
        entry = self._get_entry(request.tool_id, request.version)
        eligibility = self.check_eligibility(request)
        if eligibility.status == EligibilityStatus.INELIGIBLE:
            raise ToolExecutionBlockedError(
                f"Tool {request.tool_id}@{request.version} is ineligible: "
                + "; ".join(eligibility.reasons)
            )
        if entry.handler is None:
            raise ToolExecutionBlockedError(
                f"Tool {request.tool_id}@{request.version} has no bound callable handler."
            )
        return entry.handler(request)


def build_default_analytical_registry() -> AnalyticalToolRegistry:
    """Create the frozen Phase 4.1 registry containing all 87 planned catalog descriptors."""
    registry = AnalyticalToolRegistry()
    for descriptor in PLANNED_ANALYTICAL_CATALOG:
        registry.register(descriptor)
    registry.freeze()
    return registry
