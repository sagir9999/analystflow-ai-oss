"""Unit and security contract tests for the Phase 4.1 analytical foundation."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from analystflow.analytical import (
    PLANNED_ANALYTICAL_CATALOG,
    AnalyticalToolRegistry,
    ApprovalGate,
    DuplicateToolRegistrationError,
    EligibilityResult,
    EligibilityStatus,
    ExecutionContextBinding,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    NonFiniteNumberError,
    NumericalTolerancePolicy,
    ReleaseScope,
    ReproducibilityMetadata,
    ResourceBudget,
    RiskTier,
    ToolCategory,
    ToolDescriptor,
    ToolExecutionBlockedError,
    ToolLifecycle,
    ToolLifecycleTransitionError,
    UndefinedMetricExplanation,
    UnknownToolError,
    UnsupportedNumericalValueError,
    UnsupportedToolVersionError,
    ValidationCheckOutcome,
    ValidationLevel,
    ValidationSeverity,
    ValidationSummary,
    WarningItem,
    build_default_analytical_registry,
    dumps_json_strict,
    format_utc_timestamp,
    sanitize_exact_count,
    sanitize_json_value,
)
from analystflow.core.config import Settings, get_repo_root

pytestmark = [pytest.mark.unit]


def _sample_context(*, include_conditional: bool = False) -> ExecutionContextBinding:
    scopes = (
        frozenset({ReleaseScope.CORE_MVP, ReleaseScope.CONDITIONAL_V1})
        if include_conditional
        else frozenset({ReleaseScope.CORE_MVP})
    )
    return ExecutionContextBinding(
        project_id="11111111-1111-1111-1111-111111111111",
        workspace_id="00000000-0000-0000-0000-000000000001",
        owner_user_id="00000000-0000-0000-0000-000000000001",
        workflow_id="22222222-2222-2222-2222-222222222222",
        execution_id="33333333-3333-3333-3333-333333333333",
        dataset_version_id="44444444-4444-4444-4444-444444444444",
        authorized_scopes=scopes,
    )


def _sample_repro(tool_id: str = "descriptive:mean") -> ReproducibilityMetadata:
    return ReproducibilityMetadata(
        dataset_sha256="a" * 64,
        tool_id=tool_id,
        tool_version="1.0.0",
        normalized_parameters={"column": "revenue"},
        seed=None,
        code_revision="0000000000000000000000000000000000000001",
        uv_lock_sha256="b" * 64,
        executed_at_utc="2026-12-10T06:45:00.000000Z",
    )


@pytest.mark.contract
def test_planned_catalog_matches_approved_87_tool_inventory() -> None:
    """Verify exact 87-tool parity (55 Core MVP, 32 Conditional V1) against ANALYTICAL_ENGINE.md."""
    doc_path = get_repo_root() / "docs" / "architecture" / "ANALYTICAL_ENGINE.md"
    doc_text = doc_path.read_text(encoding="utf-8")
    doc_rows = re.findall(
        r"^\| `([a-z]+:[a-z0-9_]+)` \| [^|]+ \| (Core MVP|Conditional V1) \|",
        doc_text,
        flags=re.M,
    )
    assert len(doc_rows) == 87

    catalog_map = {item.tool_id: item for item in PLANNED_ANALYTICAL_CATALOG}
    assert len(catalog_map) == 87
    assert [(item.tool_id, item.release_scope.value) for item in PLANNED_ANALYTICAL_CATALOG] == (
        doc_rows
    )
    core_count = sum(
        1 for item in PLANNED_ANALYTICAL_CATALOG if item.release_scope == ReleaseScope.CORE_MVP
    )
    cond_count = sum(
        1
        for item in PLANNED_ANALYTICAL_CATALOG
        if item.release_scope == ReleaseScope.CONDITIONAL_V1
    )
    assert core_count == 55
    assert cond_count == 32
    assert all(item.lifecycle == ToolLifecycle.PLANNED for item in PLANNED_ANALYTICAL_CATALOG)
    assert all(not item.is_executable for item in PLANNED_ANALYTICAL_CATALOG)


@pytest.mark.security
@pytest.mark.regression
def test_default_registry_blocks_all_planned_tools_and_conditional_scope() -> None:
    """Verify default Phase 4.1 registry has zero enabled tools and blocks execution."""
    registry = build_default_analytical_registry()
    assert len(registry.list_tools()) == 87
    assert registry.list_tools(lifecycle=ToolLifecycle.ENABLED) == ()
    assert registry.list_ai_proposable_tools() == ()

    for cond_tool in (
        "business:contribution",
        "business:variance_analysis",
        "business:pareto_analysis",
    ):
        desc = registry.get_descriptor(cond_tool)
        assert desc.release_scope == ReleaseScope.CONDITIONAL_V1
        eligibility = registry.check_eligibility(
            ExecutionRequest(tool_id=cond_tool, context=_sample_context())
        )
        assert eligibility.status == EligibilityStatus.INELIGIBLE
        assert eligibility.blocked_by_lifecycle is True
        assert eligibility.blocked_by_release_scope is True

    with pytest.raises(ToolExecutionBlockedError, match="ineligible"):
        registry.execute(ExecutionRequest(tool_id="descriptive:mean", context=_sample_context()))


@pytest.mark.security
def test_registry_enforces_ordered_lifecycle_and_scope_gates() -> None:
    """Verify duplicate rejection, unknown errors, ordered lifecycle, and scope checks."""
    registry = AnalyticalToolRegistry()
    descriptor = ToolDescriptor(
        tool_id="descriptive:mean",
        version="1.0.0",
        category=ToolCategory.DESCRIPTIVE,
        description="Synthetic test descriptive mean contract.",
        release_scope=ReleaseScope.CORE_MVP,
        lifecycle=ToolLifecycle.PLANNED,
        risk_tier=RiskTier.R2,
        required_gates=(ApprovalGate.G1,),
        requirement_refs=("FR-ANA-001",),
        input_schema_name="MeanInput",
        output_schema_name="MeanOutput",
    )

    def _handler(req: ExecutionRequest) -> ExecutionResult:
        return ExecutionResult(
            tool_id=req.tool_id,
            version=req.version,
            execution_status=ExecutionStatus.SUCCEEDED,
            method_name="Arithmetic mean",
            valid_sample_count=3,
            values={"mean": 20.0},
            units={"mean": "USD"},
            validation=ValidationSummary(
                checks=(
                    ValidationCheckOutcome(
                        check_code="VAL-INPUT-01",
                        level=ValidationLevel.INPUT,
                        severity=ValidationSeverity.INFO,
                        passed=True,
                        message="Numeric input confirmed.",
                    ),
                )
            ),
            governance_status="pending_gate",
            reproducibility=_sample_repro(req.tool_id),
        )

    with pytest.raises(ToolLifecycleTransitionError, match="Planned tools cannot attach"):
        registry.register(descriptor, handler=_handler)

    registry.register(descriptor)
    with pytest.raises(DuplicateToolRegistrationError):
        registry.register(descriptor)
    with pytest.raises(UnknownToolError):
        registry.get_descriptor("descriptive:missing_tool")
    with pytest.raises(UnsupportedToolVersionError):
        registry.get_descriptor("descriptive:mean", "2.0.0")

    # Skipping from PLANNED straight to ENABLED is forbidden.
    with pytest.raises(ToolLifecycleTransitionError, match="Invalid lifecycle transition"):
        registry.promote_lifecycle(
            "descriptive:mean", "1.0.0", ToolLifecycle.ENABLED, handler=_handler
        )

    # Promoting to IMPLEMENTED still keeps AI proposal & execution blocked.
    implemented = registry.promote_lifecycle(
        "descriptive:mean", "1.0.0", ToolLifecycle.IMPLEMENTED, handler=_handler
    )
    assert implemented.lifecycle == ToolLifecycle.IMPLEMENTED
    assert registry.list_ai_proposable_tools() == ()
    with pytest.raises(ToolExecutionBlockedError):
        registry.execute(ExecutionRequest(tool_id="descriptive:mean", context=_sample_context()))

    # Promoting IMPLEMENTED -> VALIDATED -> ENABLED requires explicit evidence and authorization.
    with pytest.raises(ToolLifecycleTransitionError, match="validation_evidence_ref"):
        registry.promote_lifecycle("descriptive:mean", "1.0.0", ToolLifecycle.VALIDATED)
    registry.promote_lifecycle(
        "descriptive:mean",
        "1.0.0",
        ToolLifecycle.VALIDATED,
        validation_evidence_ref="BENCH-TEST-01",
    )
    assert registry.list_ai_proposable_tools() == ()
    with pytest.raises(ToolLifecycleTransitionError, match="authorization_ref"):
        registry.promote_lifecycle("descriptive:mean", "1.0.0", ToolLifecycle.ENABLED)
    registry.promote_lifecycle(
        "descriptive:mean",
        "1.0.0",
        ToolLifecycle.ENABLED,
        authorization_ref="TEST-AUTH-01",
    )
    assert len(registry.list_ai_proposable_tools()) == 1

    # Default catalog registry is frozen and descriptor metadata cannot be mutated externally.
    default_reg = build_default_analytical_registry()
    with pytest.raises(ToolLifecycleTransitionError, match="frozen"):
        default_reg.promote_lifecycle(
            "descriptive:mean", "1.0.0", ToolLifecycle.IMPLEMENTED, handler=_handler
        )
    with pytest.raises(ValidationError):
        implemented.lifecycle = ToolLifecycle.ENABLED  # type: ignore[misc]

    eligibility = registry.check_eligibility(
        ExecutionRequest(tool_id="descriptive:mean", context=_sample_context())
    )
    assert eligibility.status == EligibilityStatus.REQUIRES_REVIEW
    assert eligibility.required_gates == (ApprovalGate.G1,)

    result = registry.execute(
        ExecutionRequest(tool_id="descriptive:mean", context=_sample_context())
    )
    assert result.execution_status == ExecutionStatus.SUCCEEDED
    assert result.analytical_valid is True
    assert result.may_publish is False  # human G1/G3 governance remains unapproved


@pytest.mark.security
def test_execution_result_never_allows_critical_failure_publication() -> None:
    """Critical validation failures block publication even if governance claims approval."""
    failed_summary = ValidationSummary(
        checks=(
            ValidationCheckOutcome(
                check_code="VAL-NUM-NAN",
                level=ValidationLevel.NUMERICAL,
                severity=ValidationSeverity.CRITICAL,
                passed=False,
                message="Non-finite result detected.",
            ),
        )
    )
    assert failed_summary.has_critical_failure is True
    assert failed_summary.analytical_valid is False
    assert failed_summary.publication_blocked is True

    # Inconsistent contract states combining failed/unvalidated output with approval are rejected.
    with pytest.raises(ValidationError, match="critical checks"):
        ExecutionResult(
            tool_id="descriptive:skewness",
            version="1.0.0",
            execution_status=ExecutionStatus.SUCCEEDED,
            method_name="Sample skewness",
            valid_sample_count=5,
            values={"skewness": None},
            validation=failed_summary,
            governance_status="approved",
            reproducibility=_sample_repro("descriptive:skewness"),
        )
    with pytest.raises(ValidationError, match="blocked lifecycle or release scope"):
        EligibilityResult(
            tool_id="descriptive:mean",
            version="1.0.0",
            status=EligibilityStatus.ELIGIBLE,
            blocked_by_lifecycle=True,
        )
    with pytest.raises(ValidationError, match="mandatory human gates"):
        EligibilityResult(
            tool_id="descriptive:mean",
            version="1.0.0",
            status=EligibilityStatus.ELIGIBLE,
            required_gates=(ApprovalGate.G1,),
        )

    result = ExecutionResult(
        tool_id="descriptive:skewness",
        version="1.0.0",
        execution_status=ExecutionStatus.SUCCEEDED,
        method_name="Sample skewness",
        valid_sample_count=5,
        values={"skewness": None},
        undefined_explanations=(
            UndefinedMetricExplanation(
                metric_name="skewness",
                reason="Zero variance input yields undefined skewness.",
            ),
        ),
        warnings=(
            WarningItem(
                code="ZERO_VARIANCE",
                message="Input values are constant; skewness is undefined.",
            ),
        ),
        validation=failed_summary,
        governance_status="blocked",
        reproducibility=_sample_repro("descriptive:skewness"),
    )
    assert result.analytical_valid is False
    assert result.may_publish is False
    assert ValidationSummary(checks=()).analytical_valid is False


def test_tool_descriptor_and_resource_budget_bind_settings_cleanly() -> None:
    """Verify invalid namespace/semver rejection and Settings-derived resource caps."""
    with pytest.raises(ValidationError):
        ToolDescriptor(
            tool_id="eda:mean",
            version="1.0.0",
            category=ToolCategory.DESCRIPTIVE,
            description="Namespace mismatch.",
            release_scope=ReleaseScope.CORE_MVP,
            requirement_refs=("FR-ANA-001",),
            input_schema_name="In",
            output_schema_name="Out",
        )
    with pytest.raises(ValidationError):
        ToolDescriptor(
            tool_id="descriptive:mean",
            version="v1",
            category=ToolCategory.DESCRIPTIVE,
            description="Bad semver.",
            release_scope=ReleaseScope.CORE_MVP,
            requirement_refs=("FR-ANA-001",),
            input_schema_name="In",
            output_schema_name="Out",
        )

    settings = Settings()
    std_budget = ResourceBudget.from_settings(settings)
    ml_budget = ResourceBudget.from_settings(
        settings, is_model_training=True, deterministic_seed_required=True
    )
    assert std_budget.max_concurrent_jobs == 1
    assert std_budget.memory_budget_mib == 1024
    assert std_budget.timeout_seconds == 120
    assert std_budget.max_recoverable_retries == 2
    assert ml_budget.timeout_seconds == 300
    assert ml_budget.deterministic_seed_required is True


@pytest.mark.regression
def test_numerical_serialization_and_utc_policies() -> None:
    """Verify missing/zero separation, non-finite rejection, Decimal, NumPy, and UTC format."""
    policy = NumericalTolerancePolicy()
    assert policy.exact_counts_require_equality is True
    assert policy.decimal_fields_preserve_precision is True

    # Missing (`None`) stays distinct from `0` and signed `-0.0` normalizes to `0.0`.
    sanitized = sanitize_json_value(
        {
            "missing_metric": None,
            "zero_int": 0,
            "neg_zero": -0.0,
            "decimal_zero": Decimal("-0.000"),
            "decimal_amount": Decimal("123.4500"),
            "np_count": np.int64(42),
            "np_ratio": np.float64(0.25),
            "np_flag": np.bool_(True),
            "timestamp": datetime(
                2026, 12, 10, 12, 30, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))
            ),
        }
    )
    assert sanitized == {
        "missing_metric": None,
        "zero_int": 0,
        "neg_zero": 0.0,
        "decimal_zero": "0",
        "decimal_amount": "123.45",
        "np_count": 42,
        "np_ratio": 0.25,
        "np_flag": True,
        "timestamp": "2026-12-10T07:00:00.000000Z",
    }
    assert type(sanitized["np_count"]) is int
    assert type(sanitized["np_ratio"]) is float
    assert type(sanitized["np_flag"]) is bool

    encoded = dumps_json_strict(sanitized)
    assert json.loads(encoded)["missing_metric"] is None
    assert json.loads(encoded)["zero_int"] == 0

    for bad_value in (
        float("nan"),
        float("inf"),
        float("-inf"),
        np.nan,
        np.inf,
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ):
        with pytest.raises(NonFiniteNumberError):
            sanitize_json_value(bad_value)
        with pytest.raises(NonFiniteNumberError):
            sanitize_json_value(bad_value, allow_missing_sentinels=True)

    assert sanitize_json_value(Decimal("-0E+5")) == "0"

    for missing_sentinel in (pd.NA, pd.NaT):
        with pytest.raises(UnsupportedNumericalValueError):
            sanitize_json_value(missing_sentinel)
        assert sanitize_json_value(missing_sentinel, allow_missing_sentinels=True) is None
        with pytest.raises(UnsupportedNumericalValueError):
            sanitize_exact_count(missing_sentinel)

    assert sanitize_exact_count(0) == 0
    assert sanitize_exact_count(np.int64(10)) == 10
    for invalid_count in (None, True, False, np.bool_(True), -1, 1.5, "10"):
        with pytest.raises(UnsupportedNumericalValueError):
            sanitize_exact_count(invalid_count)

    with pytest.raises(ValueError, match="timezone-aware"):
        format_utc_timestamp(datetime(2026, 12, 10, 12, 0, 0))
    assert format_utc_timestamp(datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)).endswith("Z")

    with pytest.raises(UnsupportedNumericalValueError):
        sanitize_json_value({1: "non_string_key"})
    with pytest.raises(UnsupportedNumericalValueError):
        sanitize_json_value(object())


def test_analytical_imports_do_not_create_persistent_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Confirm analytical module construction creates no SQLite files or temp artifacts."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    registry = build_default_analytical_registry()
    assert len(registry.list_tools()) == 87
    assert list(tmp_path.iterdir()) == []
