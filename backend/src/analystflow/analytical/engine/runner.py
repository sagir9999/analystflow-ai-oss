"""Internal execution runner for approved registered analytical tools.

Strictly enforces:
- Immutable read-only Parquet input with SHA-256 verification before reading.
- Fail-closed allowlist: all 24 Core MVP, 8 Phase 6.2, 10 Phase 6.3, 3 Phase 6.4, 6 Phase 6.5a,
  and 5 Phase 6.5b tools execute manually (56 total); 0 Conditional V1 tools remain disabled.
- Input byte, row, column, cooperative timeout, and serialized output byte limits.
- Governance boundary: returns `governance_status="pending_gate"` (or `"blocked"` on critical
  validation failure), never `"approved"`.
- Default AI/public analytical registry remains untouched and frozen with 0 enabled tools.
- AI planning registry remains untouched at the 24 Core MVP tools; ALL 32 Conditional V1 tools
  remain strictly blocked from AI proposals (`AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`).
"""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
from pydantic import ValidationError

from analystflow.analytical.catalog import PLANNED_ANALYTICAL_CATALOG
from analystflow.analytical.contracts import (
    ExecutionResult,
    ExecutionStatus,
    ReleaseScope,
    ReproducibilityMetadata,
    ToolLifecycle,
    ValidationSummary,
)
from analystflow.analytical.engine.computations import dispatch_computation
from analystflow.analytical.engine.parameters import (
    ALL_MANUAL_TOOL_PARAM_MODELS,
    PHASE_6_2_BUSINESS_PARAM_MODELS,
    PHASE_6_3_STATISTICS_PARAM_MODELS,
    PHASE_6_4_REGRESSION_PARAM_MODELS,
    PHASE_6_5A_ML_PARAM_MODELS,
    PHASE_6_5B_ML_PARAM_MODELS,
    TOOL_PARAM_MODELS,
)
from analystflow.analytical.numerical import dumps_json_strict, format_utc_timestamp
from analystflow.analytical.registry import AnalyticalToolRegistry
from analystflow.core.errors import (
    ArtifactIntegrityError,
    DatasetValidationError,
    ValidationAppError,
)

CORE_MVP_ANALYTICAL_TOOL_IDS: frozenset[str] = frozenset(TOOL_PARAM_MODELS.keys())
PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS: frozenset[str] = frozenset(
    PHASE_6_2_BUSINESS_PARAM_MODELS.keys()
)
PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS: frozenset[str] = frozenset(
    PHASE_6_3_STATISTICS_PARAM_MODELS.keys()
)
PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS: frozenset[str] = frozenset(
    PHASE_6_4_REGRESSION_PARAM_MODELS.keys()
)
PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS: frozenset[str] = frozenset(PHASE_6_5A_ML_PARAM_MODELS.keys())
PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS: frozenset[str] = frozenset(PHASE_6_5B_ML_PARAM_MODELS.keys())
MANUAL_ENABLED_ANALYTICAL_TOOL_IDS: frozenset[str] = (
    CORE_MVP_ANALYTICAL_TOOL_IDS
    | PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS
    | PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS
    | PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS
    | PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS
    | PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS
)
AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS: frozenset[str] = frozenset(
    desc.tool_id
    for desc in PLANNED_ANALYTICAL_CATALOG
    if desc.release_scope != ReleaseScope.CORE_MVP
)
DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS: frozenset[str] = (
    AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS
    - PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS
    - PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS
    - PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS
    - PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS
    - PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS
)

_DEFAULT_MAX_INPUT_BYTES = 256 * 1024 * 1024
_DEFAULT_MAX_OUTPUT_BYTES = 4 * 1024 * 1024
_DEFAULT_CODE_REVISION = "phase-6.5b-local"


def is_core_mvp_analytical_tool(tool_id: str) -> bool:
    """Fail-closed allowlist check against the 24 approved Core MVP analytical tools."""
    if tool_id in AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS:
        return False
    return tool_id in CORE_MVP_ANALYTICAL_TOOL_IDS


def is_manual_analytical_tool(tool_id: str) -> bool:
    """Fail-closed allowlist check against the 56 approved manual tools (24+8+10+3+6+5)."""
    if tool_id in DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS:
        return False
    return tool_id in MANUAL_ENABLED_ANALYTICAL_TOOL_IDS


def build_internal_analytical_registry() -> AnalyticalToolRegistry:
    """Create a frozen read-only metadata registry of all 87 catalog tools.

    Leaves `build_default_analytical_registry()` completely untouched (0 enabled AI tools).
    """
    registry = AnalyticalToolRegistry()
    for desc in PLANNED_ANALYTICAL_CATALOG:
        registry.register(desc)
    registry.freeze()
    return registry


def _compute_file_sha256(path: Path, *, max_bytes: int) -> tuple[str, int]:
    stat_size = path.stat().st_size
    if stat_size > max_bytes:
        raise DatasetValidationError(
            f"Parquet input size ({stat_size} bytes) exceeds analytical limit ({max_bytes} bytes).",
            code="DATASET_TOO_LARGE",
        )
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            total += len(chunk)
            if total > max_bytes:
                raise DatasetValidationError(
                    "Parquet input grew past analytical size limit while reading.",
                    code="DATASET_TOO_LARGE",
                )
            digest.update(chunk)
    return digest.hexdigest(), total


def _read_parquet_readonly(
    parquet_path: Path,
    *,
    max_rows: int,
    max_columns: int,
) -> pd.DataFrame:
    con = duckdb.connect(":memory:")
    try:
        con.execute("SET memory_limit = '512MB'")
        con.execute("SET threads = 1")
        con.execute("SET preserve_insertion_order = true")
        rel = con.read_parquet(parquet_path.as_posix())
        rel.create_view("src")
        count_row = con.execute("SELECT COUNT(*) FROM src").fetchone()
        row_count = int(count_row[0]) if count_row is not None else 0
        col_count = len(con.execute("DESCRIBE src").fetchall())
        if row_count > max_rows or col_count > max_columns:
            raise DatasetValidationError(
                f"Dataset exceeds analytical bounds ({max_rows} rows x {max_columns} columns).",
                code="DATASET_DIMENSION_LIMIT_EXCEEDED",
            )
        return con.execute("SELECT * FROM src").df()
    finally:
        con.close()


def _resolve_uv_lock_sha256(lock_path: Path | None) -> str:
    if lock_path is not None and lock_path.is_file():
        return hashlib.sha256(lock_path.read_bytes()).hexdigest()
    return "0" * 64


def execute_internal_analytical_tool(
    *,
    tool_id: str,
    parquet_path: Path,
    parameters: dict[str, Any],
    expected_sha256: str | None = None,
    max_rows: int = 100_000,
    max_columns: int = 100,
    max_input_bytes: int = _DEFAULT_MAX_INPUT_BYTES,
    max_output_bytes: int = _DEFAULT_MAX_OUTPUT_BYTES,
    timeout_seconds: float = 120.0,
    code_revision: str = _DEFAULT_CODE_REVISION,
    uv_lock_path: Path | None = None,
    seed: int | None = None,
) -> ExecutionResult:
    """Execute one approved manual analytical tool strictly inside internal boundaries."""
    if not is_manual_analytical_tool(tool_id):
        raise ValidationAppError(
            f"Tool '{tool_id}' is disabled or outside approved manual analytical scope.",
            code="TOOL_NOT_AVAILABLE",
        )

    registry = build_internal_analytical_registry()
    descriptor = registry.get_descriptor(tool_id)
    if (
        descriptor.release_scope != ReleaseScope.CORE_MVP
        and tool_id not in PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS
        and tool_id not in PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS
        and tool_id not in PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS
        and tool_id not in PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS
        and tool_id not in PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS
    ):
        raise ValidationAppError(
            f"Tool '{tool_id}' is not authorized for manual execution.",
            code="TOOL_NOT_AVAILABLE",
        )
    if descriptor.lifecycle != ToolLifecycle.PLANNED:  # pragma: no cover - defensive guard
        raise ValidationAppError("Unexpected tool descriptor lifecycle state.")

    param_model = ALL_MANUAL_TOOL_PARAM_MODELS[tool_id]
    try:
        validated_params = param_model.model_validate(parameters)
    except ValidationError as exc:
        raise ValidationAppError(
            f"Invalid parameters for analytical tool '{tool_id}'.",
            code="INVALID_TOOL_PARAMETERS",
        ) from exc

    deadline = time.monotonic() + max(0.001, timeout_seconds)
    actual_sha256, _size_bytes = _compute_file_sha256(parquet_path, max_bytes=max_input_bytes)
    if expected_sha256 is not None and actual_sha256 != expected_sha256.lower():
        raise ArtifactIntegrityError(
            "Dataset Parquet artifact failed SHA-256 integrity verification."
        )

    try:
        df = _read_parquet_readonly(parquet_path, max_rows=max_rows, max_columns=max_columns)
    except DatasetValidationError:
        raise
    except (duckdb.Error, OSError, ValueError, RuntimeError) as exc:
        raise ArtifactIntegrityError(
            "Dataset Parquet artifact is unreadable or corrupted."
        ) from exc

    if time.monotonic() > deadline:
        raise ValidationAppError(
            "Analytical execution exceeded the configured operation timeout.",
            code="EXECUTION_TIMEOUT",
        )

    outcome = dispatch_computation(tool_id, df, validated_params)

    if time.monotonic() > deadline:
        raise ValidationAppError(
            "Analytical execution exceeded the configured operation timeout.",
            code="EXECUTION_TIMEOUT",
        )

    serialized = dumps_json_strict(outcome.values, allow_missing_sentinels=False)
    if len(serialized.encode("utf-8")) > max_output_bytes:
        raise ValidationAppError(
            f"Analytical result exceeds maximum output size ({max_output_bytes} bytes).",
            code="OUTPUT_TOO_LARGE",
        )

    repro = ReproducibilityMetadata(
        dataset_sha256=actual_sha256,
        tool_id=descriptor.tool_id,
        tool_version=descriptor.version,
        normalized_parameters=validated_params.model_dump(mode="json"),
        seed=seed,
        code_revision=code_revision,
        uv_lock_sha256=_resolve_uv_lock_sha256(uv_lock_path),
        executed_at_utc=format_utc_timestamp(datetime.now(UTC)),
    )
    validation = ValidationSummary(checks=tuple(outcome.checks))
    return ExecutionResult(
        tool_id=descriptor.tool_id,
        version=descriptor.version,
        execution_status=ExecutionStatus.SUCCEEDED,
        method_name=outcome.method_name,
        valid_sample_count=outcome.valid_sample_count,
        values=outcome.values,
        units=outcome.units,
        undefined_explanations=tuple(outcome.undefined),
        warnings=tuple(outcome.warnings),
        validation=validation,
        governance_status="blocked" if validation.has_critical_failure else "pending_gate",
        reproducibility=repro,
    )
