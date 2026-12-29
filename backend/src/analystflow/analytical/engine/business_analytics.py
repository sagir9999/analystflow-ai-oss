"""Deterministic Phase 6.2 Advanced Business Analytics (8 Conditional V1 tools, manual-only).

Zero new dependencies — implemented strictly with locked NumPy and Pandas:
- business:contribution
- business:pareto_analysis
- business:horizontal_analysis
- business:common_size
- business:variance_analysis
- business:liquidity_ratios
- business:solvency_ratios
- business:efficiency_ratios

Numerical & governance invariants:
- Explicit denominators, units, period ordering, annualization, and favorability direction.
- Zero/negative denominators, missing data, non-finite values, duplicate periods, and unit
  inconsistencies never silently substitute invented numbers.
- Bounded outputs with explicit `truncated` / `warnings` / `undefined_explanations`.
- Critical validation failures propagate cleanly so runner marks result
  `governance_status="blocked"`.
"""

from __future__ import annotations

import math
import re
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
from analystflow.analytical.engine.parameters import (
    BusinessCommonSizeParams,
    BusinessContributionParams,
    BusinessEfficiencyParams,
    BusinessHorizontalParams,
    BusinessLiquidityParams,
    BusinessParetoParams,
    BusinessSolvencyParams,
    BusinessVarianceParams,
)
from analystflow.analytical.numerical import normalize_float, sanitize_json_value
from analystflow.core.errors import ValidationAppError


def _require_col(df: pd.DataFrame, col: str) -> None:
    if col not in df.columns:
        raise ValidationAppError(
            f"Column '{col}' was not found in dataset.",
            code="COLUMN_NOT_FOUND",
        )


def _safe_float(val: float | None) -> float | None:
    if val is None or not math.isfinite(val):
        return None
    return normalize_float(float(val))


def _safe_div(num: float | None, den: float | None, *, scale: float = 1.0) -> float | None:
    if num is None or den is None or not math.isfinite(num) or not math.isfinite(den):
        return None
    if den == 0.0:
        return None
    return _safe_float((num / den) * scale)


def _coerce_numeric(df: pd.DataFrame, col: str) -> tuple[pd.Series, int, int]:
    """Coerce a column to float64, rejecting non-numeric garbage while counting missing/inf."""
    _require_col(df, col)
    raw = cast(pd.Series, df[col])
    missing_n = int(raw.isna().sum())
    if pd.api.types.is_bool_dtype(raw.dtype):
        raise ValidationAppError(
            f"Column '{col}' is boolean and cannot be used as a numeric financial metric.",
            code="INVALID_COLUMN_TYPE",
        )
    num = cast(pd.Series, pd.to_numeric(raw, errors="coerce")).astype("float64")
    coerced_missing = int(num.isna().sum()) - missing_n
    if coerced_missing > 0 and int(num.notna().sum()) == 0:
        raise ValidationAppError(
            f"Column '{col}' contains no valid numeric values.",
            code="INVALID_COLUMN_TYPE",
        )
    arr = num.to_numpy(dtype="float64")
    non_finite_n = int(np.isinf(arr).sum())
    clean = num.where(np.isfinite(arr), np.nan)
    return clean, missing_n + coerced_missing, non_finite_n


def _validate_consistent_unit(
    df: pd.DataFrame, *, declared_unit: str, unit_column: str | None
) -> str:
    if unit_column is None:
        return declared_unit
    _require_col(df, unit_column)
    non_null = df[unit_column].dropna().astype(str).str.strip()
    distinct = sorted({v for v in non_null.tolist() if v})
    if len(distinct) > 1:
        raise ValidationAppError(
            f"Inconsistent units detected in column '{unit_column}': {distinct[:5]}.",
            code="INCONSISTENT_UNITS",
        )
    if len(distinct) == 1:
        if declared_unit != "unspecified" and distinct[0] != declared_unit:
            raise ValidationAppError(
                f"Declared unit '{declared_unit}' does not match column unit '{distinct[0]}'.",
                code="INCONSISTENT_UNITS",
            )
        return distinct[0]
    return declared_unit


def _base_checks(
    valid_n: int,
    missing_n: int,
    non_finite_n: int,
    extra: list[ValidationCheckOutcome] | None = None,
) -> list[ValidationCheckOutcome]:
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
                f"Evaluated {valid_n} valid observation(s)."
                if valid_n > 0
                else "No valid observations available; metrics returned as null."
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
    if extra:
        checks.extend(extra)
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


_QUARTER_RE = re.compile(r"^(\d{4})-Q([1-4])$")


def _period_sort_key(val: Any) -> tuple[int, Any]:
    s = str(val)
    if _QUARTER_RE.match(s):
        return (0, int(cast(Any, pd.Period(s, freq="Q")).to_timestamp().value))
    try:
        dt = pd.to_datetime(s, errors="raise")
        return (0, int(dt.value))
    except (ValueError, TypeError):
        return (1, s)


def _compute_contribution(df: pd.DataFrame, p: BusinessContributionParams) -> dict[str, Any]:
    _require_col(df, p.category_column)
    unit = _validate_consistent_unit(df, declared_unit=p.unit, unit_column=p.unit_column)
    vals, miss_n, inf_n = _coerce_numeric(df, p.value_column)

    work = pd.DataFrame({"cat": df[p.category_column], "val": vals})
    valid = work.dropna(subset=["cat", "val"])
    warnings: list[WarningItem] = []
    undef: list[UndefinedMetricExplanation] = []
    extra_checks: list[ValidationCheckOutcome] = []

    if valid.empty:
        return {
            "method_name": "Segment Contribution Share (value_i / total)",
            "valid_sample_count": 0,
            "values": {
                "unit": unit,
                "total_value": None,
                "items": [],
                "total_categories": 0,
                "truncated": False,
                "allow_negative_values": p.allow_negative_values,
            },
            "units": {"value": unit, "contribution_share": "ratio", "contribution_pct": "percent"},
            "undefined": [
                UndefinedMetricExplanation(
                    metric_name="contribution_share",
                    reason="No valid paired category/value observations.",
                )
            ],
            "warnings": warnings,
            "checks": _base_checks(0, miss_n, inf_n),
        }

    agg = cast(pd.Series, valid.groupby("cat", dropna=True, sort=True)["val"].sum())
    agg_arr = agg.to_numpy(dtype="float64")
    neg_count = int((agg_arr < 0.0).sum())
    has_pos = bool((agg_arr > 0.0).any())
    has_neg = neg_count > 0
    total = _safe_float(float(np.sum(agg_arr)))

    if has_neg and not p.allow_negative_values:
        extra_checks.append(
            ValidationCheckOutcome(
                check_code="NEGATIVE_VALUES_DISALLOWED",
                level=ValidationLevel.NUMERICAL,
                severity=ValidationSeverity.CRITICAL,
                passed=False,
                message=(
                    f"{neg_count} categories contain negative totals while "
                    "allow_negative_values=False."
                ),
            )
        )
        warnings.append(
            WarningItem(
                code="NEGATIVE_VALUES_DISALLOWED",
                message="Negative category totals detected; contribution share blocked.",
                non_dismissible=True,
            )
        )
    elif has_neg and has_pos:
        warnings.append(
            WarningItem(
                code="MIXED_SIGN_CONTRIBUTION",
                message=(
                    "Both positive and negative category totals exist; shares may exceed 100% "
                    "or appear negative."
                ),
                non_dismissible=True,
            )
        )

    shares_defined = (
        total is not None and total != 0.0 and not (has_neg and not p.allow_negative_values)
    )
    if not shares_defined:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="contribution_share",
                reason=(
                    "Negative values disallowed by parameter."
                    if (has_neg and not p.allow_negative_values)
                    else "Total value is zero or non-finite; share is undefined."
                ),
            )
        )

    ordered = cast(pd.Series, agg.sort_values(ascending=False, kind="mergesort"))
    all_cats = list(ordered.index)
    truncated = len(all_cats) > p.max_categories
    if truncated:
        warnings.append(
            WarningItem(
                code="CATEGORIES_TRUNCATED",
                message=f"Returned {p.max_categories} of {len(all_cats)} categories.",
                non_dismissible=True,
            )
        )

    items = []
    for cat in all_cats[: p.max_categories]:
        v = _safe_float(float(cast(Any, ordered.loc[cat])))
        share = _safe_div(v, total) if shares_defined else None
        pct = _safe_div(v, total, scale=100.0) if shares_defined else None
        items.append(
            {
                "category": sanitize_json_value(cat),
                "value": v,
                "contribution_share": share,
                "contribution_pct": pct,
            }
        )

    return {
        "method_name": "Segment Contribution Share (value_i / total)",
        "valid_sample_count": int(valid.shape[0]),
        "values": {
            "unit": unit,
            "total_value": total,
            "items": items,
            "total_categories": len(all_cats),
            "truncated": truncated,
            "allow_negative_values": p.allow_negative_values,
        },
        "units": {"value": unit, "contribution_share": "ratio", "contribution_pct": "percent"},
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(int(valid.shape[0]), miss_n, inf_n, extra_checks),
    }


def _compute_pareto(df: pd.DataFrame, p: BusinessParetoParams) -> dict[str, Any]:
    _require_col(df, p.category_column)
    unit = _validate_consistent_unit(df, declared_unit=p.unit, unit_column=p.unit_column)
    vals, miss_n, inf_n = _coerce_numeric(df, p.value_column)

    work = pd.DataFrame({"cat": df[p.category_column], "val": vals})
    valid = work.dropna(subset=["cat", "val"])
    warnings: list[WarningItem] = []
    undef: list[UndefinedMetricExplanation] = []
    extra_checks: list[ValidationCheckOutcome] = []

    if valid.empty:
        return {
            "method_name": "Pareto Concentration Analysis (80/20 Ranking)",
            "valid_sample_count": 0,
            "values": {
                "unit": unit,
                "total_value": None,
                "pareto_threshold": p.pareto_threshold,
                "threshold_category_count": 0,
                "items": [],
                "total_categories": 0,
                "truncated": False,
            },
            "units": {
                "value": unit,
                "share": "ratio",
                "cumulative_share": "ratio",
            },
            "undefined": [
                UndefinedMetricExplanation(
                    metric_name="pareto_analysis",
                    reason="No valid paired category/value observations.",
                )
            ],
            "warnings": warnings,
            "checks": _base_checks(0, miss_n, inf_n),
        }

    agg = cast(pd.Series, valid.groupby("cat", dropna=True, sort=True)["val"].sum())
    agg_arr = agg.to_numpy(dtype="float64")
    neg_count = int((agg_arr < 0.0).sum())
    if neg_count > 0:
        extra_checks.append(
            ValidationCheckOutcome(
                check_code="NEGATIVE_PARETO_VALUE",
                level=ValidationLevel.NUMERICAL,
                severity=ValidationSeverity.CRITICAL,
                passed=False,
                message=f"{neg_count} categories have negative totals; Pareto ranking is invalid.",
            )
        )
        warnings.append(
            WarningItem(
                code="NEGATIVE_PARETO_VALUE",
                message="Pareto concentration requires non-negative values; result blocked.",
                non_dismissible=True,
            )
        )

    total = _safe_float(float(np.sum(agg_arr)))
    valid_pareto = neg_count == 0 and total is not None and total > 0.0
    if not valid_pareto:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="cumulative_share",
                reason=(
                    "Negative category totals present."
                    if neg_count > 0
                    else "Total value is zero or non-finite; Pareto shares are undefined."
                ),
            )
        )

    # Deterministic tie-breaking: descending value, then ascending category string
    rows_raw = [(cat, float(cast(Any, agg.loc[cat]))) for cat in agg.index]
    rows_raw.sort(key=lambda x: (-x[1], str(x[0])))

    truncated = len(rows_raw) > p.max_categories
    if truncated:
        warnings.append(
            WarningItem(
                code="CATEGORIES_TRUNCATED",
                message=f"Returned {p.max_categories} of {len(rows_raw)} categories.",
                non_dismissible=True,
            )
        )

    items = []
    running = 0.0
    threshold_count = 0
    threshold_reached = False
    for rank, (cat, val) in enumerate(rows_raw, start=1):
        share = _safe_div(val, total) if valid_pareto else None
        cum_share: float | None = None
        within_head = False
        if valid_pareto and total is not None:
            running += val
            cum_share = _safe_float(min(1.0, running / total))
            if not threshold_reached:
                within_head = True
                threshold_count += 1
                if cum_share is not None and cum_share >= p.pareto_threshold:
                    threshold_reached = True
        if rank <= p.max_categories:
            items.append(
                {
                    "rank": rank,
                    "category": sanitize_json_value(cat),
                    "value": _safe_float(val),
                    "share": share,
                    "cumulative_share": cum_share,
                    "in_vital_few": within_head,
                }
            )

    return {
        "method_name": "Pareto Concentration Analysis (80/20 Ranking)",
        "valid_sample_count": int(valid.shape[0]),
        "values": {
            "unit": unit,
            "total_value": total,
            "pareto_threshold": p.pareto_threshold,
            "threshold_category_count": threshold_count if valid_pareto else 0,
            "items": items,
            "total_categories": len(rows_raw),
            "truncated": truncated,
        },
        "units": {"value": unit, "share": "ratio", "cumulative_share": "ratio"},
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(int(valid.shape[0]), miss_n, inf_n, extra_checks),
    }


def _compute_horizontal(df: pd.DataFrame, p: BusinessHorizontalParams) -> dict[str, Any]:
    _require_col(df, p.period_column)
    if p.line_item_column is not None:
        _require_col(df, p.line_item_column)
    unit = _validate_consistent_unit(df, declared_unit=p.unit, unit_column=p.unit_column)
    vals, miss_n, inf_n = _coerce_numeric(df, p.value_column)

    cols = {"period": df[p.period_column], "val": vals}
    if p.line_item_column is not None:
        cols["line_item"] = df[p.line_item_column]
    work = pd.DataFrame(cols).dropna(subset=["period", "val"])
    if p.line_item_column is not None:
        work = work.dropna(subset=["line_item"])

    warnings: list[WarningItem] = []
    undef: list[UndefinedMetricExplanation] = []
    if work.empty:
        return {
            "method_name": "Horizontal Financial Statement Analysis",
            "valid_sample_count": 0,
            "values": {
                "unit": unit,
                "base_period": None,
                "series": [],
                "truncated_periods": False,
                "truncated_line_items": False,
            },
            "units": {"value": unit, "absolute_change": unit, "percent_change": "percent"},
            "undefined": [
                UndefinedMetricExplanation(
                    metric_name="percent_change",
                    reason="No valid period observations available.",
                )
            ],
            "warnings": warnings,
            "checks": _base_checks(0, miss_n, inf_n),
        }

    # Strictly reject duplicate periods (per line item or overall) — never sum ambiguous lines.
    key_cols = ["line_item", "period"] if p.line_item_column is not None else ["period"]
    dup_mask = work.duplicated(subset=key_cols, keep=False)
    if bool(dup_mask.any()):
        raise ValidationAppError(
            f"Duplicate period entries detected on {key_cols}; horizontal analysis requires "
            "unique period keys.",
            code="DUPLICATE_PERIODS",
        )

    all_periods = sorted(work["period"].unique().tolist(), key=_period_sort_key)
    truncated_periods = len(all_periods) > p.max_periods
    periods = all_periods[: p.max_periods]
    if truncated_periods:
        warnings.append(
            WarningItem(
                code="PERIODS_TRUNCATED",
                message=f"Returned {p.max_periods} of {len(all_periods)} periods.",
                non_dismissible=True,
            )
        )

    base_period = periods[0]
    if p.base_period is not None:
        matched = [x for x in periods if str(x) == p.base_period]
        if not matched:
            raise ValidationAppError(
                f"Base period '{p.base_period}' not found.", code="BASE_PERIOD_NOT_FOUND"
            )
        base_period = matched[0]

    series_out: list[dict[str, Any]] = []
    truncated_lines = False
    if p.line_item_column is not None:
        all_lines = sorted(work["line_item"].unique().tolist(), key=str)
        truncated_lines = len(all_lines) > p.max_line_items
        if truncated_lines:
            warnings.append(
                WarningItem(
                    code="LINE_ITEMS_TRUNCATED",
                    message=f"Returned {p.max_line_items} of {len(all_lines)} line items.",
                    non_dismissible=True,
                )
            )
        groups = [(li, work.loc[work["line_item"] == li]) for li in all_lines[: p.max_line_items]]
    else:
        groups = [(None, work)]

    zero_prior_seen = False
    zero_base_seen = False
    neg_den_seen = False
    for line_name, gdf in groups:
        lookup = {row["period"]: float(cast(Any, row["val"])) for _, row in gdf.iterrows()}
        base_val = _safe_float(lookup.get(base_period))
        period_rows = []
        prior_val: float | None = None
        for per in periods:
            cur_val = _safe_float(lookup.get(per))
            abs_prev = (
                _safe_float(cur_val - prior_val)
                if (cur_val is not None and prior_val is not None)
                else None
            )
            pct_prev = (
                _safe_div(cur_val - prior_val, abs(prior_val), scale=100.0)
                if (cur_val is not None and prior_val is not None and prior_val != 0.0)
                else None
            )
            if prior_val == 0.0 and cur_val is not None:
                zero_prior_seen = True
            if base_val == 0.0 and cur_val is not None and per != base_period:
                zero_base_seen = True
            if cur_val is not None and (
                (prior_val is not None and prior_val < 0.0)
                or (base_val is not None and base_val < 0.0 and per != base_period)
            ):
                neg_den_seen = True
            abs_base = (
                _safe_float(cur_val - base_val)
                if (cur_val is not None and base_val is not None)
                else None
            )
            pct_base = (
                _safe_div(cur_val - base_val, abs(base_val), scale=100.0)
                if (cur_val is not None and base_val is not None and base_val != 0.0)
                else None
            )
            period_rows.append(
                {
                    "period": sanitize_json_value(per),
                    "value": cur_val,
                    "change_vs_prior": abs_prev,
                    "pct_change_vs_prior": pct_prev,
                    "change_vs_base": abs_base,
                    "pct_change_vs_base": pct_base,
                }
            )
            prior_val = cur_val
        series_out.append(
            {
                "line_item": sanitize_json_value(line_name) if line_name is not None else None,
                "base_value": base_val,
                "periods": period_rows,
            }
        )

    if zero_prior_seen:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="pct_change_vs_prior",
                reason="One or more prior period values are zero; percentage change is undefined.",
            )
        )
    if zero_base_seen:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="pct_change_vs_base",
                reason="Base period value is zero; percentage change vs base is undefined.",
            )
        )
    if zero_prior_seen or zero_base_seen:
        warnings.append(
            WarningItem(
                code="ZERO_DENOMINATOR",
                message="Zero prior/base period encountered; percent changes reported as null.",
                non_dismissible=True,
            )
        )
    if neg_den_seen:
        warnings.append(
            WarningItem(
                code="NEGATIVE_BASELINE_DENOMINATOR",
                message=(
                    "Negative prior or base period encountered; percentage change uses "
                    "abs(denominator) convention."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Horizontal Financial Statement Analysis",
        "valid_sample_count": int(work.shape[0]),
        "values": {
            "unit": unit,
            "base_period": sanitize_json_value(base_period),
            "series": series_out,
            "truncated_periods": truncated_periods,
            "truncated_line_items": truncated_lines,
        },
        "units": {"value": unit, "absolute_change": unit, "percent_change": "percent"},
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(int(work.shape[0]), miss_n, inf_n),
    }


def _compute_common_size(df: pd.DataFrame, p: BusinessCommonSizeParams) -> dict[str, Any]:
    _require_col(df, p.line_item_column)
    if p.period_column is not None:
        _require_col(df, p.period_column)
    unit = _validate_consistent_unit(df, declared_unit=p.unit, unit_column=p.unit_column)
    vals, miss_n, inf_n = _coerce_numeric(df, p.value_column)

    cols = {"line_item": df[p.line_item_column], "val": vals}
    if p.period_column is not None:
        cols["period"] = df[p.period_column]
    work = pd.DataFrame(cols).dropna(subset=["line_item", "val"])
    if p.period_column is not None:
        work = work.dropna(subset=["period"])

    if work.empty:
        return {
            "method_name": "Common-Size Financial Statement Scaling (line / base * 100)",
            "valid_sample_count": 0,
            "values": {
                "unit": unit,
                "base_line_item": p.base_line_item,
                "periods": [],
                "truncated_periods": False,
                "truncated_line_items": False,
            },
            "units": {"value": unit, "common_size_pct": "percent"},
            "undefined": [
                UndefinedMetricExplanation(
                    metric_name="common_size_pct", reason="No valid observations available."
                )
            ],
            "warnings": [],
            "checks": _base_checks(0, miss_n, inf_n),
        }

    key_cols = ["period", "line_item"] if p.period_column is not None else ["line_item"]
    if bool(work.duplicated(subset=key_cols, keep=False).any()):
        raise ValidationAppError(
            f"Duplicate line items detected on {key_cols}; common-size requires unique entries.",
            code="DUPLICATE_LINE_ITEM",
        )

    warnings: list[WarningItem] = []
    undef: list[UndefinedMetricExplanation] = []
    periods: list[Any]
    truncated_periods = False
    if p.period_column is not None:
        all_periods = sorted(work["period"].unique().tolist(), key=_period_sort_key)
        truncated_periods = len(all_periods) > p.max_periods
        periods = all_periods[: p.max_periods]
        if truncated_periods:
            warnings.append(
                WarningItem(
                    code="PERIODS_TRUNCATED",
                    message=f"Returned {p.max_periods} of {len(all_periods)} periods.",
                    non_dismissible=True,
                )
            )
    else:
        periods = [None]

    all_line_items = sorted(work["line_item"].unique().tolist(), key=str)
    if p.base_line_item not in {str(li) for li in all_line_items}:
        raise ValidationAppError(
            f"Base line item '{p.base_line_item}' was not found in '{p.line_item_column}'.",
            code="BASE_LINE_NOT_FOUND",
        )

    truncated_lines = len(all_line_items) > p.max_line_items
    if truncated_lines:
        warnings.append(
            WarningItem(
                code="LINE_ITEMS_TRUNCATED",
                message=f"Returned {p.max_line_items} of {len(all_line_items)} line items.",
                non_dismissible=True,
            )
        )

    period_outputs = []
    zero_or_neg_base = False
    for per in periods:
        sub = work if per is None else work.loc[work["period"] == per]
        lookup = {str(row["line_item"]): float(cast(Any, row["val"])) for _, row in sub.iterrows()}
        base_val = _safe_float(lookup.get(p.base_line_item))
        if base_val is None or base_val <= 0.0:
            zero_or_neg_base = True
        items = []
        for li in all_line_items[: p.max_line_items]:
            li_str = str(li)
            v = _safe_float(lookup.get(li_str))
            pct = (
                _safe_div(v, base_val, scale=100.0)
                if (v is not None and base_val is not None and base_val > 0.0)
                else None
            )
            items.append(
                {
                    "line_item": sanitize_json_value(li),
                    "value": v,
                    "common_size_pct": pct,
                }
            )
        period_outputs.append(
            {
                "period": sanitize_json_value(per) if per is not None else None,
                "base_value": base_val,
                "items": items,
            }
        )

    if zero_or_neg_base:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="common_size_pct",
                reason="Base line item is missing, zero, or negative; scaling is undefined.",
            )
        )
        warnings.append(
            WarningItem(
                code="INVALID_BASE_VALUE",
                message=(
                    "Zero, negative, or missing base line encountered; percentages set to null."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Common-Size Financial Statement Scaling (line / base * 100)",
        "valid_sample_count": int(work.shape[0]),
        "values": {
            "unit": unit,
            "base_line_item": p.base_line_item,
            "periods": period_outputs,
            "truncated_periods": truncated_periods,
            "truncated_line_items": truncated_lines,
        },
        "units": {"value": unit, "common_size_pct": "percent"},
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(int(work.shape[0]), miss_n, inf_n),
    }


def _compute_variance(df: pd.DataFrame, p: BusinessVarianceParams) -> dict[str, Any]:
    if p.category_column is not None:
        _require_col(df, p.category_column)
    if p.period_column is not None:
        _require_col(df, p.period_column)
    unit = _validate_consistent_unit(df, declared_unit=p.unit, unit_column=p.unit_column)
    actual, a_miss, a_inf = _coerce_numeric(df, p.actual_column)
    baseline, b_miss, b_inf = _coerce_numeric(df, p.baseline_column)

    data: dict[str, Any] = {"actual": actual, "baseline": baseline}
    if p.category_column is not None:
        data["category"] = df[p.category_column]
    if p.period_column is not None:
        data["period"] = df[p.period_column]
    work = pd.DataFrame(data).dropna(subset=["actual", "baseline"])

    warnings: list[WarningItem] = []
    undef: list[UndefinedMetricExplanation] = []
    if work.empty:
        return {
            "method_name": "Financial Variance Analysis (actual - baseline)",
            "valid_sample_count": 0,
            "values": {
                "unit": unit,
                "favorable_direction": p.favorable_direction,
                "total_actual": None,
                "total_baseline": None,
                "total_variance": None,
                "total_variance_pct": None,
                "total_favorability": "undefined",
                "items": [],
                "truncated": False,
            },
            "units": {"variance": unit, "variance_pct": "percent"},
            "undefined": [
                UndefinedMetricExplanation(
                    metric_name="variance",
                    reason="No valid paired actual/baseline observations.",
                )
            ],
            "warnings": warnings,
            "checks": _base_checks(0, max(a_miss, b_miss), max(a_inf, b_inf)),
        }

    def _classify(diff: float) -> str:
        if diff == 0.0:
            return "on_target"
        if p.favorable_direction == "higher_is_better":
            return "favorable" if diff > 0.0 else "unfavorable"
        return "favorable" if diff < 0.0 else "unfavorable"

    tot_a = _safe_float(float(cast(pd.Series, work["actual"]).sum()))
    tot_b = _safe_float(float(cast(pd.Series, work["baseline"]).sum()))
    tot_var = _safe_float(tot_a - tot_b) if (tot_a is not None and tot_b is not None) else None
    tot_pct = (
        _safe_div(tot_var, abs(tot_b), scale=100.0)
        if (tot_var is not None and tot_b is not None and tot_b != 0.0)
        else None
    )
    tot_fav = _classify(tot_var) if tot_var is not None else "undefined"

    group_cols = [c for c in ("period", "category") if c in work.columns]
    truncated = False
    zero_baseline = False
    neg_baseline = False
    items: list[dict[str, Any]] = []

    if group_cols:
        grouped = cast(
            pd.DataFrame,
            work.groupby(group_cols, dropna=False, sort=True)[["actual", "baseline"]].sum(),
        )
        rows = list(grouped.iterrows())
        truncated = len(rows) > p.max_items
        if truncated:
            warnings.append(
                WarningItem(
                    code="ITEMS_TRUNCATED",
                    message=f"Returned {p.max_items} of {len(rows)} variance items.",
                    non_dismissible=True,
                )
            )
        for key, row in rows[: p.max_items]:
            a_val = _safe_float(float(cast(Any, row["actual"])))
            b_val = _safe_float(float(cast(Any, row["baseline"])))
            diff = _safe_float(a_val - b_val) if (a_val is not None and b_val is not None) else None
            if b_val == 0.0:
                zero_baseline = True
            if b_val is not None and b_val < 0.0:
                neg_baseline = True
            pct = (
                _safe_div(diff, abs(b_val), scale=100.0)
                if (diff is not None and b_val is not None and b_val != 0.0)
                else None
            )
            item: dict[str, Any] = {
                "actual": a_val,
                "baseline": b_val,
                "variance": diff,
                "variance_pct": pct,
                "favorability": _classify(diff) if diff is not None else "undefined",
            }
            if len(group_cols) == 1:
                item[group_cols[0]] = sanitize_json_value(key)
            else:
                key_t = cast(tuple[Any, Any], key)
                item["period"] = sanitize_json_value(key_t[0])
                item["category"] = sanitize_json_value(key_t[1])
            items.append(item)
    else:
        if tot_b == 0.0:
            zero_baseline = True
        if tot_b is not None and tot_b < 0.0:
            neg_baseline = True

    if zero_baseline:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="variance_pct",
                reason="One or more baseline values are zero; percentage variance is undefined.",
            )
        )
    if neg_baseline:
        warnings.append(
            WarningItem(
                code="NEGATIVE_BASELINE_DENOMINATOR",
                message=(
                    "Negative baseline encountered; variance_pct uses abs(baseline) denominator."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Financial Variance Analysis (actual - baseline)",
        "valid_sample_count": int(work.shape[0]),
        "values": {
            "unit": unit,
            "favorable_direction": p.favorable_direction,
            "total_actual": tot_a,
            "total_baseline": tot_b,
            "total_variance": tot_var,
            "total_variance_pct": tot_pct,
            "total_favorability": tot_fav,
            "items": items,
            "truncated": truncated,
        },
        "units": {"variance": unit, "variance_pct": "percent"},
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(int(work.shape[0]), max(a_miss, b_miss), max(a_inf, b_inf)),
    }


def _compute_liquidity(df: pd.DataFrame, p: BusinessLiquidityParams) -> dict[str, Any]:
    if p.period_column is not None:
        _require_col(df, p.period_column)
    unit = _validate_consistent_unit(df, declared_unit=p.unit, unit_column=p.unit_column)
    ca, ca_m, ca_i = _coerce_numeric(df, p.current_assets_column)
    cl, cl_m, cl_i = _coerce_numeric(df, p.current_liabilities_column)
    inv: pd.Series | None = None
    cash: pd.Series | None = None
    if p.inventory_column is not None:
        inv, _, _ = _coerce_numeric(df, p.inventory_column)
    if p.cash_and_equivalents_column is not None:
        cash, _, _ = _coerce_numeric(df, p.cash_and_equivalents_column)

    data: dict[str, Any] = {"ca": ca, "cl": cl}
    if inv is not None:
        data["inv"] = inv
    if cash is not None:
        data["cash"] = cash
    if p.period_column is not None:
        data["period"] = df[p.period_column]
    work = pd.DataFrame(data).dropna(subset=["ca", "cl"])
    if p.period_column is not None:
        work = work.dropna(subset=["period"])
        if bool(work.duplicated(subset=["period"], keep=False).any()):
            raise ValidationAppError(
                "Duplicate period entries detected in liquidity ratios input.",
                code="DUPLICATE_PERIODS",
            )
        work = work.sort_values(by="period", key=lambda col: col.map(_period_sort_key))

    warnings: list[WarningItem] = []
    undef: list[UndefinedMetricExplanation] = []
    if inv is None:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="quick_ratio",
                reason="inventory_column not provided; quick ratio cannot be computed.",
            )
        )
    if cash is None:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="cash_ratio",
                reason="cash_and_equivalents_column not provided; cash ratio cannot be computed.",
            )
        )

    truncated = len(work) > p.max_periods
    if truncated:
        warnings.append(
            WarningItem(
                code="PERIODS_TRUNCATED",
                message=f"Returned {p.max_periods} of {len(work)} periods.",
                non_dismissible=True,
            )
        )

    zero_or_neg_cl = False
    items = []
    for _, row in work.iloc[: p.max_periods].iterrows():
        ca_v = _safe_float(float(row["ca"]))
        cl_v = _safe_float(float(row["cl"]))
        inv_v = _safe_float(float(row["inv"])) if ("inv" in row and pd.notna(row["inv"])) else None
        cash_v = (
            _safe_float(float(row["cash"])) if ("cash" in row and pd.notna(row["cash"])) else None
        )
        cl_valid = cl_v is not None and cl_v > 0.0
        if not cl_valid:
            zero_or_neg_cl = True
        items.append(
            {
                "period": sanitize_json_value(row["period"]) if "period" in row else None,
                "current_ratio": _safe_div(ca_v, cl_v) if cl_valid else None,
                "quick_ratio": (
                    _safe_div(ca_v - inv_v, cl_v)
                    if (cl_valid and ca_v is not None and inv_v is not None)
                    else None
                ),
                "cash_ratio": (
                    _safe_div(cash_v, cl_v) if (cl_valid and cash_v is not None) else None
                ),
            }
        )

    if zero_or_neg_cl:
        warnings.append(
            WarningItem(
                code="INVALID_CURRENT_LIABILITIES",
                message="Zero or negative current liabilities encountered; ratios set to null.",
                non_dismissible=True,
            )
        )
        undef.append(
            UndefinedMetricExplanation(
                metric_name="liquidity_ratios",
                reason="Current liabilities must be strictly positive.",
            )
        )

    return {
        "method_name": "Financial Liquidity Ratios (Current, Quick, Cash)",
        "valid_sample_count": int(work.shape[0]),
        "values": {
            "unit": unit,
            "items": items,
            "truncated": truncated,
        },
        "units": {
            "current_ratio": "ratio",
            "quick_ratio": "ratio",
            "cash_ratio": "ratio",
        },
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(int(work.shape[0]), max(ca_m, cl_m), max(ca_i, cl_i)),
    }


def _compute_solvency(df: pd.DataFrame, p: BusinessSolvencyParams) -> dict[str, Any]:
    if p.period_column is not None:
        _require_col(df, p.period_column)
    unit = _validate_consistent_unit(df, declared_unit=p.unit, unit_column=p.unit_column)
    tl, tl_m, tl_i = _coerce_numeric(df, p.total_liabilities_column)
    eq, eq_m, eq_i = _coerce_numeric(df, p.total_equity_column)
    ta, ta_m, ta_i = _coerce_numeric(df, p.total_assets_column)
    ebit: pd.Series | None = None
    interest: pd.Series | None = None
    if p.ebit_column is not None:
        ebit, _, _ = _coerce_numeric(df, p.ebit_column)
    if p.interest_expense_column is not None:
        interest, _, _ = _coerce_numeric(df, p.interest_expense_column)

    data: dict[str, Any] = {"tl": tl, "eq": eq, "ta": ta}
    if ebit is not None:
        data["ebit"] = ebit
    if interest is not None:
        data["interest"] = interest
    if p.period_column is not None:
        data["period"] = df[p.period_column]
    work = pd.DataFrame(data).dropna(subset=["tl", "eq", "ta"])
    if p.period_column is not None:
        work = work.dropna(subset=["period"])
        if bool(work.duplicated(subset=["period"], keep=False).any()):
            raise ValidationAppError(
                "Duplicate period entries detected in solvency ratios input.",
                code="DUPLICATE_PERIODS",
            )
        work = work.sort_values(by="period", key=lambda col: col.map(_period_sort_key))

    warnings: list[WarningItem] = []
    undef: list[UndefinedMetricExplanation] = []
    if ebit is None or interest is None:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="interest_coverage",
                reason="Both ebit_column and interest_expense_column are required.",
            )
        )

    truncated = len(work) > p.max_periods
    if truncated:
        warnings.append(
            WarningItem(
                code="PERIODS_TRUNCATED",
                message=f"Returned {p.max_periods} of {len(work)} periods.",
                non_dismissible=True,
            )
        )

    neg_equity_seen = False
    zero_den_seen = False
    items = []
    for _, row in work.iloc[: p.max_periods].iterrows():
        tl_v = _safe_float(float(row["tl"]))
        eq_v = _safe_float(float(row["eq"]))
        ta_v = _safe_float(float(row["ta"]))
        ebit_v = (
            _safe_float(float(row["ebit"])) if ("ebit" in row and pd.notna(row["ebit"])) else None
        )
        int_v = (
            _safe_float(float(row["interest"]))
            if ("interest" in row and pd.notna(row["interest"]))
            else None
        )
        eq_pos = eq_v is not None and eq_v > 0.0
        ta_pos = ta_v is not None and ta_v > 0.0
        if eq_v is not None and eq_v <= 0.0:
            neg_equity_seen = True
        if not ta_pos or (int_v is not None and int_v <= 0.0):
            zero_den_seen = True
        items.append(
            {
                "period": sanitize_json_value(row["period"]) if "period" in row else None,
                "debt_to_equity": _safe_div(tl_v, eq_v) if eq_pos else None,
                "debt_to_assets": _safe_div(tl_v, ta_v) if ta_pos else None,
                "equity_multiplier": _safe_div(ta_v, eq_v) if eq_pos else None,
                "interest_coverage": (
                    _safe_div(ebit_v, int_v)
                    if (ebit_v is not None and int_v is not None and int_v > 0.0)
                    else None
                ),
            }
        )

    if neg_equity_seen:
        warnings.append(
            WarningItem(
                code="NON_POSITIVE_EQUITY",
                message=(
                    "Zero or negative equity detected; debt_to_equity and equity_multiplier "
                    "reported as null to avoid misleading leverage ratios."
                ),
                non_dismissible=True,
            )
        )
        undef.append(
            UndefinedMetricExplanation(
                metric_name="debt_to_equity",
                reason="Total equity must be strictly positive.",
            )
        )
    if zero_den_seen:
        warnings.append(
            WarningItem(
                code="ZERO_DENOMINATOR",
                message="Non-positive total assets or interest expense produced null ratios.",
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Financial Solvency Ratios (D/E, D/A, Equity Multiplier, ICR)",
        "valid_sample_count": int(work.shape[0]),
        "values": {
            "unit": unit,
            "items": items,
            "truncated": truncated,
        },
        "units": {
            "debt_to_equity": "ratio",
            "debt_to_assets": "ratio",
            "equity_multiplier": "ratio",
            "interest_coverage": "ratio",
        },
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(int(work.shape[0]), max(tl_m, eq_m, ta_m), max(tl_i, eq_i, ta_i)),
    }


def _compute_efficiency(df: pd.DataFrame, p: BusinessEfficiencyParams) -> dict[str, Any]:
    if p.period_column is not None:
        _require_col(df, p.period_column)
    unit = _validate_consistent_unit(df, declared_unit=p.unit, unit_column=p.unit_column)
    rev, rev_m, rev_i = _coerce_numeric(df, p.revenue_column)
    ta, ta_m, ta_i = _coerce_numeric(df, p.total_assets_column)
    cogs: pd.Series | None = None
    inv: pd.Series | None = None
    ar: pd.Series | None = None
    if p.cogs_column is not None:
        cogs, _, _ = _coerce_numeric(df, p.cogs_column)
    if p.inventory_column is not None:
        inv, _, _ = _coerce_numeric(df, p.inventory_column)
    if p.accounts_receivable_column is not None:
        ar, _, _ = _coerce_numeric(df, p.accounts_receivable_column)

    data: dict[str, Any] = {"rev": rev, "ta": ta}
    if cogs is not None:
        data["cogs"] = cogs
    if inv is not None:
        data["inv"] = inv
    if ar is not None:
        data["ar"] = ar
    if p.period_column is not None:
        data["period"] = df[p.period_column]
    work = pd.DataFrame(data).dropna(subset=["rev", "ta"])
    if p.period_column is not None:
        work = work.dropna(subset=["period"])
        if bool(work.duplicated(subset=["period"], keep=False).any()):
            raise ValidationAppError(
                "Duplicate period entries detected in efficiency ratios input.",
                code="DUPLICATE_PERIODS",
            )
        work = work.sort_values(by="period", key=lambda col: col.map(_period_sort_key))

    warnings: list[WarningItem] = []
    undef: list[UndefinedMetricExplanation] = []
    if p.balance_basis == "average" and p.period_column is None:
        raise ValidationAppError(
            "balance_basis='average' requires period_column to order prior/current balances.",
            code="PERIOD_COLUMN_REQUIRED",
        )
    if cogs is None or inv is None:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="inventory_turnover",
                reason="Both cogs_column and inventory_column are required.",
            )
        )
    if ar is None:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="receivables_turnover",
                reason="accounts_receivable_column not provided.",
            )
        )

    truncated = len(work) > p.max_periods
    if truncated:
        warnings.append(
            WarningItem(
                code="PERIODS_TRUNCATED",
                message=f"Returned {p.max_periods} of {len(work)} periods.",
                non_dismissible=True,
            )
        )

    items = []
    prev_ta: float | None = None
    prev_inv: float | None = None
    prev_ar: float | None = None
    first_avg_skipped = False

    def _resolve_bal(cur: float | None, prev: float | None) -> float | None:
        if cur is None:
            return None
        if p.balance_basis == "ending":
            return cur
        if prev is None:
            return None
        return _safe_float((prev + cur) / 2.0)

    for _, row in work.iloc[: p.max_periods].iterrows():
        rev_v = _safe_float(float(row["rev"]))
        ta_v = _safe_float(float(row["ta"]))
        cogs_v = (
            _safe_float(float(row["cogs"])) if ("cogs" in row and pd.notna(row["cogs"])) else None
        )
        inv_v = _safe_float(float(row["inv"])) if ("inv" in row and pd.notna(row["inv"])) else None
        ar_v = _safe_float(float(row["ar"])) if ("ar" in row and pd.notna(row["ar"])) else None

        ta_den = _resolve_bal(ta_v, prev_ta)
        inv_den = _resolve_bal(inv_v, prev_inv)
        ar_den = _resolve_bal(ar_v, prev_ar)
        if p.balance_basis == "average" and prev_ta is None:
            first_avg_skipped = True

        asset_turn = _safe_div(rev_v, ta_den) if (ta_den is not None and ta_den > 0.0) else None
        inv_turn = _safe_div(cogs_v, inv_den) if (inv_den is not None and inv_den > 0.0) else None
        dio = (
            _safe_div(float(p.period_days), inv_turn)
            if (inv_turn is not None and inv_turn > 0.0)
            else None
        )
        rec_turn = _safe_div(rev_v, ar_den) if (ar_den is not None and ar_den > 0.0) else None
        dso = (
            _safe_div(float(p.period_days), rec_turn)
            if (rec_turn is not None and rec_turn > 0.0)
            else None
        )

        items.append(
            {
                "period": sanitize_json_value(row["period"]) if "period" in row else None,
                "asset_turnover": asset_turn,
                "inventory_turnover": inv_turn,
                "dio": dio,
                "receivables_turnover": rec_turn,
                "dso": dso,
            }
        )
        prev_ta = ta_v
        prev_inv = inv_v
        prev_ar = ar_v

    if first_avg_skipped:
        warnings.append(
            WarningItem(
                code="FIRST_PERIOD_AVERAGE_UNDEFINED",
                message=(
                    "First period has no prior balance for balance_basis='average'; "
                    "turnovers reported as null."
                ),
                non_dismissible=True,
            )
        )
    if p.period_days < 365:
        warnings.append(
            WarningItem(
                code="UNANNUALIZED_SUBYEAR_TURNOVER",
                message=(
                    f"Turnovers reflect the {p.period_days}-day period without annualization; "
                    "DIO/DSO use period_days directly."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Financial Efficiency Ratios (Turnover, DIO, DSO)",
        "valid_sample_count": int(work.shape[0]),
        "values": {
            "unit": unit,
            "period_days": p.period_days,
            "annualized": False,
            "balance_basis": p.balance_basis,
            "items": items,
            "truncated": truncated,
        },
        "units": {
            "asset_turnover": "turns",
            "inventory_turnover": "turns",
            "receivables_turnover": "turns",
            "dio": "days",
            "dso": "days",
        },
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(int(work.shape[0]), max(rev_m, ta_m), max(rev_i, ta_i)),
    }


def dispatch_phase62_business_tool(
    tool_id: str, df: pd.DataFrame, params: BaseModel
) -> dict[str, Any]:
    """Execute one of the 8 authorized Phase 6.2 business analytics tools."""
    if tool_id == "business:contribution":
        return _compute_contribution(df, cast(BusinessContributionParams, params))
    if tool_id == "business:pareto_analysis":
        return _compute_pareto(df, cast(BusinessParetoParams, params))
    if tool_id == "business:horizontal_analysis":
        return _compute_horizontal(df, cast(BusinessHorizontalParams, params))
    if tool_id == "business:common_size":
        return _compute_common_size(df, cast(BusinessCommonSizeParams, params))
    if tool_id == "business:variance_analysis":
        return _compute_variance(df, cast(BusinessVarianceParams, params))
    if tool_id == "business:liquidity_ratios":
        return _compute_liquidity(df, cast(BusinessLiquidityParams, params))
    if tool_id == "business:solvency_ratios":
        return _compute_solvency(df, cast(BusinessSolvencyParams, params))
    if tool_id == "business:efficiency_ratios":
        return _compute_efficiency(df, cast(BusinessEfficiencyParams, params))
    raise ValidationAppError(
        f"Tool '{tool_id}' is not implemented in Phase 6.2 business analytics.",
        code="TOOL_NOT_AVAILABLE",
    )
