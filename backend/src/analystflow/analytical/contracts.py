"""Typed contracts for analytical tool registration, eligibility, validation, and results."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

if TYPE_CHECKING:
    from analystflow.core.config import Settings

_TOOL_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*:[a-z][a-z0-9_]*$")
_SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")


class ToolCategory(StrEnum):
    """Canonical 11 analytical tool namespaces defined in ANALYTICAL_ENGINE.md."""

    INGESTION = "ingestion"
    PROFILE = "profile"
    PREPROCESSING = "preprocessing"
    DESCRIPTIVE = "descriptive"
    EDA = "eda"
    CORRELATION = "correlation"
    STATISTICS = "statistics"
    REGRESSION = "regression"
    BUSINESS = "business"
    ML = "ml"
    VISUALIZATION = "visualization"


class ToolLifecycle(StrEnum):
    """Ordered release lifecycle states: planned -> implemented -> validated -> enabled."""

    PLANNED = "planned"
    IMPLEMENTED = "implemented"
    VALIDATED = "validated"
    ENABLED = "enabled"


LIFECYCLE_ORDER: dict[ToolLifecycle, int] = {
    ToolLifecycle.PLANNED: 0,
    ToolLifecycle.IMPLEMENTED: 1,
    ToolLifecycle.VALIDATED: 2,
    ToolLifecycle.ENABLED: 3,
}


class ReleaseScope(StrEnum):
    """Phase 1/2 release scope classifications controlling capability availability."""

    CORE_MVP = "Core MVP"
    CONDITIONAL_V1 = "Conditional V1"
    LATER = "Later"


class RiskTier(StrEnum):
    """Human-governance risk tiers R0-R4 from HUMAN_GOVERNANCE.md."""

    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"


class ApprovalGate(StrEnum):
    """Mandatory human-in-the-loop governance gates G1-G4."""

    G1 = "G1"
    G2 = "G2"
    G3 = "G3"
    G4 = "G4"


class EligibilityStatus(StrEnum):
    """Structured pre-execution eligibility classification."""

    ELIGIBLE = "eligible"
    REQUIRES_REVIEW = "requires_review"
    INELIGIBLE = "ineligible"


class ExecutionStatus(StrEnum):
    """Computation execution lifecycle outcome (distinct from analytical validity)."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED_INELIGIBLE = "blocked_ineligible"
    CANCELLED = "cancelled"


class ValidationLevel(StrEnum):
    """Six validation levels enforced across analytical executions (FR-VAL-001..010)."""

    INPUT = "input"
    METHODOLOGY = "methodology"
    NUMERICAL = "numerical"
    CROSS_RESULT = "cross_result"
    INTERPRETATION = "interpretation"
    GOVERNANCE = "governance"


class ValidationSeverity(StrEnum):
    """Severity levels distinguishing non-blocking advisories from critical blocks."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AssumptionRule(BaseModel):
    """Declarative statistical or structural assumption verified during execution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=400)
    critical: bool = False


class EligibilityRule(BaseModel):
    """Declarative prerequisite checked before running a registered analytical method."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=400)
    min_sample_size: int | None = Field(default=None, ge=1)


class ResourceBudget(BaseModel):
    """Execution resource bounds mirroring central `Settings` defaults."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_concurrent_jobs: int = Field(default=1, ge=1)
    memory_budget_mib: int = Field(default=1024, ge=128)
    timeout_seconds: int = Field(default=120, ge=1)
    max_recoverable_retries: int = Field(default=2, ge=0)
    deterministic_seed_required: bool = False

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        is_model_training: bool = False,
        deterministic_seed_required: bool = False,
    ) -> ResourceBudget:
        """Build bounded resource defaults directly from authoritative `Settings`."""
        timeout = (
            settings.model_training_timeout_seconds
            if is_model_training
            else settings.standard_operation_timeout_seconds
        )
        return cls(
            max_concurrent_jobs=settings.max_concurrent_analytical_jobs,
            memory_budget_mib=settings.worker_memory_budget_mib,
            timeout_seconds=timeout,
            max_recoverable_retries=settings.max_automatic_recoverable_retries,
            deterministic_seed_required=deterministic_seed_required,
        )


def validate_tool_identifier(value: str) -> str:
    """Validate immutable `namespace:tool_name` format and namespace membership."""
    cleaned = value.strip()
    if not _TOOL_ID_PATTERN.match(cleaned):
        raise ValueError("Tool identifier must match lowercase 'namespace:tool_name' format.")
    namespace = cleaned.split(":", 1)[0]
    if namespace not in {c.value for c in ToolCategory}:
        raise ValueError(f"Unsupported tool namespace {namespace!r}.")
    return cleaned


def validate_tool_version(value: str) -> str:
    """Validate semantic version `MAJOR.MINOR.PATCH` string."""
    cleaned = value.strip()
    if not _SEMVER_PATTERN.match(cleaned):
        raise ValueError("Tool version must match semantic version 'MAJOR.MINOR.PATCH'.")
    return cleaned


class ToolDescriptor(BaseModel):
    """Immutable metadata contract for every cataloged or registered analytical tool."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: str
    version: str = "1.0.0"
    category: ToolCategory
    description: str = Field(min_length=1, max_length=500)
    release_scope: ReleaseScope
    lifecycle: ToolLifecycle = ToolLifecycle.PLANNED
    risk_tier: RiskTier = RiskTier.R0
    required_gates: tuple[ApprovalGate, ...] = ()
    requirement_refs: tuple[str, ...] = Field(min_length=1)
    validator_refs: tuple[str, ...] = ()
    benchmark_refs: tuple[str, ...] = ()
    eligibility_rules: tuple[EligibilityRule, ...] = ()
    assumption_rules: tuple[AssumptionRule, ...] = ()
    resource_budget: ResourceBudget = Field(default_factory=ResourceBudget)
    input_schema_name: str = Field(min_length=1, max_length=120)
    output_schema_name: str = Field(min_length=1, max_length=120)

    @field_validator("tool_id")
    @classmethod
    def _check_tool_id(cls, value: str) -> str:
        return validate_tool_identifier(value)

    @field_validator("version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return validate_tool_version(value)

    @model_validator(mode="after")
    def _check_namespace_alignment(self) -> ToolDescriptor:
        namespace = self.tool_id.split(":", 1)[0]
        if namespace != self.category.value:
            raise ValueError(
                f"Tool namespace {namespace!r} must match category {self.category.value!r}."
            )
        return self

    @property
    def is_executable(self) -> bool:
        """Only explicitly ENABLED tools may be proposed by AI or executed by workers."""
        return self.lifecycle == ToolLifecycle.ENABLED


class ExecutionContextBinding(BaseModel):
    """Server-authorized project/workflow/dataset scope attached to analytical requests."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: str = Field(min_length=1, max_length=64)
    workspace_id: str = Field(min_length=1, max_length=64)
    owner_user_id: str = Field(min_length=1, max_length=64)
    workflow_id: str = Field(min_length=1, max_length=64)
    execution_id: str = Field(min_length=1, max_length=64)
    dataset_version_id: str = Field(min_length=1, max_length=64)
    authorized_scopes: frozenset[ReleaseScope] = frozenset({ReleaseScope.CORE_MVP})
    authorized_conditional_tools: frozenset[str] = frozenset()


class ExecutionRequest(BaseModel):
    """Validated invocation request bound to a registered tool version and context."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: str
    version: str = "1.0.0"
    context: ExecutionContextBinding
    parameters: dict[str, Any] = Field(default_factory=dict)
    seed: int | None = Field(default=None, ge=0)

    @field_validator("tool_id")
    @classmethod
    def _check_tool_id(cls, value: str) -> str:
        return validate_tool_identifier(value)

    @field_validator("version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return validate_tool_version(value)


class EligibilityResult(BaseModel):
    """Outcome of pre-execution lifecycle, release-scope, and rule verification."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: str
    version: str
    status: EligibilityStatus
    reasons: tuple[str, ...] = ()
    required_gates: tuple[ApprovalGate, ...] = ()
    blocked_by_lifecycle: bool = False
    blocked_by_release_scope: bool = False

    @model_validator(mode="after")
    def _validate_status_coherence(self) -> EligibilityResult:
        if (self.blocked_by_lifecycle or self.blocked_by_release_scope) and (
            self.status != EligibilityStatus.INELIGIBLE
        ):
            raise ValueError(
                "EligibilityResult with blocked lifecycle or release scope must be INELIGIBLE."
            )
        if self.status == EligibilityStatus.ELIGIBLE and self.required_gates:
            raise ValueError(
                "EligibilityResult cannot be ELIGIBLE when mandatory human gates apply."
            )
        return self


class ValidationCheckOutcome(BaseModel):
    """Result of an individual analytical, structural, or governance check."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    check_code: str = Field(min_length=1, max_length=64)
    level: ValidationLevel
    severity: ValidationSeverity
    passed: bool
    message: str = Field(min_length=1, max_length=500)


class ValidationSummary(BaseModel):
    """Aggregated validation outcome enforcing non-waivable critical-failure blocking."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    checks: tuple[ValidationCheckOutcome, ...] = ()

    @property
    def has_critical_failure(self) -> bool:
        """Return True if any critical check failed (publication and G4 blocked)."""
        return any(
            (not item.passed) and item.severity == ValidationSeverity.CRITICAL
            for item in self.checks
        )

    @property
    def has_warnings(self) -> bool:
        """Return True when any warning-severity check was recorded."""
        return any(item.severity == ValidationSeverity.WARNING for item in self.checks)

    @property
    def analytical_valid(self) -> bool:
        """Return True only when checks exist and zero critical failures occurred."""
        return len(self.checks) > 0 and not self.has_critical_failure

    @property
    def publication_blocked(self) -> bool:
        """Critical validation failures or missing checks always block publication."""
        return not self.analytical_valid


class WarningItem(BaseModel):
    """Structured analytical caveat surfaced cleanly alongside computed metrics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=500)
    non_dismissible: bool = True


class UndefinedMetricExplanation(BaseModel):
    """Explicit explanation when an analytical value is undefined (`None` per ANA-013)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    metric_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=400)
    value: None = None


class ArtifactReference(BaseModel):
    """Reference to an external derived artifact produced by an analytical job."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_id: str = Field(min_length=1, max_length=64)
    media_type: str = Field(min_length=1, max_length=120)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)


class ReproducibilityMetadata(BaseModel):
    """Lineage metadata recorded for deterministic analytical outputs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    tool_id: str
    tool_version: str
    normalized_parameters: dict[str, Any] = Field(default_factory=dict)
    seed: int | None = Field(default=None, ge=0)
    code_revision: str = Field(min_length=1, max_length=64)
    uv_lock_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    executed_at_utc: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")

    @field_validator("tool_id")
    @classmethod
    def _check_tool_id(cls, value: str) -> str:
        return validate_tool_identifier(value)

    @field_validator("tool_version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return validate_tool_version(value)


GovernanceState = Literal["unapproved", "pending_gate", "approved", "blocked"]


class ExecutionResult(BaseModel):
    """Structured analytical result separating computation completion from validity & approval."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: str
    version: str
    execution_status: ExecutionStatus
    method_name: str = Field(min_length=1, max_length=160)
    valid_sample_count: int = Field(ge=0)
    values: dict[str, Any] = Field(default_factory=dict)
    units: dict[str, str] = Field(default_factory=dict)
    undefined_explanations: tuple[UndefinedMetricExplanation, ...] = ()
    warnings: tuple[WarningItem, ...] = ()
    validation: ValidationSummary
    governance_status: GovernanceState = "unapproved"
    artifact_refs: tuple[ArtifactReference, ...] = ()
    reproducibility: ReproducibilityMetadata

    @field_validator("tool_id")
    @classmethod
    def _check_tool_id(cls, value: str) -> str:
        return validate_tool_identifier(value)

    @field_validator("version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return validate_tool_version(value)

    @model_validator(mode="after")
    def _validate_governance_coherence(self) -> ExecutionResult:
        if self.reproducibility.tool_id != self.tool_id:
            raise ValueError("ExecutionResult tool_id must match reproducibility.tool_id.")
        if self.reproducibility.tool_version != self.version:
            raise ValueError("ExecutionResult version must match reproducibility.tool_version.")
        if self.governance_status == "approved":
            if self.execution_status != ExecutionStatus.SUCCEEDED:
                raise ValueError("Failed or incomplete executions cannot carry approved status.")
            if not self.validation.analytical_valid:
                raise ValueError(
                    "Executions without valid non-critical checks cannot carry approved status."
                )
        return self

    @property
    def analytical_valid(self) -> bool:
        """Whether mandatory analytical validation passed without critical failures."""
        return self.validation.analytical_valid

    @property
    def may_publish(self) -> bool:
        """Contract-level readiness only; never authorizes publication without DB G1-G4 state."""
        return (
            self.execution_status == ExecutionStatus.SUCCEEDED
            and self.analytical_valid
            and self.governance_status == "approved"
        )
