"""Deterministic Core MVP analytical computations using locked DuckDB, Pandas, and NumPy.

Guarantees:
- Never substitutes missing values (`None`/`NaN`) with zero.
- Separates undefined metrics (`None` + `UndefinedMetricExplanation`) from numeric zero (`0.0`).
- Rejects non-finite outputs via `sanitize_json_value` / `normalize_float`.
- Attaches mandatory non-causal disclaimers on correlation and bivariate tools (FR-BI-006).
- Uses explicit population (`ddof=0`) vs sample (`ddof=1`) conventions.
- Uses bias-corrected Fisher-Pearson skewness (`G1`, `n >= 3`) and excess kurtosis (`n >= 4`).
- Zero arbitrary SQL, Python exec, outbound network, or cell-value logging.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import pandas as pd
from pydantic import BaseModel

from analystflow.analytical.contracts import (
    UndefinedMetricExplanation,
    ValidationCheckOutcome,
    ValidationLevel,
    ValidationSeverity,
    WarningItem,
)
from analystflow.analytical.engine.business_analytics import dispatch_phase62_business_tool
from analystflow.analytical.engine.clustering_forecasting import dispatch_phase65b_ml_tool
from analystflow.analytical.engine.ml_scaling_models import dispatch_phase65a_ml_tool
from analystflow.analytical.engine.parameters import (
    PHASE_6_2_BUSINESS_PARAM_MODELS,
    PHASE_6_3_STATISTICS_PARAM_MODELS,
    PHASE_6_4_REGRESSION_PARAM_MODELS,
    PHASE_6_5A_ML_PARAM_MODELS,
    PHASE_6_5B_ML_PARAM_MODELS,
    BusinessGrowthRateParams,
    BusinessProfitabilityParams,
    BusinessTrendParams,
    ColumnParam,
    CorrelationMatrixParams,
    CrossTabulationParams,
    DescriptiveFrequencyParams,
    DescriptiveQuantilesParams,
    DescriptiveSummaryParams,
    DescriptiveVarianceParams,
    DistributionComparisonParams,
    EdaUnivariateParams,
    GroupedSummaryParams,
    PairedColumnsParams,
)
from analystflow.analytical.engine.regression_models import dispatch_phase64_regression_tool
from analystflow.analytical.engine.statistical_tests import dispatch_phase63_statistics_tool
from analystflow.analytical.numerical import normalize_float, sanitize_json_value
from analystflow.core.errors import ValidationAppError

_MAX_MODES = 100

_NON_CAUSAL_WARNING = WarningItem(
    code="CORRELATION_NOT_CAUSATION",
    message=(
        "Statistical association or correlation does not establish causation; "
        "confounding factors and reverse causality must be evaluated separately."
    ),
    non_dismissible=True,
)


@dataclass
class ComputationOutput:
    method_name: str
    valid_sample_count: int
    values: dict[str, Any]
    units: dict[str, str] = field(default_factory=dict)
    undefined: list[UndefinedMetricExplanation] = field(default_factory=list)
    warnings: list[WarningItem] = field(default_factory=list)
    checks: list[ValidationCheckOutcome] = field(default_factory=list)


def _require_column(df: pd.DataFrame, col: str) -> None:
    if col not in df.columns:
        raise ValidationAppError(f"Column '{col}' does not exist in dataset schema.")


def _extract_numeric_series(df: pd.DataFrame, col: str) -> tuple[pd.Series, int, int]:
    """Return `(finite_non_null_float_series, missing_count, non_finite_count)`."""
    _require_column(df, col)
    raw = cast(pd.Series, df[col])
    if pd.api.types.is_bool_dtype(raw) or not pd.api.types.is_numeric_dtype(raw):
        raise ValidationAppError(f"Column '{col}' must be numeric (non-boolean).")
    arr = raw.to_numpy(dtype="float64", na_value=np.nan)
    missing_count = int(np.isnan(arr).sum())
    non_finite_count = int(np.isinf(arr).sum())
    clean = arr[np.isfinite(arr)]
    return pd.Series(clean, dtype="float64"), missing_count, non_finite_count


def _safe_float(val: float) -> float | None:
    if math.isnan(val) or math.isinf(val):
        return None
    return normalize_float(float(val))


def _compute_skewness_excess_kurtosis(
    arr: np.ndarray[Any, Any],
) -> tuple[float | None, str | None, float | None, str | None]:
    """Compute adjusted Fisher-Pearson skewness G1 and excess kurtosis G2 cleanly."""
    n = int(arr.size)
    skew_val: float | None = None
    skew_reason: str | None = None
    kurt_val: float | None = None
    kurt_reason: str | None = None

    if n < 3:
        skew_reason = f"Adjusted skewness requires n >= 3 finite values (got {n})."
    else:
        mean_v = float(np.mean(arr))
        diff = arr - mean_v
        m2 = float(np.mean(diff**2))
        if m2 <= 0.0:
            skew_reason = "Zero variance; skewness is undefined."
        else:
            m3 = float(np.mean(diff**3))
            g1 = m3 / (m2**1.5)
            adj = math.sqrt(n * (n - 1)) / (n - 2)
            skew_val = _safe_float(adj * g1)
            if skew_val is None:
                skew_reason = "Non-finite skewness overflow."

    if n < 4:
        kurt_reason = f"Adjusted excess kurtosis requires n >= 4 finite values (got {n})."
    else:
        mean_v = float(np.mean(arr))
        diff = arr - mean_v
        m2 = float(np.mean(diff**2))
        if m2 <= 0.0:
            kurt_reason = "Zero variance; excess kurtosis is undefined."
        else:
            m4 = float(np.mean(diff**4))
            g2 = (m4 / (m2**2)) - 3.0
            adj_k = ((n - 1) / ((n - 2) * (n - 3))) * ((n + 1) * g2 + 6.0)
            kurt_val = _safe_float(adj_k)
            if kurt_val is None:
                kurt_reason = "Non-finite excess kurtosis overflow."

    return skew_val, skew_reason, kurt_val, kurt_reason


def _pearson_pair(
    x: np.ndarray[Any, Any], y: np.ndarray[Any, Any]
) -> tuple[float | None, str | None]:
    n = int(x.size)
    if n < 2:
        return None, f"Pearson correlation requires at least 2 finite paired rows (got {n})."
    xm = x - float(np.mean(x))
    ym = y - float(np.mean(y))
    denom_x = float(np.sum(xm**2))
    denom_y = float(np.sum(ym**2))
    if denom_x <= 0.0 or denom_y <= 0.0:
        return None, "Constant variable (zero variance); Pearson correlation is undefined."
    r = float(np.sum(xm * ym) / math.sqrt(denom_x * denom_y))
    if math.isnan(r) or math.isinf(r):
        return None, "Numerical overflow produced non-finite Pearson correlation."
    # Clamp tiny IEEE-754 drift (e.g. 1.0000000000000002) strictly into [-1.0, 1.0].
    r = max(-1.0, min(1.0, r))
    return normalize_float(r), None


def _spearman_pair(
    x: np.ndarray[Any, Any], y: np.ndarray[Any, Any]
) -> tuple[float | None, str | None]:
    n = int(x.size)
    if n < 2:
        return None, f"Spearman correlation requires at least 2 finite paired rows (got {n})."
    rx = pd.Series(x).rank(method="average").to_numpy(dtype="float64")
    ry = pd.Series(y).rank(method="average").to_numpy(dtype="float64")
    rho, reason = _pearson_pair(rx, ry)
    if reason is not None:
        return None, reason.replace("Pearson", "Spearman")
    return rho, None


def _paired_finite(
    df: pd.DataFrame, x_col: str, y_col: str
) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any], int]:
    _require_column(df, x_col)
    _require_column(df, y_col)
    sx = cast(pd.Series, df[x_col])
    sy = cast(pd.Series, df[y_col])
    if pd.api.types.is_bool_dtype(sx) or not pd.api.types.is_numeric_dtype(sx):
        raise ValidationAppError(f"Column '{x_col}' must be numeric (non-boolean).")
    if pd.api.types.is_bool_dtype(sy) or not pd.api.types.is_numeric_dtype(sy):
        raise ValidationAppError(f"Column '{y_col}' must be numeric (non-boolean).")
    ax = sx.to_numpy(dtype="float64", na_value=np.nan)
    ay = sy.to_numpy(dtype="float64", na_value=np.nan)
    mask = np.isfinite(ax) & np.isfinite(ay)
    dropped = int(ax.size - int(mask.sum()))
    return ax[mask], ay[mask], dropped


def _base_checks(valid_n: int, missing_n: int, non_finite_n: int) -> list[ValidationCheckOutcome]:
    checks = [
        ValidationCheckOutcome(
            check_code="INPUT_SCHEMA_VALID",
            level=ValidationLevel.INPUT,
            severity=ValidationSeverity.INFO,
            passed=True,
            message="Requested columns exist and match required datatypes.",
        ),
        ValidationCheckOutcome(
            check_code="NON_EMPTY_SAMPLE",
            level=ValidationLevel.NUMERICAL,
            severity=ValidationSeverity.WARNING,
            passed=valid_n > 0,
            message=(
                f"Evaluated {valid_n} finite non-null observation(s)."
                if valid_n > 0
                else "No finite non-null observations available; metrics returned as null."
            ),
        ),
    ]
    if missing_n > 0 or non_finite_n > 0:
        checks.append(
            ValidationCheckOutcome(
                check_code="MISSING_OR_NONFINITE_EXCLUDED",
                level=ValidationLevel.INPUT,
                severity=ValidationSeverity.WARNING,
                passed=True,
                message=(
                    f"Excluded {missing_n} missing and {non_finite_n} non-finite value(s) "
                    "without substituting zero."
                ),
            )
        )
    checks.append(
        ValidationCheckOutcome(
            check_code="GOVERNANCE_GATE_PENDING",
            level=ValidationLevel.GOVERNANCE,
            severity=ValidationSeverity.INFO,
            passed=True,
            message="Internal computation complete; G1/G3 review remains required for publication.",
        )
    )
    return checks


def _compute_numeric_stats(
    arr: np.ndarray[Any, Any],
) -> dict[str, float | int | None]:
    n = int(arr.size)
    if n == 0:
        return {
            "count": 0,
            "sum": None,
            "mean": None,
            "median": None,
            "min": None,
            "max": None,
            "range": None,
            "population_variance": None,
            "sample_variance": None,
            "population_std_dev": None,
            "sample_std_dev": None,
        }
    min_v = float(np.min(arr))
    max_v = float(np.max(arr))
    pop_var = _safe_float(float(np.var(arr, ddof=0)))
    pop_sd = _safe_float(math.sqrt(pop_var)) if pop_var is not None else None
    samp_var = _safe_float(float(np.var(arr, ddof=1))) if n >= 2 else None
    samp_sd = _safe_float(math.sqrt(samp_var)) if samp_var is not None else None
    return {
        "count": n,
        "sum": _safe_float(float(np.sum(arr))),
        "mean": _safe_float(float(np.mean(arr))),
        "median": _safe_float(float(np.median(arr))),
        "min": _safe_float(min_v),
        "max": _safe_float(max_v),
        "range": _safe_float(max_v - min_v),
        "population_variance": pop_var,
        "sample_variance": samp_var,
        "population_std_dev": pop_sd,
        "sample_std_dev": samp_sd,
    }


def _group_records(
    df: pd.DataFrame,
    *,
    group_col: str,
    value_col: str,
    max_groups: int,
) -> tuple[list[dict[str, Any]], int, int, int, int]:
    _require_column(df, group_col)
    _require_column(df, value_col)
    val_s = cast(pd.Series, df[value_col])
    if pd.api.types.is_bool_dtype(val_s) or not pd.api.types.is_numeric_dtype(val_s):
        raise ValidationAppError(f"Value column '{value_col}' must be numeric (non-boolean).")
    vals_arr = val_s.to_numpy(dtype="float64", na_value=np.nan)
    grp_missing = cast(pd.Series, df[group_col]).isna().to_numpy(dtype=bool)
    val_missing = np.isnan(vals_arr)
    val_non_finite = np.isinf(vals_arr)
    valid_mask = (~grp_missing) & np.isfinite(vals_arr)
    missing_n = int((grp_missing | val_missing).sum())
    non_finite_n = int(val_non_finite.sum())
    work = pd.DataFrame(
        {"g": cast(pd.Series, df[group_col])[valid_mask], "v": vals_arr[valid_mask]}
    )
    grouped_keys = sorted(work["g"].unique().tolist(), key=lambda x: str(x))
    total_groups = len(grouped_keys)
    out: list[dict[str, Any]] = []
    for key in grouped_keys[:max_groups]:
        sub = work.loc[work["g"] == key, "v"].to_numpy(dtype="float64")
        stats = _compute_numeric_stats(sub)
        out.append({"group": sanitize_json_value(key), **stats})
    return out, int(work.shape[0]), total_groups, missing_n, non_finite_n


def dispatch_computation(
    tool_id: str,
    df: pd.DataFrame,
    params: BaseModel,
) -> ComputationOutput:
    """Execute one strictly allowlisted manual analytical computation."""
    if tool_id in PHASE_6_2_BUSINESS_PARAM_MODELS:
        res = dispatch_phase62_business_tool(tool_id, df, params)
        return ComputationOutput(
            method_name=str(res["method_name"]),
            valid_sample_count=int(res["valid_sample_count"]),
            values=dict(res["values"]),
            units=dict(res["units"]),
            undefined=list(res["undefined"]),
            warnings=list(res["warnings"]),
            checks=list(res["checks"]),
        )
    if tool_id in PHASE_6_3_STATISTICS_PARAM_MODELS:
        res = dispatch_phase63_statistics_tool(tool_id, df, params)
        return ComputationOutput(
            method_name=str(res["method_name"]),
            valid_sample_count=int(res["valid_sample_count"]),
            values=dict(res["values"]),
            units=dict(res["units"]),
            undefined=list(res["undefined"]),
            warnings=list(res["warnings"]),
            checks=list(res["checks"]),
        )
    if tool_id in PHASE_6_4_REGRESSION_PARAM_MODELS:
        res = dispatch_phase64_regression_tool(tool_id, df, params)
        return ComputationOutput(
            method_name=str(res["method_name"]),
            valid_sample_count=int(res["valid_sample_count"]),
            values=dict(res["values"]),
            units=dict(res["units"]),
            undefined=list(res["undefined"]),
            warnings=list(res["warnings"]),
            checks=list(res["checks"]),
        )
    if tool_id in PHASE_6_5A_ML_PARAM_MODELS:
        res = dispatch_phase65a_ml_tool(tool_id, df, params)
        return ComputationOutput(
            method_name=str(res["method_name"]),
            valid_sample_count=int(res["valid_sample_count"]),
            values=dict(res["values"]),
            units=dict(res["units"]),
            undefined=list(res["undefined"]),
            warnings=list(res["warnings"]),
            checks=list(res["checks"]),
        )
    if tool_id in PHASE_6_5B_ML_PARAM_MODELS:
        res = dispatch_phase65b_ml_tool(tool_id, df, params)
        return ComputationOutput(
            method_name=str(res["method_name"]),
            valid_sample_count=int(res["valid_sample_count"]),
            values=dict(res["values"]),
            units=dict(res["units"]),
            undefined=list(res["undefined"]),
            warnings=list(res["warnings"]),
            checks=list(res["checks"]),
        )
    if tool_id == "descriptive:summary":
        p = cast(DescriptiveSummaryParams, params)
        s, miss, inf_n = _extract_numeric_series(df, p.column)
        arr = s.to_numpy(dtype="float64")
        stats = _compute_numeric_stats(arr)
        skew_v, skew_r, kurt_v, kurt_r = _compute_skewness_excess_kurtosis(arr)
        q25 = _safe_float(float(np.quantile(arr, 0.25))) if arr.size > 0 else None
        q75 = _safe_float(float(np.quantile(arr, 0.75))) if arr.size > 0 else None
        undef: list[UndefinedMetricExplanation] = []
        if arr.size == 0:
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="summary",
                    reason="No finite non-null values in column.",
                )
            )
        if arr.size == 1:
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="sample_variance",
                    reason="Sample variance/stddev (ddof=1) requires n >= 2.",
                )
            )
        if skew_r:
            undef.append(UndefinedMetricExplanation(metric_name="skewness", reason=skew_r))
        if kurt_r:
            undef.append(UndefinedMetricExplanation(metric_name="excess_kurtosis", reason=kurt_r))
        return ComputationOutput(
            method_name="Descriptive Summary (exact counts, NumPy ddof=0 & ddof=1)",
            valid_sample_count=int(arr.size),
            values={
                **stats,
                "missing_count": miss,
                "non_finite_count": inf_n,
                "q25": q25,
                "q75": q75,
                "iqr": _safe_float(q75 - q25) if (q25 is not None and q75 is not None) else None,
                "skewness": skew_v,
                "excess_kurtosis": kurt_v,
                "skewness_convention": "adjusted Fisher-Pearson G1",
                "kurtosis_convention": "adjusted excess kurtosis G2 (normal=0)",
            },
            undefined=undef,
            checks=_base_checks(int(arr.size), miss, inf_n),
        )

    if tool_id == "descriptive:mean":
        p = cast(ColumnParam, params)
        s, miss, inf_n = _extract_numeric_series(df, p.column)
        arr = s.to_numpy(dtype="float64")
        val = _safe_float(float(np.mean(arr))) if arr.size > 0 else None
        undef = (
            [UndefinedMetricExplanation(metric_name="mean", reason="No finite values.")]
            if val is None
            else []
        )
        return ComputationOutput(
            method_name="Arithmetic Mean",
            valid_sample_count=int(arr.size),
            values={"mean": val, "count": int(arr.size), "missing_count": miss},
            undefined=undef,
            checks=_base_checks(int(arr.size), miss, inf_n),
        )

    if tool_id == "descriptive:median":
        p = cast(ColumnParam, params)
        s, miss, inf_n = _extract_numeric_series(df, p.column)
        arr = s.to_numpy(dtype="float64")
        val = _safe_float(float(np.median(arr))) if arr.size > 0 else None
        undef = (
            [UndefinedMetricExplanation(metric_name="median", reason="No finite values.")]
            if val is None
            else []
        )
        return ComputationOutput(
            method_name="Sample Median (linear interpolation)",
            valid_sample_count=int(arr.size),
            values={"median": val, "count": int(arr.size), "missing_count": miss},
            undefined=undef,
            checks=_base_checks(int(arr.size), miss, inf_n),
        )

    if tool_id == "descriptive:mode":
        p = cast(ColumnParam, params)
        _require_column(df, p.column)
        raw = cast(pd.Series, df[p.column])
        miss = int(raw.isna().sum())
        non_null = raw.dropna()
        if non_null.empty:
            return ComputationOutput(
                method_name="Statistical Mode",
                valid_sample_count=0,
                values={"modes": [], "frequency": 0, "is_multimodal": False, "missing_count": miss},
                undefined=[
                    UndefinedMetricExplanation(
                        metric_name="mode", reason="No non-null values in column."
                    )
                ],
                checks=_base_checks(0, miss, 0),
            )
        vc = non_null.value_counts(dropna=True)
        top_freq = int(vc.iloc[0])
        tied = cast(pd.Series, vc[vc == top_freq])
        total_modes = int(tied.shape[0])
        modes_truncated = total_modes > _MAX_MODES
        # Bound sorting and serialization on high-cardinality all-unique columns.
        sample_keys = tied.index.tolist()[:_MAX_MODES] if modes_truncated else tied.index.tolist()
        modes = sorted([sanitize_json_value(v) for v in sample_keys], key=lambda x: str(x))
        warnings: list[WarningItem] = []
        if total_modes > 1:
            warnings.append(
                WarningItem(
                    code="MULTIMODAL_TIE",
                    message=f"Column '{p.column}' has {total_modes} tied modal values.",
                    non_dismissible=True,
                )
            )
        if modes_truncated:
            warnings.append(
                WarningItem(
                    code="MODES_TRUNCATED",
                    message=f"Returned {_MAX_MODES} of {total_modes} tied modal values.",
                    non_dismissible=True,
                )
            )
        return ComputationOutput(
            method_name="Statistical Mode",
            valid_sample_count=int(non_null.shape[0]),
            values={
                "modes": modes,
                "total_modes": total_modes,
                "modes_truncated": modes_truncated,
                "frequency": top_freq,
                "is_multimodal": total_modes > 1,
                "missing_count": miss,
            },
            warnings=warnings,
            checks=_base_checks(int(non_null.shape[0]), miss, 0),
        )

    if tool_id in ("descriptive:variance", "descriptive:stddev"):
        p = cast(DescriptiveVarianceParams, params)
        s, miss, inf_n = _extract_numeric_series(df, p.column)
        arr = s.to_numpy(dtype="float64")
        min_n = 2 if p.ddof == 1 else 1
        metric_key = "variance" if tool_id == "descriptive:variance" else "stddev"
        if arr.size < min_n:
            return ComputationOutput(
                method_name=f"{metric_key.title()} (ddof={p.ddof})",
                valid_sample_count=int(arr.size),
                values={metric_key: None, "ddof": p.ddof, "count": int(arr.size)},
                undefined=[
                    UndefinedMetricExplanation(
                        metric_name=metric_key,
                        reason=f"{metric_key} with ddof={p.ddof} requires n >= {min_n}.",
                    )
                ],
                checks=_base_checks(int(arr.size), miss, inf_n),
            )
        var_v = float(np.var(arr, ddof=p.ddof))
        out_v = _safe_float(var_v if metric_key == "variance" else math.sqrt(var_v))
        return ComputationOutput(
            method_name=f"{metric_key.title()} (ddof={p.ddof})",
            valid_sample_count=int(arr.size),
            values={metric_key: out_v, "ddof": p.ddof, "count": int(arr.size)},
            checks=_base_checks(int(arr.size), miss, inf_n),
        )

    if tool_id == "descriptive:range":
        p = cast(ColumnParam, params)
        s, miss, inf_n = _extract_numeric_series(df, p.column)
        arr = s.to_numpy(dtype="float64")
        if arr.size == 0:
            return ComputationOutput(
                method_name="Min / Max / Range",
                valid_sample_count=0,
                values={"min": None, "max": None, "range": None, "count": 0},
                undefined=[
                    UndefinedMetricExplanation(metric_name="range", reason="No finite values.")
                ],
                checks=_base_checks(0, miss, inf_n),
            )
        min_v = float(np.min(arr))
        max_v = float(np.max(arr))
        return ComputationOutput(
            method_name="Min / Max / Range",
            valid_sample_count=int(arr.size),
            values={
                "min": _safe_float(min_v),
                "max": _safe_float(max_v),
                "range": _safe_float(max_v - min_v),
                "count": int(arr.size),
            },
            checks=_base_checks(int(arr.size), miss, inf_n),
        )

    if tool_id == "descriptive:quantiles":
        p = cast(DescriptiveQuantilesParams, params)
        s, miss, inf_n = _extract_numeric_series(df, p.column)
        arr = s.to_numpy(dtype="float64")
        if arr.size == 0:
            return ComputationOutput(
                method_name=f"Quantiles ({p.interpolation} interpolation)",
                valid_sample_count=0,
                values={"quantiles": {}, "interpolation": p.interpolation},
                undefined=[
                    UndefinedMetricExplanation(metric_name="quantiles", reason="No finite values.")
                ],
                checks=_base_checks(0, miss, inf_n),
            )
        q_out: dict[str, float | None] = {}
        for q in p.quantiles:
            q_out[f"{q:g}"] = _safe_float(float(np.quantile(arr, q, method=p.interpolation)))
        return ComputationOutput(
            method_name=f"Quantiles ({p.interpolation} interpolation)",
            valid_sample_count=int(arr.size),
            values={"quantiles": q_out, "interpolation": p.interpolation},
            checks=_base_checks(int(arr.size), miss, inf_n),
        )

    if tool_id == "descriptive:frequency":
        p = cast(DescriptiveFrequencyParams, params)
        _require_column(df, p.column)
        raw = cast(pd.Series, df[p.column])
        total_rows = int(raw.shape[0])
        miss = int(raw.isna().sum())
        vc = raw.value_counts(dropna=not p.include_null).head(p.top_n)
        denom = total_rows if p.include_null else max(0, total_rows - miss)
        items = [
            {
                "value": None if bool(pd.isna(k)) else sanitize_json_value(k),
                "count": int(v),
                "proportion": _safe_float(int(v) / denom) if denom > 0 else None,
            }
            for k, v in vc.items()
        ]
        return ComputationOutput(
            method_name="Frequency Distribution",
            valid_sample_count=denom,
            values={"items": items, "total_rows": total_rows, "missing_count": miss},
            checks=_base_checks(denom, miss, 0),
        )

    if tool_id in ("descriptive:skewness", "descriptive:kurtosis"):
        p = cast(ColumnParam, params)
        s, miss, inf_n = _extract_numeric_series(df, p.column)
        arr = s.to_numpy(dtype="float64")
        skew_v, skew_r, kurt_v, kurt_r = _compute_skewness_excess_kurtosis(arr)
        is_skew = tool_id == "descriptive:skewness"
        val = skew_v if is_skew else kurt_v
        reason = skew_r if is_skew else kurt_r
        key = "skewness" if is_skew else "excess_kurtosis"
        undef = (
            [UndefinedMetricExplanation(metric_name=key, reason=reason)]
            if reason is not None
            else []
        )
        return ComputationOutput(
            method_name=(
                "Adjusted Fisher-Pearson Skewness (G1)"
                if is_skew
                else "Adjusted Excess Kurtosis (G2, normal=0)"
            ),
            valid_sample_count=int(arr.size),
            values={key: val, "count": int(arr.size)},
            undefined=undef,
            checks=_base_checks(int(arr.size), miss, inf_n),
        )

    if tool_id in (
        "descriptive:grouped_summary",
        "eda:grouped_comparison",
        "business:grouped_kpis",
    ):
        p = cast(GroupedSummaryParams, params)
        groups, valid_n, total_groups, missing_n, non_finite_n = _group_records(
            df,
            group_col=p.group_column,
            value_col=p.value_column,
            max_groups=p.max_groups,
        )
        warnings: list[WarningItem] = []
        if total_groups > p.max_groups:
            warnings.append(
                WarningItem(
                    code="GROUPS_TRUNCATED",
                    message=f"Returned {p.max_groups} of {total_groups} groups.",
                    non_dismissible=True,
                )
            )
        return ComputationOutput(
            method_name="Grouped Summary & KPIs",
            valid_sample_count=valid_n,
            values={
                "groups": groups,
                "total_groups": total_groups,
                "truncated": total_groups > p.max_groups,
            },
            warnings=warnings,
            checks=_base_checks(valid_n, missing_n, non_finite_n),
        )

    if tool_id == "eda:univariate":
        p = cast(EdaUnivariateParams, params)
        _require_column(df, p.column)
        raw = cast(pd.Series, df[p.column])
        if pd.api.types.is_numeric_dtype(raw) and not pd.api.types.is_bool_dtype(raw):
            s, miss, inf_n = _extract_numeric_series(df, p.column)
            arr = s.to_numpy(dtype="float64")
            stats = _compute_numeric_stats(arr)
            hist_counts: list[int] = []
            hist_edges: list[float] = []
            if arr.size > 0:
                cnts, edges = np.histogram(arr, bins=p.bins)
                hist_counts = [int(c) for c in cnts.tolist()]
                hist_edges = [normalize_float(float(e)) for e in edges.tolist()]
            return ComputationOutput(
                method_name="Univariate Numeric EDA",
                valid_sample_count=int(arr.size),
                values={
                    "kind": "numeric",
                    "summary": stats,
                    "histogram_counts": hist_counts,
                    "histogram_edges": hist_edges,
                    "missing_count": miss,
                    "non_finite_count": inf_n,
                },
                checks=_base_checks(int(arr.size), miss, inf_n),
            )
        miss = int(raw.isna().sum())
        non_null = raw.dropna()
        cardinality = int(non_null.nunique())
        vc = non_null.value_counts(dropna=True).head(p.top_n)
        warnings_cat: list[WarningItem] = []
        if cardinality > p.top_n:
            warnings_cat.append(
                WarningItem(
                    code="TOP_VALUES_TRUNCATED",
                    message=f"Returned top {p.top_n} of {cardinality} unique values.",
                    non_dismissible=True,
                )
            )
        return ComputationOutput(
            method_name="Univariate Categorical EDA",
            valid_sample_count=int(non_null.shape[0]),
            values={
                "kind": "categorical",
                "cardinality": cardinality,
                "truncated": cardinality > p.top_n,
                "top_values": [
                    {"value": sanitize_json_value(k), "count": int(v)} for k, v in vc.items()
                ],
                "missing_count": miss,
            },
            warnings=warnings_cat,
            checks=_base_checks(int(non_null.shape[0]), miss, 0),
        )

    if tool_id in ("correlation:pearson", "correlation:spearman", "eda:bivariate"):
        p = cast(PairedColumnsParams, params)
        ax, ay, dropped = _paired_finite(df, p.x_column, p.y_column)
        pr, p_reason = _pearson_pair(ax, ay)
        sr, s_reason = _spearman_pair(ax, ay)
        undef = []
        if tool_id == "correlation:pearson":
            if p_reason:
                undef.append(UndefinedMetricExplanation(metric_name="pearson_r", reason=p_reason))
            vals: dict[str, Any] = {
                "pearson_r": pr,
                "paired_count": int(ax.size),
                "excluded_rows": dropped,
            }
            mname = "Pearson Product-Moment Correlation"
        elif tool_id == "correlation:spearman":
            if s_reason:
                undef.append(
                    UndefinedMetricExplanation(metric_name="spearman_rho", reason=s_reason)
                )
            vals = {
                "spearman_rho": sr,
                "paired_count": int(ax.size),
                "excluded_rows": dropped,
            }
            mname = "Spearman Rank Correlation (average tie ranks)"
        else:
            if p_reason:
                undef.append(UndefinedMetricExplanation(metric_name="pearson_r", reason=p_reason))
            if s_reason:
                undef.append(
                    UndefinedMetricExplanation(metric_name="spearman_rho", reason=s_reason)
                )
            vals = {
                "pearson_r": pr,
                "spearman_rho": sr,
                "paired_count": int(ax.size),
                "excluded_rows": dropped,
            }
            mname = "Bivariate Association Analysis"
        return ComputationOutput(
            method_name=mname,
            valid_sample_count=int(ax.size),
            values=vals,
            undefined=undef,
            warnings=[_NON_CAUSAL_WARNING],
            checks=_base_checks(int(ax.size), dropped, 0),
        )

    if tool_id == "eda:cross_tabulation":
        p = cast(CrossTabulationParams, params)
        _require_column(df, p.row_column)
        _require_column(df, p.column_column)
        work = df[[p.row_column, p.column_column]].dropna()
        row_cats = sorted(
            cast(pd.Series, work[p.row_column]).unique().tolist(), key=lambda x: str(x)
        )
        col_cats = sorted(
            cast(pd.Series, work[p.column_column]).unique().tolist(), key=lambda x: str(x)
        )
        if len(row_cats) > p.max_categories or len(col_cats) > p.max_categories:
            raise ValidationAppError(
                f"Cross-tabulation cardinality exceeds max_categories={p.max_categories}."
            )
        ct = pd.crosstab(work[p.row_column], work[p.column_column])
        ct_table = [
            {
                "row_label": sanitize_json_value(rk),
                "counts": {str(ck): int(cast(Any, ct.loc[rk, ck])) for ck in col_cats},
            }
            for rk in row_cats
        ]
        return ComputationOutput(
            method_name="Cross-Tabulation Contingency Table",
            valid_sample_count=int(work.shape[0]),
            values={
                "rows": [sanitize_json_value(r) for r in row_cats],
                "columns": [sanitize_json_value(c) for c in col_cats],
                "table": ct_table,
                "total_count": int(work.shape[0]),
            },
            checks=_base_checks(int(work.shape[0]), int(df.shape[0] - work.shape[0]), 0),
        )

    if tool_id == "eda:correlation_matrix":
        p = cast(CorrelationMatrixParams, params)
        cols = list(p.columns)
        for col in cols:
            _require_column(df, col)
        matrix: dict[str, dict[str, float | None]] = {c: {} for c in cols}
        undef = []
        for i, ci in enumerate(cols):
            for j, cj in enumerate(cols):
                ax, ay, _dropped = _paired_finite(df, ci, cj)
                r, reason = (
                    _pearson_pair(ax, ay) if p.method == "pearson" else _spearman_pair(ax, ay)
                )
                matrix[ci][cj] = r
                if i < j and reason is not None:
                    undef.append(
                        UndefinedMetricExplanation(metric_name=f"{ci}:{cj}", reason=reason)
                    )
        return ComputationOutput(
            method_name=f"Correlation Matrix ({p.method})",
            valid_sample_count=int(df.shape[0]),
            values={"method": p.method, "columns": cols, "matrix": matrix},
            undefined=undef,
            warnings=[_NON_CAUSAL_WARNING],
            checks=_base_checks(int(df.shape[0]), 0, 0),
        )

    if tool_id == "eda:distribution_comparison":
        p = cast(DistributionComparisonParams, params)
        groups, valid_n, total_groups, missing_n, non_finite_n = _group_records(
            df,
            group_col=p.group_column,
            value_col=p.value_column,
            max_groups=p.max_groups,
        )
        warnings_dc: list[WarningItem] = []
        if total_groups > p.max_groups:
            warnings_dc.append(
                WarningItem(
                    code="GROUPS_TRUNCATED",
                    message=f"Returned {p.max_groups} of {total_groups} groups.",
                    non_dismissible=True,
                )
            )
        return ComputationOutput(
            method_name="Grouped Distribution Comparison",
            valid_sample_count=valid_n,
            values={
                "groups": groups,
                "total_groups": total_groups,
                "truncated": total_groups > p.max_groups,
            },
            warnings=warnings_dc,
            checks=_base_checks(valid_n, missing_n, non_finite_n),
        )

    if tool_id == "business:growth_rate":
        p = cast(BusinessGrowthRateParams, params)
        _require_column(df, p.period_column)
        _require_column(df, p.value_column)
        val_s = cast(pd.Series, df[p.value_column])
        if pd.api.types.is_bool_dtype(val_s) or not pd.api.types.is_numeric_dtype(val_s):
            raise ValidationAppError(f"Column '{p.value_column}' must be numeric (non-boolean).")
        vals_arr = val_s.to_numpy(dtype="float64", na_value=np.nan)
        missing_n = int(np.isnan(vals_arr).sum())
        non_finite_n = int(np.isinf(vals_arr).sum())
        work = cast(pd.DataFrame, df[[p.period_column]].copy())
        work["_val"] = np.where(np.isfinite(vals_arr), vals_arr, np.nan)
        agg = cast(
            pd.Series,
            work.dropna(subset=[p.period_column])
            .groupby(p.period_column, sort=True)["_val"]
            .sum(min_count=1),
        )
        all_periods = list(agg.index)
        truncated = len(all_periods) > p.max_periods
        periods = all_periods[: p.max_periods]
        warnings_gr: list[WarningItem] = []
        if truncated:
            warnings_gr.append(
                WarningItem(
                    code="PERIODS_TRUNCATED",
                    message=f"Returned {p.max_periods} of {len(all_periods)} periods.",
                    non_dismissible=True,
                )
            )
        items: list[dict[str, Any]] = []
        undef = []
        prev_val: float | None = None
        for idx, per in enumerate(periods):
            raw_v = cast(Any, agg.loc[per])
            cur_v = None if pd.isna(raw_v) else _safe_float(float(raw_v))
            growth: float | None = None
            if idx > 0:
                if prev_val is None or cur_v is None:
                    undef.append(
                        UndefinedMetricExplanation(
                            metric_name=f"growth_rate:{per}",
                            reason="Missing current or prior period value.",
                        )
                    )
                elif prev_val == 0.0:
                    undef.append(
                        UndefinedMetricExplanation(
                            metric_name=f"growth_rate:{per}",
                            reason="Zero prior period value; percentage growth is undefined.",
                        )
                    )
                else:
                    growth = _safe_float((cur_v - prev_val) / prev_val)
            items.append(
                {"period": sanitize_json_value(per), "value": cur_v, "growth_rate": growth}
            )
            prev_val = cur_v
        return ComputationOutput(
            method_name="Period-over-Period Growth Rate ((current - prior) / prior)",
            valid_sample_count=len(periods),
            values={"items": items, "total_periods": len(all_periods), "truncated": truncated},
            units={"growth_rate": "ratio"},
            undefined=undef,
            warnings=warnings_gr,
            checks=_base_checks(len(periods), missing_n, non_finite_n),
        )

    if tool_id == "business:trend_analysis":
        p = cast(BusinessTrendParams, params)
        _require_column(df, p.period_column)
        _require_column(df, p.value_column)
        val_s = cast(pd.Series, df[p.value_column])
        if pd.api.types.is_bool_dtype(val_s) or not pd.api.types.is_numeric_dtype(val_s):
            raise ValidationAppError(f"Column '{p.value_column}' must be numeric (non-boolean).")
        vals_arr = val_s.to_numpy(dtype="float64", na_value=np.nan)
        missing_n = int(np.isnan(vals_arr).sum())
        non_finite_n = int(np.isinf(vals_arr).sum())
        work = cast(pd.DataFrame, df[[p.period_column]].copy())
        work["_val"] = np.where(np.isfinite(vals_arr), vals_arr, np.nan)
        agg = cast(
            pd.Series,
            work.dropna(subset=[p.period_column])
            .groupby(p.period_column, sort=True)["_val"]
            .sum(min_count=1),
        )
        all_periods = list(agg.index)
        truncated = len(all_periods) > p.max_periods
        periods = all_periods[: p.max_periods]
        warnings_tr: list[WarningItem] = []
        if truncated:
            warnings_tr.append(
                WarningItem(
                    code="PERIODS_TRUNCATED",
                    message=f"Returned {p.max_periods} of {len(all_periods)} periods.",
                    non_dismissible=True,
                )
            )
        if not periods:
            return ComputationOutput(
                method_name="Base-Period Index Trend Analysis (current / base * 100)",
                valid_sample_count=0,
                values={
                    "base_period": None,
                    "items": [],
                    "total_periods": 0,
                    "truncated": False,
                },
                undefined=[
                    UndefinedMetricExplanation(
                        metric_name="trend_index", reason="No valid periods available."
                    )
                ],
                checks=_base_checks(0, missing_n, non_finite_n),
            )
        base_key = periods[0]
        if p.base_period is not None:
            matched = [k for k in periods if str(k) == p.base_period]
            if not matched:
                raise ValidationAppError(f"Base period '{p.base_period}' not found.")
            base_key = matched[0]
        raw_base = cast(Any, agg.loc[base_key])
        base_val = None if pd.isna(raw_base) else _safe_float(float(raw_base))
        undef = []
        if base_val is None or base_val == 0.0:
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="trend_index",
                    reason="Base period value is missing or zero; index is undefined.",
                )
            )
        items = []
        for per in periods:
            raw_v = cast(Any, agg.loc[per])
            cur_v = None if pd.isna(raw_v) else _safe_float(float(raw_v))
            idx_val = (
                _safe_float((cur_v / base_val) * 100.0)
                if (cur_v is not None and base_val is not None and base_val != 0.0)
                else None
            )
            items.append({"period": sanitize_json_value(per), "value": cur_v, "index": idx_val})
        return ComputationOutput(
            method_name="Base-Period Index Trend Analysis (current / base * 100)",
            valid_sample_count=len(periods),
            values={
                "base_period": sanitize_json_value(base_key),
                "items": items,
                "total_periods": len(all_periods),
                "truncated": truncated,
            },
            units={"index": "index_100"},
            undefined=undef,
            warnings=warnings_tr,
            checks=_base_checks(len(periods), missing_n, non_finite_n),
        )

    if tool_id == "business:profitability":
        p = cast(BusinessProfitabilityParams, params)
        rev_s, rev_miss, rev_inf = _extract_numeric_series(df, p.revenue_column)
        cost_s, cost_miss, cost_inf = _extract_numeric_series(df, p.cost_column)
        _ = rev_s, cost_s
        work = df[[p.revenue_column, p.cost_column]].copy()
        rev_num = cast(pd.Series, pd.to_numeric(work[p.revenue_column], errors="coerce")).astype(
            "float64"
        )
        cost_num = cast(pd.Series, pd.to_numeric(work[p.cost_column], errors="coerce")).astype(
            "float64"
        )
        work["rev"] = rev_num
        work["cost"] = cost_num
        finite_mask = np.isfinite(rev_num.to_numpy(dtype="float64")) & np.isfinite(
            cost_num.to_numpy(dtype="float64")
        )
        valid_rows = work.loc[finite_mask]
        total_rev = float(valid_rows["rev"].sum()) if not valid_rows.empty else 0.0
        total_cost = float(valid_rows["cost"].sum()) if not valid_rows.empty else 0.0
        gross_profit = _safe_float(total_rev - total_cost) if not valid_rows.empty else None
        margin = (
            _safe_float((total_rev - total_cost) / total_rev)
            if (not valid_rows.empty and total_rev != 0.0)
            else None
        )
        undef = []
        if valid_rows.empty:
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="profit_margin", reason="No paired finite revenue/cost rows."
                )
            )
        elif total_rev == 0.0:
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="profit_margin",
                    reason="Total revenue is zero; profit margin is undefined.",
                )
            )
        return ComputationOutput(
            method_name="Basic Profitability & Margin ((revenue - cost) / revenue)",
            valid_sample_count=int(valid_rows.shape[0]),
            values={
                "total_revenue": _safe_float(total_rev) if not valid_rows.empty else None,
                "total_cost": _safe_float(total_cost) if not valid_rows.empty else None,
                "gross_profit": gross_profit,
                "profit_margin": margin,
            },
            units={"profit_margin": "ratio"},
            undefined=undef,
            checks=_base_checks(
                int(valid_rows.shape[0]),
                max(rev_miss, cost_miss),
                max(rev_inf, cost_inf),
            ),
        )

    raise ValidationAppError(
        f"Analytical tool '{tool_id}' is not authorized in Core MVP.",
        code="TOOL_NOT_AVAILABLE",
    )
