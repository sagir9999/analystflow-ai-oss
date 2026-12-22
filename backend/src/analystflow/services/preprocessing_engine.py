"""Governed Core MVP preprocessing engine and dedicated frozen tool registry.

Enforces:
- Strictly the 12 approved Core MVP `preprocessing:*` tools; scaling (`standard_scale`,
  `minmax_scale`) remains PLANNED and disabled.
- Dedicated `build_preprocessing_registry()` separate from the frozen default analytical
  registry so general/AI analytical execution remains blocked.
- Deterministic Pandas/DuckDB execution with zero arbitrary SQL, Python exec, or network access.
- Exact full-dataset impact computation (never fabricating sample estimates as exact counts).
- Conservative R0-R4 materiality evaluation aligned with HUMAN_GOVERNANCE.md.
- Zero logging of actual dataset cell values.
"""

from __future__ import annotations

import math
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import duckdb
import numpy as np
import pandas as pd

from analystflow.analytical.catalog import PLANNED_ANALYTICAL_CATALOG
from analystflow.analytical.contracts import ToolLifecycle
from analystflow.analytical.registry import AnalyticalToolRegistry
from analystflow.core.errors import DatasetValidationError, ValidationAppError
from analystflow.domain.dataset_ingestion import ColumnSchemaRead
from analystflow.domain.preprocessing import (
    CastTypeStep,
    DropDuplicatesStep,
    DropMissingStep,
    EncodeCategoricalStep,
    ImputeMeanStep,
    ImputeMedianStep,
    ImputeModeStep,
    MaterialityTier,
    NormalizeCategoriesStep,
    NormalizeDatesStep,
    OutlierIqrStep,
    OutlierTreatmentStep,
    OutlierZscoreStep,
    TransformationImpactStepRead,
    TransformationStep,
)
from analystflow.domain.profiling import PreviewCellValue
from analystflow.services.tabular_preview import serialize_preview_cell

CORE_MVP_PREPROCESSING_TOOL_IDS: frozenset[str] = frozenset(
    {
        "preprocessing:impute_mean",
        "preprocessing:impute_median",
        "preprocessing:impute_mode",
        "preprocessing:drop_missing",
        "preprocessing:drop_duplicates",
        "preprocessing:outlier_iqr",
        "preprocessing:outlier_zscore",
        "preprocessing:outlier_treatment",
        "preprocessing:cast_type",
        "preprocessing:normalize_dates",
        "preprocessing:normalize_categories",
        "preprocessing:encode_categorical",
    }
)
DISABLED_SCALING_TOOL_IDS: frozenset[str] = frozenset(
    {
        "preprocessing:standard_scale",
        "preprocessing:minmax_scale",
    }
)
_REPRESENTATIVE_SAMPLE_ROWS = 5
_TIER_ORDER: dict[MaterialityTier, int] = {
    MaterialityTier.R0: 0,
    MaterialityTier.R1: 1,
    MaterialityTier.R2: 2,
    MaterialityTier.R3: 3,
    MaterialityTier.R4: 4,
}


def build_preprocessing_registry() -> AnalyticalToolRegistry:
    """Create a dedicated frozen registry containing ONLY the 14 preprocessing descriptors.

    - The 12 Core MVP tools are promoted strictly to `IMPLEMENTED` metadata status inside
      the governed preprocessing registry (NOT enabled on the default AI/analytical registry).
    - `preprocessing:standard_scale` and `preprocessing:minmax_scale` stay `PLANNED` (disabled).
    """
    registry = AnalyticalToolRegistry()
    for desc in PLANNED_ANALYTICAL_CATALOG:
        if (
            desc.tool_id in CORE_MVP_PREPROCESSING_TOOL_IDS
            or desc.tool_id in DISABLED_SCALING_TOOL_IDS
        ):
            registry.register(desc)
    registry.freeze()
    return registry


PREPROCESSING_REGISTRY = build_preprocessing_registry()


def is_tool_allowed_for_preprocessing(tool_id: str) -> bool:
    """Fail-closed allowlist check against the approved 12 Core MVP preprocessing tools."""
    if tool_id in DISABLED_SCALING_TOOL_IDS:
        return False
    return tool_id in CORE_MVP_PREPROCESSING_TOOL_IDS


@dataclass(frozen=True, slots=True)
class StepExecutionOutcome:
    df: pd.DataFrame
    impact: TransformationImpactStepRead


@dataclass(frozen=True, slots=True)
class RecipeEvaluationResult:
    output_df: pd.DataFrame
    schema_before: list[ColumnSchemaRead]
    schema_after: list[ColumnSchemaRead]
    rows_before: int
    rows_after: int
    rows_removed: int
    total_cells_changed: int
    total_nulls_before: int
    total_nulls_after: int
    representative_before: list[list[PreviewCellValue]]
    representative_after: list[list[PreviewCellValue]]
    sample_row_count: int
    step_impacts: list[TransformationImpactStepRead]
    warnings: list[str]
    potential_data_loss: bool
    materiality_tier: MaterialityTier
    requires_g2: bool
    g2_skip_justification: str | None


def _max_tier(a: MaterialityTier, b: MaterialityTier) -> MaterialityTier:
    return a if _TIER_ORDER[a] >= _TIER_ORDER[b] else b


def _require_column(df: pd.DataFrame, col: str) -> None:
    if col not in df.columns:
        raise ValidationAppError(f"Column '{col}' does not exist in the current dataset schema.")


def _require_numeric(df: pd.DataFrame, col: str) -> pd.Series:
    _require_column(df, col)
    series = cast(pd.Series, df[col])
    if not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
        raise ValidationAppError(
            f"Column '{col}' must be numeric (non-boolean) for this transformation."
        )
    return cast(pd.Series, series.astype("float64"))


def _sum_bool(mask: Any) -> int:
    return int(cast(Any, mask.sum()))


def _nunique_non_null(series: Any) -> int:
    return int(cast(Any, series.dropna().nunique()))


def _count_nulls(df: pd.DataFrame) -> int:
    return int(df.isna().sum().sum())


def _extract_schema_from_df(df: pd.DataFrame) -> list[ColumnSchemaRead]:
    if df.shape[1] == 0:
        return []
    con = duckdb.connect(":memory:")
    try:
        con.register("tbl", df)
        described = con.execute("DESCRIBE tbl").fetchall()
    finally:
        con.close()
    return [
        ColumnSchemaRead(
            name=str(row[0]),
            dtype=str(row[1]),
            nullable=bool(df[str(row[0])].isna().any()) if str(row[0]) in df.columns else True,
        )
        for row in described
    ]


def _read_parquet_to_df(
    parquet_path: Path,
    *,
    max_rows: int,
    max_columns: int,
    max_input_bytes: int,
) -> pd.DataFrame:
    file_size = parquet_path.stat().st_size
    if file_size > max_input_bytes:
        raise DatasetValidationError(
            f"Parquet artifact size ({file_size} bytes) exceeds preprocessing limit "
            f"({max_input_bytes} bytes).",
            code="DATASET_TOO_LARGE",
        )
    con = duckdb.connect(":memory:")
    try:
        con.execute("SET memory_limit = '512MB'")
        con.execute("SET threads = 1")
        con.execute("SET preserve_insertion_order = true")
        rel = con.read_parquet(parquet_path.as_posix())
        rel.create_view("src")
        count_row = con.execute("SELECT COUNT(*) FROM src").fetchone()
        row_count = int(count_row[0]) if count_row is not None else 0
        desc_rows = con.execute("DESCRIBE src").fetchall()
        col_count = len(desc_rows)
        if row_count > max_rows or col_count > max_columns:
            raise DatasetValidationError(
                f"Dataset exceeds preprocessing bounds ({max_rows} rows x {max_columns} columns).",
                code="DATASET_DIMENSION_LIMIT_EXCEEDED",
            )
        return con.execute("SELECT * FROM src").df()
    finally:
        con.close()


def dataframe_to_parquet_bytes(df: pd.DataFrame, *, max_rows: int, max_columns: int) -> bytes:
    """Serialize transformed DataFrame deterministically to immutable Parquet bytes via DuckDB."""
    if df.shape[0] > max_rows or df.shape[1] > max_columns:
        raise DatasetValidationError(
            f"Transformed dataset exceeds maximum dimensions ({max_rows} x {max_columns}).",
            code="DATASET_DIMENSION_LIMIT_EXCEEDED",
        )
    with tempfile.TemporaryDirectory(prefix="af_prep_pq_") as tmp_dir:
        out_path = Path(tmp_dir) / f"{uuid.uuid4().hex}.parquet"
        con = duckdb.connect(":memory:")
        try:
            con.execute("SET memory_limit = '512MB'")
            con.execute("SET threads = 1")
            con.register("out_tbl", df)
            con.execute(f"COPY out_tbl TO '{out_path.as_posix()}' (FORMAT PARQUET)")
        finally:
            con.close()
        raw = out_path.read_bytes()
    if not raw.startswith(b"PAR1"):
        raise DatasetValidationError("Transformed Parquet output failed PAR1 header check.")
    return raw


def _serialize_sample_rows(
    df: pd.DataFrame, n: int = _REPRESENTATIVE_SAMPLE_ROWS
) -> list[list[PreviewCellValue]]:
    sample = df.head(n)
    out: list[list[PreviewCellValue]] = []
    for row_tuple in sample.itertuples(index=False, name=None):
        row_cells: list[PreviewCellValue] = []
        for raw in row_tuple:
            if isinstance(raw, float) and math.isnan(raw):
                row_cells.append(None)
            else:
                cell, _trunc = serialize_preview_cell(raw)
                row_cells.append(cell)
        out.append(row_cells)
    return out


def _check_column_budget(df: pd.DataFrame, *, added_columns: int, max_columns: int | None) -> None:
    if max_columns is not None and int(df.shape[1]) + added_columns > max_columns:
        raise DatasetValidationError(
            f"Transformation would expand dataset beyond maximum column count ({max_columns}).",
            code="DATASET_DIMENSION_LIMIT_EXCEEDED",
        )


def _apply_step(
    df: pd.DataFrame,
    step: TransformationStep,
    *,
    step_index: int,
    max_columns: int | None = None,
) -> StepExecutionOutcome:
    if not is_tool_allowed_for_preprocessing(step.tool_id):
        raise ValidationAppError(
            f"Tool '{step.tool_id}' is not enabled for Core MVP preprocessing.",
            code="TOOL_NOT_AVAILABLE",
        )
    # Confirm registered descriptor exists (never execute unregistered identifiers).
    desc = PREPROCESSING_REGISTRY.get_descriptor(step.tool_id)
    if desc.lifecycle != ToolLifecycle.PLANNED:  # pragma: no cover - defensive guard
        raise ValidationAppError("Unexpected tool registry lifecycle state.")

    rows_before = int(df.shape[0])
    nulls_before = _count_nulls(df)
    warnings: list[str] = []
    cells_changed = 0
    data_loss = False
    tier = MaterialityTier.R3
    requires_g2 = True
    work = df.copy()

    if isinstance(step, ImputeMeanStep):
        num = _require_numeric(work, step.column)
        missing_mask = num.isna()
        miss_count = int(missing_mask.sum())
        if miss_count > 0:
            non_null = num.dropna()
            if non_null.empty:
                warnings.append(f"Column '{step.column}' is entirely missing; mean is undefined.")
            else:
                fill_val = float(non_null.mean())
                if not math.isfinite(fill_val):
                    raise ValidationAppError(f"Computed mean for '{step.column}' is non-finite.")
                work.loc[missing_mask, step.column] = fill_val
                cells_changed = miss_count

    elif isinstance(step, ImputeMedianStep):
        num = _require_numeric(work, step.column)
        missing_mask = num.isna()
        miss_count = int(missing_mask.sum())
        if miss_count > 0:
            non_null = num.dropna()
            if non_null.empty:
                warnings.append(f"Column '{step.column}' is entirely missing; median is undefined.")
            else:
                fill_val = float(non_null.median())
                if not math.isfinite(fill_val):
                    raise ValidationAppError(f"Computed median for '{step.column}' is non-finite.")
                work.loc[missing_mask, step.column] = fill_val
                cells_changed = miss_count

    elif isinstance(step, ImputeModeStep):
        _require_column(work, step.column)
        missing_mask = work[step.column].isna()
        miss_count = _sum_bool(missing_mask)
        if miss_count > 0:
            non_null = work[step.column].dropna()
            if non_null.empty:
                warnings.append(f"Column '{step.column}' is entirely missing; mode is undefined.")
            else:
                counts = non_null.value_counts(dropna=True)
                max_freq = int(counts.iloc[0])
                top_labels = cast(pd.Series, counts[counts == max_freq]).index.tolist()
                tied = sorted(str(v) for v in top_labels)
                if len(tied) > 1:
                    warnings.append(
                        f"Column '{step.column}' has tied modes; deterministic first mode chosen."
                    )
                mode_candidates = list(top_labels)
                mode_candidates.sort(key=lambda x: str(x))
                work.loc[missing_mask, step.column] = mode_candidates[0]
                cells_changed = miss_count

    elif isinstance(step, DropMissingStep):
        for col in step.columns:
            _require_column(work, col)
        work = work.dropna(subset=step.columns).reset_index(drop=True)
        if work.shape[0] < rows_before:
            data_loss = True

    elif isinstance(step, DropDuplicatesStep):
        if step.subset is not None:
            for col in step.subset:
                _require_column(work, col)
            work = work.drop_duplicates(subset=step.subset, keep=step.keep).reset_index(drop=True)
        else:
            work = work.drop_duplicates(keep=step.keep).reset_index(drop=True)
        if work.shape[0] < rows_before:
            data_loss = True

    elif isinstance(step, OutlierIqrStep):
        # Flag-only (R0) per baseline: never modifies or removes observations.
        num = _require_numeric(work, step.column)
        non_null = num.dropna()
        flag_col = f"{step.column}__outlier_iqr"
        if flag_col in work.columns:
            raise ValidationAppError(
                f"Flag column '{flag_col}' already exists; refusing to overwrite source data."
            )
        _check_column_budget(work, added_columns=1, max_columns=max_columns)
        if len(non_null) < 4:
            work[flag_col] = False
            warnings.append(
                f"Column '{step.column}' has < 4 non-null rows; IQR flags defaulted to False."
            )
        else:
            q1 = float(non_null.quantile(0.25))
            q3 = float(non_null.quantile(0.75))
            iqr = q3 - q1
            if iqr <= 0.0:
                work[flag_col] = False
                warnings.append(f"Column '{step.column}' has zero IQR; no IQR outliers flagged.")
            else:
                low = q1 - step.multiplier * iqr
                high = q3 + step.multiplier * iqr
                work[flag_col] = ((num < low) | (num > high)).fillna(False).astype(bool)
        tier = MaterialityTier.R0
        requires_g2 = False

    elif isinstance(step, OutlierZscoreStep):
        # Flag-only (R0) per baseline: handles zero SD safely; never removes observations.
        num = _require_numeric(work, step.column)
        non_null = num.dropna()
        flag_col = f"{step.column}__outlier_zscore"
        if flag_col in work.columns:
            raise ValidationAppError(
                f"Flag column '{flag_col}' already exists; refusing to overwrite source data."
            )
        _check_column_budget(work, added_columns=1, max_columns=max_columns)
        if len(non_null) < 3:
            work[flag_col] = False
            warnings.append(
                f"Column '{step.column}' has < 3 non-null rows; Z-score flags defaulted to False."
            )
        else:
            mean_v = float(cast(Any, non_null.mean()))
            sd_v = float(cast(Any, non_null.std(ddof=1)))
            if sd_v <= 0.0 or not math.isfinite(sd_v):
                work[flag_col] = False
                warnings.append(
                    f"Column '{step.column}' has zero sample SD; no Z-score outliers flagged."
                )
            else:
                z = (num - mean_v).abs() / sd_v
                work[flag_col] = (z > step.threshold).fillna(False).astype(bool)
        tier = MaterialityTier.R0
        requires_g2 = False

    elif isinstance(step, OutlierTreatmentStep):
        num = _require_numeric(work, step.column)
        non_null = num.dropna()
        if len(non_null) < 4:
            warnings.append(
                f"Column '{step.column}' has < 4 non-null rows; no outlier treatment applied."
            )
        else:
            q1 = float(non_null.quantile(0.25))
            q3 = float(non_null.quantile(0.75))
            iqr = q3 - q1
            if iqr <= 0.0:
                warnings.append(
                    f"Column '{step.column}' has zero IQR; no outlier treatment applied."
                )
            else:
                low = q1 - step.multiplier * iqr
                high = q3 + step.multiplier * iqr
                mask = ((num < low) | (num > high)).fillna(False)
                affected = int(mask.sum())
                if affected > 0:
                    if step.method == "clip_iqr":
                        work[step.column] = num.clip(lower=low, upper=high)
                        cells_changed = affected
                        data_loss = True
                    else:
                        work = work.loc[~mask].reset_index(drop=True)
                        data_loss = True

    elif isinstance(step, CastTypeStep):
        _require_column(work, step.column)
        original = cast(pd.Series, work[step.column])
        before_non_null = _sum_bool(original.notna())
        if step.target_type == "string":
            work[step.column] = original.astype("string")
            tier = MaterialityTier.R2
            requires_g2 = True
        elif step.target_type == "float":
            converted = cast(pd.Series, pd.to_numeric(original, errors="coerce"))
            failed = before_non_null - _sum_bool(converted.notna())
            if failed > 0:
                data_loss = True
                warnings.append(
                    f"Casting '{step.column}' to float produced {failed} new null value(s)."
                )
                tier = MaterialityTier.R3
            else:
                tier = MaterialityTier.R2
            work[step.column] = converted.astype("float64")
            cells_changed = failed
            requires_g2 = True
        elif step.target_type == "integer":
            num = cast(pd.Series, pd.to_numeric(original, errors="coerce"))
            non_null_num = cast(pd.Series, num.dropna())
            frac_mask = (non_null_num % 1) != 0
            has_fractional = bool(frac_mask.any()) if not non_null_num.empty else False
            failed = before_non_null - _sum_bool(num.notna())
            if has_fractional:
                warnings.append(
                    f"Casting '{step.column}' to integer truncates fractional value(s)."
                )
                data_loss = True
                tier = MaterialityTier.R3
            elif failed > 0:
                warnings.append(
                    f"Casting '{step.column}' to integer produced {failed} new null value(s)."
                )
                data_loss = True
                tier = MaterialityTier.R3
            else:
                tier = MaterialityTier.R2
            floored = cast(pd.Series, np.floor(num.to_numpy(dtype="float64")))
            work[step.column] = (
                num.round(0).astype("Int64")
                if not has_fractional
                else pd.Series(floored, index=num.index).astype("Int64")
            )
            cells_changed = failed + (_sum_bool(frac_mask) if has_fractional else 0)
            requires_g2 = True
        else:  # boolean
            truthy = {"true", "1", "yes", "y"}
            falsy = {"false", "0", "no", "n"}

            def _to_bool(val: Any) -> bool | None:
                if val is None or (isinstance(val, float) and math.isnan(val)):
                    return None
                if isinstance(val, bool | np.bool_):
                    return bool(val)
                s = str(val).strip().lower()
                if s in truthy:
                    return True
                if s in falsy:
                    return False
                return None

            mapped = original.map(_to_bool)
            failed = before_non_null - _sum_bool(mapped.notna())
            if failed > 0:
                data_loss = True
                warnings.append(
                    f"Casting '{step.column}' to boolean produced {failed} unparseable null(s)."
                )
                tier = MaterialityTier.R3
            else:
                tier = MaterialityTier.R2
            work[step.column] = mapped.astype("boolean")
            cells_changed = failed
            requires_g2 = True

    elif isinstance(step, NormalizeDatesStep):
        _require_column(work, step.column)
        original = cast(pd.Series, work[step.column])
        before_non_null = _sum_bool(original.notna())
        parsed = cast(pd.Series, pd.to_datetime(original, errors="coerce", utc=True))
        failed = before_non_null - _sum_bool(parsed.notna())
        if failed > 0:
            data_loss = True
            warnings.append(
                f"Date normalization on '{step.column}' produced {failed} unparseable null(s)."
            )
            tier = MaterialityTier.R3
        else:
            tier = MaterialityTier.R2
        if step.output_format == "iso_date":
            work[step.column] = parsed.dt.strftime("%Y-%m-%d").where(parsed.notna(), None)
        else:
            work[step.column] = parsed.dt.strftime("%Y-%m-%dT%H:%M:%SZ").where(parsed.notna(), None)
        cells_changed = before_non_null
        requires_g2 = True

    elif isinstance(step, NormalizeCategoriesStep):
        _require_column(work, step.column)
        original = cast(pd.Series, work[step.column])
        card_before = _nunique_non_null(original)
        if step.operation == "trim_whitespace":
            updated = original.map(lambda v: v.strip() if isinstance(v, str) else v)
            changed = _sum_bool((original.astype(str) != updated.astype(str)) & original.notna())
            card_after = _nunique_non_null(updated)
            work[step.column] = updated
            cells_changed = changed
            # Allowlisted non-material rule per HUMAN_GOVERNANCE.md line 22:
            # ONLY lossless whitespace trimming on a non-key column with no cardinality collapse.
            if not step.is_key_or_analytical_column and card_after == card_before:
                tier = MaterialityTier.R1
                requires_g2 = False
            else:
                tier = MaterialityTier.R3
                requires_g2 = True
                if card_after < card_before:
                    warnings.append(
                        f"Trimming '{step.column}' merged categories "
                        f"({card_before} -> {card_after})."
                    )
                    data_loss = True
        elif step.operation == "lowercase":
            updated = original.map(lambda v: v.lower() if isinstance(v, str) else v)
            cells_changed = _sum_bool(
                (original.astype(str) != updated.astype(str)) & original.notna()
            )
            work[step.column] = updated
            tier = MaterialityTier.R3
            requires_g2 = True
            if _nunique_non_null(updated) < card_before:
                data_loss = True
        elif step.operation == "uppercase":
            updated = original.map(lambda v: v.upper() if isinstance(v, str) else v)
            cells_changed = _sum_bool(
                (original.astype(str) != updated.astype(str)) & original.notna()
            )
            work[step.column] = updated
            tier = MaterialityTier.R3
            requires_g2 = True
            if _nunique_non_null(updated) < card_before:
                data_loss = True
        else:  # synonym_map
            updated = original.map(
                lambda v: step.synonym_map.get(v, v) if isinstance(v, str) else v
            )
            cells_changed = _sum_bool(
                (original.astype(str) != updated.astype(str)) & original.notna()
            )
            work[step.column] = updated
            tier = MaterialityTier.R3
            requires_g2 = True
            if _nunique_non_null(updated) < card_before:
                data_loss = True

    elif isinstance(step, EncodeCategoricalStep):
        _require_column(work, step.column)
        non_null_cats = sorted({str(v) for v in work[step.column].dropna().unique().tolist()})
        if len(non_null_cats) > step.max_categories:
            raise ValidationAppError(
                f"Column '{step.column}' has {len(non_null_cats)} unique categories "
                f"(exceeds max_categories={step.max_categories})."
            )
        if step.method == "ordinal":
            out_col = f"{step.column}__encoded"
            if out_col in work.columns:
                raise ValidationAppError(
                    f"Encoded column '{out_col}' already exists; refusing to overwrite."
                )
            _check_column_budget(work, added_columns=1, max_columns=max_columns)
            mapping = {cat: idx for idx, cat in enumerate(non_null_cats)}
            work[out_col] = (
                work[step.column]
                .map(lambda v: mapping.get(str(v)) if pd.notna(v) else None)
                .astype("Int64")
            )
        else:
            _check_column_budget(work, added_columns=len(non_null_cats), max_columns=max_columns)
            for cat in non_null_cats:
                safe_suffix = "".join(ch if ch.isalnum() else "_" for ch in cat)[:32] or "val"
                col_name = f"{step.column}__{safe_suffix}"
                counter = 2
                while col_name in work.columns:
                    col_name = f"{step.column}__{safe_suffix}_{counter}"
                    counter += 1
                work[col_name] = (
                    work[step.column]
                    .map(lambda v, target=cat: (str(v) == target) if pd.notna(v) else False)
                    .astype(bool)
                )
        tier = MaterialityTier.R2
        requires_g2 = True

    rows_after = int(work.shape[0])
    nulls_after = _count_nulls(work)
    rows_removed = max(0, rows_before - rows_after)

    return StepExecutionOutcome(
        df=work,
        impact=TransformationImpactStepRead(
            step_index=step_index,
            tool_id=step.tool_id,
            rows_before=rows_before,
            rows_after=rows_after,
            rows_removed=rows_removed,
            cells_changed=cells_changed,
            nulls_before=nulls_before,
            nulls_after=nulls_after,
            materiality_tier=tier,
            requires_g2=requires_g2,
            warnings=warnings,
            data_loss_detected=data_loss,
        ),
    )


def evaluate_preprocessing_recipe(
    parquet_path: Path,
    *,
    steps: list[TransformationStep],
    max_rows: int,
    max_columns: int,
    max_input_bytes: int = 256 * 1024 * 1024,
    timeout_seconds: float = 120.0,
) -> RecipeEvaluationResult:
    """Evaluate an ordered preprocessing recipe deterministically on a read-only Parquet input."""
    if not steps:
        raise ValidationAppError("Transformation recipe must contain at least one step.")
    deadline = time.monotonic() + max(0.001, timeout_seconds)

    source_df = _read_parquet_to_df(
        parquet_path,
        max_rows=max_rows,
        max_columns=max_columns,
        max_input_bytes=max_input_bytes,
    )
    schema_before = _extract_schema_from_df(source_df)
    rep_before = _serialize_sample_rows(source_df)
    rows_before = int(source_df.shape[0])
    nulls_before = _count_nulls(source_df)

    current_df = source_df
    step_impacts: list[TransformationImpactStepRead] = []
    all_warnings: list[str] = []
    overall_tier = MaterialityTier.R0
    requires_g2 = False
    potential_data_loss = False
    total_cells_changed = 0

    for idx, step in enumerate(steps):
        if time.monotonic() > deadline:
            raise ValidationAppError(
                "Preprocessing recipe exceeded the maximum allowed execution time.",
                code="EXECUTION_TIMEOUT",
            )
        outcome = _apply_step(current_df, step, step_index=idx, max_columns=max_columns)
        if time.monotonic() > deadline:
            raise ValidationAppError(
                "Preprocessing recipe exceeded the maximum allowed execution time.",
                code="EXECUTION_TIMEOUT",
            )
        current_df = outcome.df
        imp = outcome.impact
        step_impacts.append(imp)
        all_warnings.extend(imp.warnings)
        overall_tier = _max_tier(overall_tier, imp.materiality_tier)
        if imp.requires_g2:
            requires_g2 = True
        if imp.data_loss_detected:
            potential_data_loss = True
        total_cells_changed += imp.cells_changed

    if current_df.shape[1] > max_columns:
        raise DatasetValidationError(
            f"Transformation result exceeds maximum column count ({max_columns}).",
            code="DATASET_DIMENSION_LIMIT_EXCEEDED",
        )

    schema_after = _extract_schema_from_df(current_df)
    rep_after = _serialize_sample_rows(current_df)
    rows_after = int(current_df.shape[0])
    nulls_after = _count_nulls(current_df)

    g2_skip_justification: str | None = None
    if not requires_g2:
        g2_skip_justification = (
            f"Conservative policy tier {overall_tier.value}: all steps are explicitly "
            "allowlisted flag-only (R0) or lossless non-key formatting (R1) with zero "
            "row removal, imputation, or cardinality collapse."
        )

    return RecipeEvaluationResult(
        output_df=current_df,
        schema_before=schema_before,
        schema_after=schema_after,
        rows_before=rows_before,
        rows_after=rows_after,
        rows_removed=max(0, rows_before - rows_after),
        total_cells_changed=total_cells_changed,
        total_nulls_before=nulls_before,
        total_nulls_after=nulls_after,
        representative_before=rep_before,
        representative_after=rep_after,
        sample_row_count=min(_REPRESENTATIVE_SAMPLE_ROWS, rows_before, rows_after)
        if rows_after > 0
        else 0,
        step_impacts=step_impacts,
        warnings=all_warnings,
        potential_data_loss=potential_data_loss,
        materiality_tier=overall_tier,
        requires_g2=requires_g2,
        g2_skip_justification=g2_skip_justification,
    )
