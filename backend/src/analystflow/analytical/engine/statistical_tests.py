"""Deterministic Phase 6.3 Statistical Hypothesis Testing (10 Conditional V1 tools, manual-only).

Implemented with locked SciPy 1.18.1, NumPy 2.5.5, and Pandas 3.1.2:
- statistics:ttest_one_sample
- statistics:ttest_independent
- statistics:ttest_welch
- statistics:ttest_paired
- statistics:anova_one_way
- statistics:chi_square
- statistics:fisher_exact
- statistics:mann_whitney
- statistics:wilcoxon
- statistics:kruskal_wallis

Statistical & governance invariants:
- Never interprets a non-significant result as proof that H0 is true.
- Never fabricates assumption diagnostics (Shapiro-Wilk reported `unavailable` outside 3<=n<=5000).
- Explicit effect-size formulas, orientation conventions, and CI sidedness on every output.
- Rank-based tests never claim general median equality without shape/symmetry assumptions.
- One-way ANOVA never auto-substitutes Kruskal-Wallis as an equivalent test of means.
- Exact vs asymptotic vs permutation selection mirrors SciPy 1.18.1 exactly and reports method used.
- Fisher exact distinguishes `finite`, `zero`, `infinite`, and `undefined` odds ratios cleanly
  with zero silent continuity corrections.
- Chi-square discloses Yates correction status and exact Cramer's V formula.
- Degenerate inputs (zero variance, all-zero diffs, empty/small n, invalid table shape) produce
  explicit `CRITICAL` validation outcomes so runner sets `governance_status="blocked"`.
"""

from __future__ import annotations

import math
from typing import Any, cast

import numpy as np
import pandas as pd
from pydantic import BaseModel
from scipy import stats  # type: ignore[import-untyped]

from analystflow.analytical.contracts import (
    UndefinedMetricExplanation,
    ValidationCheckOutcome,
    ValidationLevel,
    ValidationSeverity,
    WarningItem,
)
from analystflow.analytical.engine.parameters import (
    StatsChiSquareParams,
    StatsFisherExactParams,
    StatsMannWhitneyParams,
    StatsMultiGroupParams,
    StatsOneSampleTTestParams,
    StatsPairedTTestParams,
    StatsTwoGroupNumericParams,
    StatsWilcoxonParams,
)
from analystflow.analytical.numerical import normalize_float, sanitize_json_value
from analystflow.core.errors import ValidationAppError

_SHAPIRO_MIN_N = 3
_SHAPIRO_MAX_N = 5000
_MIN_NON_CAUSAL_WARNING = WarningItem(
    code="CORRELATION_NOT_CAUSATION",
    message=(
        "Hypothesis tests assess statistical association or difference under stated assumptions; "
        "they do not establish causation without experimental or causal-identification design."
    ),
    non_dismissible=True,
)
_NON_SIGNIFICANT_DISCLAIMER = (
    "A p-value >= alpha indicates insufficient evidence to reject H0 at the chosen significance "
    "level; it does not prove that H0 is true."
)


def _require_col(df: pd.DataFrame, col: str) -> None:
    if col not in df.columns:
        raise ValidationAppError(
            f"Column '{col}' was not found in dataset.",
            code="COLUMN_NOT_FOUND",
        )


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return normalize_float(f)


def _extract_numeric(df: pd.DataFrame, col: str) -> tuple[pd.Series, int, int]:
    _require_col(df, col)
    raw = cast(pd.Series, df[col])
    if pd.api.types.is_bool_dtype(raw.dtype) or not pd.api.types.is_numeric_dtype(raw.dtype):
        raise ValidationAppError(
            f"Column '{col}' must be numeric (non-boolean).",
            code="INVALID_COLUMN_TYPE",
        )
    arr = raw.to_numpy(dtype="float64", na_value=np.nan)
    missing_n = int(np.isnan(arr).sum())
    non_finite_n = int(np.isinf(arr).sum())
    clean = np.where(np.isfinite(arr), arr, np.nan)
    return pd.Series(clean, index=df.index, dtype="float64"), missing_n, non_finite_n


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
                else "No valid observations available; test statistics returned as null."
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


def _shapiro_diagnostic(arr: np.ndarray[Any, Any], label: str, alpha: float) -> dict[str, Any]:
    """Run Shapiro-Wilk strictly inside 3 <= n <= 5000; mark unavailable outside that range."""
    n = int(arr.size)
    if n < _SHAPIRO_MIN_N:
        return {
            "group": label,
            "test": "shapiro_wilk",
            "status": "unavailable",
            "n": n,
            "statistic": None,
            "p_value": None,
            "normal_at_alpha": None,
            "reason": (
                f"Shapiro-Wilk diagnostic is unavailable for n={n} (< {_SHAPIRO_MIN_N} minimum)."
            ),
        }
    if n > _SHAPIRO_MAX_N:
        return {
            "group": label,
            "test": "shapiro_wilk",
            "status": "unavailable",
            "n": n,
            "statistic": None,
            "p_value": None,
            "normal_at_alpha": None,
            "reason": (
                f"Shapiro-Wilk p-value diagnostic is unavailable outside the approved "
                f"{_SHAPIRO_MIN_N} <= n <= {_SHAPIRO_MAX_N} range (got n={n})."
            ),
        }
    if float(np.ptp(arr)) == 0.0:
        return {
            "group": label,
            "test": "shapiro_wilk",
            "status": "degenerate",
            "n": n,
            "statistic": None,
            "p_value": None,
            "normal_at_alpha": False,
            "reason": "Zero variance (all observations identical); normality test is degenerate.",
        }
    res = stats.shapiro(arr)
    w_stat = _safe_float(res.statistic)
    p_val = _safe_float(res.pvalue)
    return {
        "group": label,
        "test": "shapiro_wilk",
        "status": "evaluated",
        "n": n,
        "statistic": w_stat,
        "p_value": p_val,
        "normal_at_alpha": (p_val >= alpha) if p_val is not None else None,
        "reason": None,
    }


def _levene_diagnostic(groups: list[np.ndarray[Any, Any]], alpha: float) -> dict[str, Any]:
    if len(groups) < 2 or any(int(g.size) < 2 for g in groups):
        return {
            "test": "levene_brown_forsythe",
            "center": "median",
            "status": "unavailable",
            "statistic": None,
            "p_value": None,
            "equal_variance_at_alpha": None,
            "reason": "Levene test requires at least 2 groups with n >= 2 each.",
        }
    if all(float(np.var(g, ddof=1)) == 0.0 for g in groups):
        return {
            "test": "levene_brown_forsythe",
            "center": "median",
            "status": "degenerate",
            "statistic": None,
            "p_value": None,
            "equal_variance_at_alpha": None,
            "reason": "All groups have zero variance; Levene statistic is undefined.",
        }
    res = stats.levene(*groups, center="median")
    stat = _safe_float(res.statistic)
    p_val = _safe_float(res.pvalue)
    return {
        "test": "levene_brown_forsythe",
        "center": "median",
        "status": "evaluated",
        "statistic": stat,
        "p_value": p_val,
        "equal_variance_at_alpha": (p_val >= alpha) if p_val is not None else None,
        "reason": None,
    }


def _ci_sidedness(alternative: str) -> str:
    if alternative == "less":
        return "one-sided-upper"
    if alternative == "greater":
        return "one-sided-lower"
    return "two-sided"


def _t_confidence_interval(
    estimate: float, se: float, df: float, alpha: float, alternative: str
) -> dict[str, Any]:
    sidedness = _ci_sidedness(alternative)
    if alternative == "two-sided":
        crit = float(stats.t.ppf(1.0 - alpha / 2.0, df))
        return {
            "level": normalize_float(1.0 - alpha),
            "sidedness": sidedness,
            "lower": _safe_float(estimate - crit * se),
            "upper": _safe_float(estimate + crit * se),
            "unbounded_note": None,
        }
    crit = float(stats.t.ppf(1.0 - alpha, df))
    if alternative == "less":
        return {
            "level": normalize_float(1.0 - alpha),
            "sidedness": sidedness,
            "lower": None,
            "upper": _safe_float(estimate + crit * se),
            "unbounded_note": "Lower bound is -infinity for one-sided 'less' alternative.",
        }
    return {
        "level": normalize_float(1.0 - alpha),
        "sidedness": sidedness,
        "lower": _safe_float(estimate - crit * se),
        "upper": None,
        "unbounded_note": "Upper bound is +infinity for one-sided 'greater' alternative.",
    }


def _interpretation(reject: bool | None, alpha: float, h0: str) -> str:
    if reject is None:
        return "Test could not be evaluated due to insufficient or degenerate data."
    if reject:
        return f"Reject H0 ({h0}) at alpha={alpha}. {_NON_SIGNIFICANT_DISCLAIMER}"
    return (
        f"Fail to reject H0 ({h0}) at alpha={alpha}. "
        "Insufficient evidence does NOT prove that H0 is true."
    )


def _blocked_output(
    *,
    method_name: str,
    valid_n: int,
    missing_n: int,
    non_finite_n: int,
    check_code: str,
    message: str,
    metric_name: str,
    values: dict[str, Any],
    warnings: list[WarningItem] | None = None,
) -> dict[str, Any]:
    return {
        "method_name": method_name,
        "valid_sample_count": valid_n,
        "values": values,
        "units": {},
        "undefined": [UndefinedMetricExplanation(metric_name=metric_name, reason=message)],
        "warnings": list(warnings or []),
        "checks": _base_checks(
            valid_n,
            missing_n,
            non_finite_n,
            extra=[
                ValidationCheckOutcome(
                    check_code=check_code,
                    level=ValidationLevel.NUMERICAL,
                    severity=ValidationSeverity.CRITICAL,
                    passed=False,
                    message=message,
                )
            ],
        ),
    }


def _resolve_two_groups(
    df: pd.DataFrame, p: StatsTwoGroupNumericParams
) -> tuple[str, np.ndarray[Any, Any], str, np.ndarray[Any, Any], int, int]:
    _require_col(df, p.group_column)
    vals, miss_n, inf_n = _extract_numeric(df, p.value_column)
    work = pd.DataFrame({"grp": df[p.group_column], "val": vals}).dropna(subset=["grp", "val"])
    if work.empty:
        return ("", np.array([], dtype="float64"), "", np.array([], dtype="float64"), miss_n, inf_n)
    grp_keys = work["grp"].astype(str)
    distinct = sorted(grp_keys.unique().tolist())
    if p.group_1 is not None or p.group_2 is not None:
        if p.group_1 is None or p.group_2 is None:
            raise ValidationAppError(
                "Both group_1 and group_2 must be provided when specifying explicit groups.",
                code="INVALID_TOOL_PARAMETERS",
            )
        if p.group_1 == p.group_2:
            raise ValidationAppError(
                "group_1 and group_2 must be distinct.",
                code="INVALID_TOOL_PARAMETERS",
            )
        if p.group_1 not in distinct or p.group_2 not in distinct:
            raise ValidationAppError(
                f"Specified groups ({p.group_1!r}, {p.group_2!r}) not found in '{p.group_column}'.",
                code="GROUP_NOT_FOUND",
            )
        g1_name, g2_name = p.group_1, p.group_2
    else:
        if len(distinct) != 2:
            raise ValidationAppError(
                f"Two-group test requires exactly 2 distinct groups (found {len(distinct)}).",
                code="INVALID_GROUP_COUNT",
            )
        g1_name, g2_name = distinct[0], distinct[1]
    a1 = cast(pd.Series, work.loc[grp_keys == g1_name, "val"]).to_numpy(dtype="float64")
    a2 = cast(pd.Series, work.loc[grp_keys == g2_name, "val"]).to_numpy(dtype="float64")
    return g1_name, a1, g2_name, a2, miss_n, inf_n


def _resolve_paired(
    df: pd.DataFrame, p: StatsPairedTTestParams
) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any], int, int, int]:
    sx, x_miss, x_inf = _extract_numeric(df, p.column_x)
    sy, y_miss, y_inf = _extract_numeric(df, p.column_y)
    if p.pair_id_column is not None:
        _require_col(df, p.pair_id_column)
        pid_s = cast(pd.Series, df[p.pair_id_column]).dropna()
        if bool(pid_s.duplicated(keep=False).any()):
            raise ValidationAppError(
                f"Duplicate pair identifiers detected in '{p.pair_id_column}'.",
                code="DUPLICATE_PAIR_ID",
            )
    work = pd.DataFrame({"x": sx, "y": sy}).dropna(subset=["x", "y"])
    dropped = int(df.shape[0] - work.shape[0])
    ax = cast(pd.Series, work["x"]).to_numpy(dtype="float64")
    ay = cast(pd.Series, work["y"]).to_numpy(dtype="float64")
    return ax, ay, dropped, max(x_miss, y_miss), max(x_inf, y_inf)


# ---------------------------------------------------------------------------
# 1. One-Sample Student's t-Test
# ---------------------------------------------------------------------------


def _compute_ttest_one_sample(df: pd.DataFrame, p: StatsOneSampleTTestParams) -> dict[str, Any]:
    s, miss_n, inf_n = _extract_numeric(df, p.column)
    arr = s.dropna().to_numpy(dtype="float64")
    n = int(arr.size)
    h0 = f"mu == {p.population_mean}"
    if n < 2:
        return _blocked_output(
            method_name="One-Sample Student's t-Test",
            valid_n=n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=f"One-sample t-test requires n >= 2 finite observations (got {n}).",
            metric_name="t_statistic",
            values={"n": n, "population_mean": p.population_mean, "alpha": p.alpha},
        )
    mean_v = float(np.mean(arr))
    sd_v = float(np.std(arr, ddof=1))
    if sd_v == 0.0:
        return _blocked_output(
            method_name="One-Sample Student's t-Test",
            valid_n=n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="ZERO_VARIANCE",
            message="Sample standard deviation is zero; t-statistic and Cohen's d are undefined.",
            metric_name="t_statistic",
            values={
                "n": n,
                "sample_mean": _safe_float(mean_v),
                "sample_std": 0.0,
                "population_mean": p.population_mean,
                "alpha": p.alpha,
            },
        )

    res: Any = stats.ttest_1samp(arr, popmean=p.population_mean, alternative=p.alternative)
    t_stat = _safe_float(res.statistic)
    p_val = _safe_float(res.pvalue)
    se = sd_v / math.sqrt(n)
    cohen_d = _safe_float((mean_v - p.population_mean) / sd_v)
    df_val = float(n - 1)
    reject = (p_val < p.alpha) if p_val is not None else None

    warnings: list[WarningItem] = [_MIN_NON_CAUSAL_WARNING]
    shapiro = _shapiro_diagnostic(arr, p.column, p.alpha)
    if shapiro["status"] == "evaluated" and shapiro["normal_at_alpha"] is False and n < 30:
        warnings.append(
            WarningItem(
                code="NORMALITY_ASSUMPTION_STRESSED",
                message=(
                    "Shapiro-Wilk indicates non-normality with n < 30; "
                    "Student's t-test p-value may be inaccurate."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "One-Sample Student's t-Test",
        "valid_sample_count": n,
        "values": {
            "null_hypothesis": h0,
            "alternative": p.alternative,
            "alpha": p.alpha,
            "n": n,
            "df": df_val,
            "sample_mean": _safe_float(mean_v),
            "sample_std": _safe_float(sd_v),
            "standard_error": _safe_float(se),
            "population_mean": normalize_float(p.population_mean),
            "statistic": t_stat,
            "p_value": p_val,
            "reject_null": reject,
            "effect_size": {
                "cohens_d": cohen_d,
                "formula": "(sample_mean - population_mean) / sample_std (ddof=1)",
            },
            "confidence_interval": _t_confidence_interval(
                mean_v, se, df_val, p.alpha, p.alternative
            ),
            "diagnostics": {"normality": [shapiro]},
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"statistic": "t", "p_value": "probability", "cohens_d": "std_units"},
        "undefined": [],
        "warnings": warnings,
        "checks": _base_checks(n, miss_n, inf_n),
    }


# ---------------------------------------------------------------------------
# 2 & 3. Independent Student's t-Test & Welch's t-Test
# ---------------------------------------------------------------------------


def _compute_two_sample_ttest(
    df: pd.DataFrame, p: StatsTwoGroupNumericParams, *, equal_var: bool
) -> dict[str, Any]:
    method_name = (
        "Independent Two-Sample Student's t-Test (Equal Variance)"
        if equal_var
        else "Welch's Two-Sample t-Test (Unequal Variance)"
    )
    g1_name, a1, g2_name, a2, miss_n, inf_n = _resolve_two_groups(df, p)
    n1, n2 = int(a1.size), int(a2.size)
    valid_n = n1 + n2
    h0 = f"mu({g1_name}) == mu({g2_name})"
    if n1 < 2 or n2 < 2:
        return _blocked_output(
            method_name=method_name,
            valid_n=valid_n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=f"Two-sample t-test requires n >= 2 per group (got n1={n1}, n2={n2}).",
            metric_name="t_statistic",
            values={"group_1": g1_name, "group_2": g2_name, "n1": n1, "n2": n2},
        )
    v1 = float(np.var(a1, ddof=1))
    v2 = float(np.var(a2, ddof=1))
    if equal_var:
        sp2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2)
        if sp2 == 0.0:
            return _blocked_output(
                method_name=method_name,
                valid_n=valid_n,
                missing_n=miss_n,
                non_finite_n=inf_n,
                check_code="ZERO_VARIANCE",
                message="Pooled variance is zero; Student's t-statistic is undefined.",
                metric_name="t_statistic",
                values={"group_1": g1_name, "group_2": g2_name, "n1": n1, "n2": n2},
            )
        se = math.sqrt(sp2 * (1.0 / n1 + 1.0 / n2))
        df_val = float(n1 + n2 - 2)
        denom_d = math.sqrt(sp2)
        d_formula = "(mean_1 - mean_2) / pooled_std (ddof=1)"
    else:
        se2 = v1 / n1 + v2 / n2
        if se2 == 0.0:
            return _blocked_output(
                method_name=method_name,
                valid_n=valid_n,
                missing_n=miss_n,
                non_finite_n=inf_n,
                check_code="ZERO_VARIANCE",
                message="Both groups have zero variance; Welch's t-statistic is undefined.",
                metric_name="t_statistic",
                values={"group_1": g1_name, "group_2": g2_name, "n1": n1, "n2": n2},
            )
        se = math.sqrt(se2)
        denom_df = ((v1 / n1) ** 2) / (n1 - 1) + ((v2 / n2) ** 2) / (n2 - 1)
        df_val = float((se2**2) / denom_df)
        denom_d = math.sqrt((v1 + v2) / 2.0)
        d_formula = "(mean_1 - mean_2) / sqrt((var_1 + var_2) / 2) [unpooled]"

    m1, m2 = float(np.mean(a1)), float(np.mean(a2))
    diff = m1 - m2
    res: Any = stats.ttest_ind(a1, a2, equal_var=equal_var, alternative=p.alternative)
    t_stat = _safe_float(res.statistic)
    p_val = _safe_float(res.pvalue)
    cohen_d = _safe_float(diff / denom_d) if denom_d > 0.0 else None
    # Hedges' g small-sample bias correction factor J(df) = 1 - 3 / (4*df - 1)
    hedges_j = (1.0 - 3.0 / (4.0 * df_val - 1.0)) if df_val > 0.25 else 1.0
    hedges_g = _safe_float(cohen_d * hedges_j) if cohen_d is not None else None
    reject = (p_val < p.alpha) if p_val is not None else None

    sh1 = _shapiro_diagnostic(a1, g1_name, p.alpha)
    sh2 = _shapiro_diagnostic(a2, g2_name, p.alpha)
    levene = _levene_diagnostic([a1, a2], p.alpha)
    warnings: list[WarningItem] = [_MIN_NON_CAUSAL_WARNING]
    if equal_var and levene["status"] == "evaluated" and levene["equal_variance_at_alpha"] is False:
        warnings.append(
            WarningItem(
                code="UNEQUAL_VARIANCE_DETECTED",
                message=(
                    "Brown-Forsythe Levene test suggests unequal variances (p < alpha); "
                    "consider statistics:ttest_welch instead of equal-variance Student's t-test."
                ),
                non_dismissible=True,
            )
        )
    if any(
        d["status"] == "evaluated" and d["normal_at_alpha"] is False and d["n"] < 30
        for d in (sh1, sh2)
    ):
        warnings.append(
            WarningItem(
                code="NORMALITY_ASSUMPTION_STRESSED",
                message=(
                    "Shapiro-Wilk indicates non-normality in a group with n < 30; "
                    "parametric t-test p-value may be inaccurate."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": method_name,
        "valid_sample_count": valid_n,
        "values": {
            "null_hypothesis": h0,
            "alternative": p.alternative,
            "alpha": p.alpha,
            "group_1": g1_name,
            "group_2": g2_name,
            "n1": n1,
            "n2": n2,
            "mean_1": _safe_float(m1),
            "mean_2": _safe_float(m2),
            "mean_difference": _safe_float(diff),
            "std_1": _safe_float(math.sqrt(v1)),
            "std_2": _safe_float(math.sqrt(v2)),
            "standard_error": _safe_float(se),
            "df": _safe_float(df_val),
            "equal_var_assumed": equal_var,
            "statistic": t_stat,
            "p_value": p_val,
            "reject_null": reject,
            "effect_size": {
                "cohens_d": cohen_d,
                "hedges_g": hedges_g,
                "orientation": f"positive favors {g1_name} > {g2_name}",
                "formula": d_formula,
                "hedges_g_formula": "cohens_d * (1 - 3 / (4*df - 1))",
            },
            "confidence_interval": _t_confidence_interval(diff, se, df_val, p.alpha, p.alternative),
            "diagnostics": {"normality": [sh1, sh2], "variance_homogeneity": levene},
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"statistic": "t", "p_value": "probability", "cohens_d": "std_units"},
        "undefined": [],
        "warnings": warnings,
        "checks": _base_checks(valid_n, miss_n, inf_n),
    }


# ---------------------------------------------------------------------------
# 4. Paired Student's t-Test
# ---------------------------------------------------------------------------


def _compute_ttest_paired(df: pd.DataFrame, p: StatsPairedTTestParams) -> dict[str, Any]:
    ax, ay, dropped, miss_n, inf_n = _resolve_paired(df, p)
    n = int(ax.size)
    h0 = f"mean({p.column_x} - {p.column_y}) == 0"
    if n < 2:
        return _blocked_output(
            method_name="Paired Two-Sample Student's t-Test",
            valid_n=n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=f"Paired t-test requires n >= 2 complete pairs (got {n}).",
            metric_name="t_statistic",
            values={"n_pairs": n, "dropped_incomplete_pairs": dropped},
        )
    diffs = ax - ay
    mean_d = float(np.mean(diffs))
    sd_d = float(np.std(diffs, ddof=1))
    if sd_d == 0.0:
        return _blocked_output(
            method_name="Paired Two-Sample Student's t-Test",
            valid_n=n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="ZERO_VARIANCE",
            message="Paired differences have zero variance; t-statistic and Cohen's dz undefined.",
            metric_name="t_statistic",
            values={
                "n_pairs": n,
                "dropped_incomplete_pairs": dropped,
                "mean_difference": _safe_float(mean_d),
                "std_difference": 0.0,
            },
        )
    res = stats.ttest_rel(ax, ay, alternative=p.alternative)
    t_stat = _safe_float(res.statistic)
    p_val = _safe_float(res.pvalue)
    se = sd_d / math.sqrt(n)
    df_val = float(n - 1)
    cohen_dz = _safe_float(mean_d / sd_d)
    reject = (p_val < p.alpha) if p_val is not None else None

    shapiro = _shapiro_diagnostic(diffs, f"{p.column_x} - {p.column_y}", p.alpha)
    warnings: list[WarningItem] = [_MIN_NON_CAUSAL_WARNING]
    if shapiro["status"] == "evaluated" and shapiro["normal_at_alpha"] is False and n < 30:
        warnings.append(
            WarningItem(
                code="NORMALITY_ASSUMPTION_STRESSED",
                message=(
                    "Shapiro-Wilk indicates non-normality in paired differences with n < 30; "
                    "paired t-test p-value may be inaccurate."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Paired Two-Sample Student's t-Test",
        "valid_sample_count": n,
        "values": {
            "null_hypothesis": h0,
            "alternative": p.alternative,
            "alpha": p.alpha,
            "n_pairs": n,
            "dropped_incomplete_pairs": dropped,
            "mean_difference": _safe_float(mean_d),
            "std_difference": _safe_float(sd_d),
            "standard_error": _safe_float(se),
            "df": df_val,
            "statistic": t_stat,
            "p_value": p_val,
            "reject_null": reject,
            "effect_size": {
                "cohens_dz": cohen_dz,
                "orientation": f"positive favors {p.column_x} > {p.column_y}",
                "formula": "mean(x - y) / std(x - y, ddof=1)",
            },
            "confidence_interval": _t_confidence_interval(
                mean_d, se, df_val, p.alpha, p.alternative
            ),
            "diagnostics": {"difference_normality": shapiro},
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"statistic": "t", "p_value": "probability", "cohens_dz": "std_units"},
        "undefined": [],
        "warnings": warnings,
        "checks": _base_checks(n, miss_n, inf_n),
    }


# ---------------------------------------------------------------------------
# 5. One-Way ANOVA
# ---------------------------------------------------------------------------


def _resolve_multi_groups(
    df: pd.DataFrame, p: StatsMultiGroupParams
) -> tuple[list[tuple[str, np.ndarray[Any, Any]]], int, int]:
    _require_col(df, p.group_column)
    vals, miss_n, inf_n = _extract_numeric(df, p.value_column)
    work = pd.DataFrame({"grp": df[p.group_column], "val": vals}).dropna(subset=["grp", "val"])
    if work.empty:
        return [], miss_n, inf_n
    grp_keys = work["grp"].astype(str)
    distinct = sorted(grp_keys.unique().tolist())
    if len(distinct) > p.max_groups:
        raise ValidationAppError(
            f"Group count ({len(distinct)}) exceeds max_groups={p.max_groups}.",
            code="GROUP_LIMIT_EXCEEDED",
        )
    groups = [
        (g, cast(pd.Series, work.loc[grp_keys == g, "val"]).to_numpy(dtype="float64"))
        for g in distinct
    ]
    return groups, miss_n, inf_n


def _compute_anova_one_way(df: pd.DataFrame, p: StatsMultiGroupParams) -> dict[str, Any]:
    groups, miss_n, inf_n = _resolve_multi_groups(df, p)
    k = len(groups)
    total_n = sum(int(g.size) for _, g in groups)
    h0 = "all group population means are equal (mu_1 == ... == mu_k)"
    if k < 2 or any(int(g.size) < 2 for _, g in groups):
        return _blocked_output(
            method_name="One-Way Analysis of Variance (ANOVA)",
            valid_n=total_n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message="One-way ANOVA requires k >= 2 groups with n >= 2 observations per group.",
            metric_name="f_statistic",
            values={"group_count": k, "total_n": total_n},
        )
    arrays = [g for _, g in groups]
    grand_mean = float(np.mean(np.concatenate(arrays)))
    ss_between = sum(int(g.size) * (float(np.mean(g)) - grand_mean) ** 2 for g in arrays)
    ss_within = sum(float(np.sum((g - float(np.mean(g))) ** 2)) for g in arrays)
    ss_total = ss_between + ss_within
    df_between = k - 1
    df_within = total_n - k
    ms_between = ss_between / df_between
    ms_within = ss_within / df_within

    if ms_within == 0.0:
        return _blocked_output(
            method_name="One-Way Analysis of Variance (ANOVA)",
            valid_n=total_n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="ZERO_WITHIN_VARIANCE",
            message="Within-group mean square is zero; ANOVA F-statistic is undefined.",
            metric_name="f_statistic",
            values={"group_count": k, "total_n": total_n},
        )

    res = stats.f_oneway(*arrays)
    f_stat = _safe_float(res.statistic)
    p_val = _safe_float(res.pvalue)
    eta_sq = _safe_float(ss_between / ss_total) if ss_total > 0.0 else None
    omega_sq = (
        _safe_float((ss_between - df_between * ms_within) / (ss_total + ms_within))
        if (ss_total + ms_within) > 0.0
        else None
    )
    reject = (p_val < p.alpha) if p_val is not None else None

    normality = [_shapiro_diagnostic(g, name, p.alpha) for name, g in groups]
    levene = _levene_diagnostic(arrays, p.alpha)
    warnings: list[WarningItem] = [_MIN_NON_CAUSAL_WARNING]
    if levene["status"] == "evaluated" and levene["equal_variance_at_alpha"] is False:
        warnings.append(
            WarningItem(
                code="HOMOGENEITY_ASSUMPTION_STRESSED",
                message=(
                    "Brown-Forsythe Levene test suggests unequal variances across groups "
                    "(p < alpha). ANOVA F-test results may be biased. Note: Kruskal-Wallis tests "
                    "stochastic dominance across distributions, not equality of population means."
                ),
                non_dismissible=True,
            )
        )
    if any(d["status"] == "evaluated" and d["normal_at_alpha"] is False for d in normality):
        warnings.append(
            WarningItem(
                code="NORMALITY_ASSUMPTION_STRESSED",
                message=(
                    "Shapiro-Wilk indicates non-normality in at least one group; "
                    "interpret ANOVA F-test cautiously. Kruskal-Wallis is NOT an equivalent "
                    "test of population means without identical-shape assumptions."
                ),
                non_dismissible=True,
            )
        )

    group_summaries = [
        {
            "group": name,
            "n": int(g.size),
            "mean": _safe_float(np.mean(g)),
            "std": _safe_float(np.std(g, ddof=1)),
        }
        for name, g in groups
    ]

    return {
        "method_name": "One-Way Analysis of Variance (ANOVA)",
        "valid_sample_count": total_n,
        "values": {
            "null_hypothesis": h0,
            "alternative": "at least one group mean differs",
            "alpha": p.alpha,
            "group_count": k,
            "total_n": total_n,
            "df_between": float(df_between),
            "df_within": float(df_within),
            "ss_between": _safe_float(ss_between),
            "ss_within": _safe_float(ss_within),
            "ms_between": _safe_float(ms_between),
            "ms_within": _safe_float(ms_within),
            "statistic": f_stat,
            "p_value": p_val,
            "reject_null": reject,
            "effect_size": {
                "eta_squared": eta_sq,
                "omega_squared": omega_sq,
                "eta_squared_formula": "SS_between / SS_total",
                "omega_squared_formula": (
                    "(SS_between - df_between * MS_within) / (SS_total + MS_within)"
                ),
            },
            "group_summaries": group_summaries,
            "diagnostics": {"normality": normality, "variance_homogeneity": levene},
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"statistic": "F", "p_value": "probability", "eta_squared": "ratio"},
        "undefined": [],
        "warnings": warnings,
        "checks": _base_checks(total_n, miss_n, inf_n),
    }


# ---------------------------------------------------------------------------
# 6. Chi-Square Test of Independence
# ---------------------------------------------------------------------------


def _build_contingency(
    df: pd.DataFrame, row_col: str, col_col: str, *, max_rows: int, max_cols: int
) -> tuple[pd.DataFrame, int]:
    _require_col(df, row_col)
    _require_col(df, col_col)
    work = pd.DataFrame({"r": df[row_col], "c": df[col_col]}).dropna(subset=["r", "c"])
    dropped = int(df.shape[0] - work.shape[0])
    if work.empty:
        return pd.DataFrame(), dropped
    nr = int(cast(Any, work["r"]).nunique())
    nc = int(cast(Any, work["c"]).nunique())
    if nr > max_rows or nc > max_cols:
        raise ValidationAppError(
            f"Contingency table ({nr}x{nc}) exceeds bounds ({max_rows}x{max_cols}).",
            code="CONTINGENCY_DIMENSION_LIMIT_EXCEEDED",
        )
    ct = pd.crosstab(work["r"], work["c"]).sort_index(axis=0).sort_index(axis=1)
    return ct, dropped


def _compute_chi_square(df: pd.DataFrame, p: StatsChiSquareParams) -> dict[str, Any]:
    ct, dropped = _build_contingency(
        df, p.row_column, p.column_column, max_rows=p.max_rows, max_cols=p.max_columns
    )
    if ct.empty or ct.shape[0] < 2 or ct.shape[1] < 2:
        return _blocked_output(
            method_name="Pearson Chi-Square Test of Independence",
            valid_n=int(ct.to_numpy().sum()) if not ct.empty else 0,
            missing_n=dropped,
            non_finite_n=0,
            check_code="INVALID_TABLE_SHAPE",
            message="Chi-square independence test requires at least a 2x2 contingency table.",
            metric_name="chi_square_statistic",
            values={"rows": int(ct.shape[0]), "columns": int(ct.shape[1])},
        )
    obs = ct.to_numpy(dtype="int64")
    total_n = int(obs.sum())
    if total_n == 0 or bool((obs.sum(axis=0) == 0).any()) or bool((obs.sum(axis=1) == 0).any()):
        return _blocked_output(
            method_name="Pearson Chi-Square Test of Independence",
            valid_n=total_n,
            missing_n=dropped,
            non_finite_n=0,
            check_code="ZERO_MARGINAL_TOTAL",
            message="Contingency table contains a zero row or column total.",
            metric_name="chi_square_statistic",
            values={"rows": int(ct.shape[0]), "columns": int(ct.shape[1])},
        )

    is_2x2 = obs.shape == (2, 2)
    yates_applied = bool(p.yates_correction and is_2x2)
    chi2_res: Any = stats.chi2_contingency(obs, correction=yates_applied)
    chi2_stat = _safe_float(chi2_res.statistic)
    p_val = _safe_float(chi2_res.pvalue)
    dof = int(chi2_res.dof)
    expected = np.asarray(chi2_res.expected_freq, dtype="float64")

    # Uncorrected Pearson chi2 for standard unbiased Cramer's V
    if yates_applied:
        chi2_uncorr = float(cast(Any, stats.chi2_contingency(obs, correction=False)).statistic)
    else:
        chi2_uncorr = float(chi2_res.statistic)
    min_dim = min(obs.shape[0] - 1, obs.shape[1] - 1)
    cramers_v = _safe_float(math.sqrt(chi2_uncorr / (total_n * min_dim))) if min_dim > 0 else None
    reject = (p_val < p.alpha) if p_val is not None else None

    min_expected = float(np.min(expected))
    lt5_count = int(np.sum(expected < 5.0))
    total_cells = int(expected.size)
    lt5_fraction = lt5_count / total_cells
    cochran_ok = min_expected >= 1.0 and lt5_fraction <= 0.20

    warnings: list[WarningItem] = [_MIN_NON_CAUSAL_WARNING]
    if p.yates_correction and not is_2x2:
        warnings.append(
            WarningItem(
                code="YATES_NOT_APPLICABLE",
                message=(
                    "Yates continuity correction applies only to 2x2 tables and was not applied."
                ),
                non_dismissible=True,
            )
        )
    if not cochran_ok:
        hint = " Consider statistics:fisher_exact for 2x2 tables." if is_2x2 else ""
        warnings.append(
            WarningItem(
                code="EXPECTED_CELL_LT_5",
                message=(
                    f"Cochran rule stressed: min expected count={min_expected:.3f}, "
                    f"{lt5_count}/{total_cells} ({lt5_fraction * 100:.1f}%) cells < 5."
                    f"{hint}"
                ),
                non_dismissible=True,
            )
        )

    h0 = f"{p.row_column} and {p.column_column} are independent"
    return {
        "method_name": "Pearson Chi-Square Test of Independence",
        "valid_sample_count": total_n,
        "values": {
            "null_hypothesis": h0,
            "alpha": p.alpha,
            "total_n": total_n,
            "table_shape": [int(obs.shape[0]), int(obs.shape[1])],
            "dof": dof,
            "yates_correction_requested": p.yates_correction,
            "yates_correction_applied": yates_applied,
            "statistic": chi2_stat,
            "chi2_uncorrected": _safe_float(chi2_uncorr),
            "p_value": p_val,
            "reject_null": reject,
            "effect_size": {
                "cramers_v": cramers_v,
                "formula": "sqrt(chi2_uncorrected / (N * min(rows - 1, cols - 1)))",
            },
            "row_labels": [sanitize_json_value(x) for x in ct.index.tolist()],
            "column_labels": [sanitize_json_value(x) for x in ct.columns.tolist()],
            "observed": obs.tolist(),
            "expected": [[_safe_float(v) for v in row] for row in expected.tolist()],
            "diagnostics": {
                "min_expected_count": _safe_float(min_expected),
                "cells_below_5": lt5_count,
                "total_cells": total_cells,
                "fraction_below_5": _safe_float(lt5_fraction),
                "cochran_rule_satisfied": cochran_ok,
            },
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"statistic": "chi2", "p_value": "probability", "cramers_v": "ratio"},
        "undefined": [],
        "warnings": warnings,
        "checks": _base_checks(total_n, dropped, 0),
    }


# ---------------------------------------------------------------------------
# 7. Fisher's Exact Test (strictly 2x2)
# ---------------------------------------------------------------------------


def _compute_fisher_exact(df: pd.DataFrame, p: StatsFisherExactParams) -> dict[str, Any]:
    ct, dropped = _build_contingency(df, p.row_column, p.column_column, max_rows=2, max_cols=2)
    if ct.empty or ct.shape != (2, 2):
        raise ValidationAppError(
            f"Fisher exact test is strictly restricted to 2x2 tables "
            f"(got {ct.shape[0]}x{ct.shape[1]}).",
            code="INVALID_TABLE_SHAPE",
        )
    obs = ct.to_numpy(dtype="int64")
    total_n = int(obs.sum())
    if total_n == 0 or bool((obs.sum(axis=0) == 0).any()) or bool((obs.sum(axis=1) == 0).any()):
        return _blocked_output(
            method_name="Fisher's Exact Test (2x2)",
            valid_n=total_n,
            missing_n=dropped,
            non_finite_n=0,
            check_code="ZERO_MARGINAL_TOTAL",
            message="2x2 contingency table contains a zero row or column total.",
            metric_name="p_value",
            values={"observed": obs.tolist()},
        )

    a, b = int(obs[0, 0]), int(obs[0, 1])
    c, d = int(obs[1, 0]), int(obs[1, 1])
    num = a * d
    den = b * c
    undef: list[UndefinedMetricExplanation] = []
    warnings: list[WarningItem] = [_MIN_NON_CAUSAL_WARNING]

    if num == 0 and den == 0:
        odds_ratio: float | None = None
        or_status = "undefined"
        undef.append(
            UndefinedMetricExplanation(
                metric_name="odds_ratio",
                reason="Sample odds ratio is 0/0 (undefined); no continuity correction applied.",
            )
        )
    elif den == 0:
        odds_ratio = None
        or_status = "infinite"
        undef.append(
            UndefinedMetricExplanation(
                metric_name="odds_ratio",
                reason=(
                    "Sample odds ratio is infinite due to zero off-diagonal cell; "
                    "reported as null with no silent continuity correction."
                ),
            )
        )
    elif num == 0:
        odds_ratio = 0.0
        or_status = "zero"
        warnings.append(
            WarningItem(
                code="ZERO_ODDS_RATIO",
                message="Zero diagonal cell produced sample odds ratio = 0.0 (no correction).",
                non_dismissible=True,
            )
        )
    else:
        odds_ratio = _safe_float(num / den)
        or_status = "finite"

    res: Any = stats.fisher_exact(obs, alternative=p.alternative)
    p_val = _safe_float(res.pvalue)
    reject = (p_val < p.alpha) if p_val is not None else None
    h0 = f"odds_ratio == 1 ({p.row_column} independent of {p.column_column})"

    return {
        "method_name": "Fisher's Exact Test (2x2 Hypergeometric)",
        "valid_sample_count": total_n,
        "values": {
            "null_hypothesis": h0,
            "alternative": p.alternative,
            "alpha": p.alpha,
            "method_used": "exact_hypergeometric",
            "total_n": total_n,
            "row_labels": [sanitize_json_value(x) for x in ct.index.tolist()],
            "column_labels": [sanitize_json_value(x) for x in ct.columns.tolist()],
            "observed": obs.tolist(),
            "odds_ratio": odds_ratio,
            "odds_ratio_status": or_status,
            "odds_ratio_formula": "(a * d) / (b * c) [uncorrected sample odds ratio]",
            "p_value": p_val,
            "reject_null": reject,
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"odds_ratio": "ratio", "p_value": "probability"},
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(total_n, dropped, 0),
    }


# ---------------------------------------------------------------------------
# 8. Mann-Whitney U Test (SciPy 1.18.1 exact auto rule: n1>8 and n2>8 or ties)
# ---------------------------------------------------------------------------


def _compute_mann_whitney(df: pd.DataFrame, p: StatsMannWhitneyParams) -> dict[str, Any]:
    g1_name, a1, g2_name, a2, miss_n, inf_n = _resolve_two_groups(df, p)
    n1, n2 = int(a1.size), int(a2.size)
    valid_n = n1 + n2
    h0 = f"P({g1_name} > {g2_name}) == P({g2_name} > {g1_name})"
    if n1 < 1 or n2 < 1:
        return _blocked_output(
            method_name="Mann-Whitney U Test",
            valid_n=valid_n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=f"Mann-Whitney U requires n >= 1 per group (got n1={n1}, n2={n2}).",
            metric_name="u_statistic",
            values={"group_1": g1_name, "group_2": g2_name, "n1": n1, "n2": n2},
        )
    combined = np.concatenate([a1, a2])
    if float(np.ptp(combined)) == 0.0:
        return _blocked_output(
            method_name="Mann-Whitney U Test",
            valid_n=valid_n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="ALL_VALUES_TIED",
            message="All observations are identical; Mann-Whitney U test is degenerate.",
            metric_name="u_statistic",
            values={"group_1": g1_name, "group_2": g2_name, "n1": n1, "n2": n2},
        )

    has_ties = len(np.unique(combined)) < valid_n
    if p.method == "auto":
        # Exact SciPy 1.18.1 _mwu_choose_method rule: asymptotic if (n1 > 8 and n2 > 8) or ties
        method_used = "asymptotic" if ((n1 > 8 and n2 > 8) or has_ties) else "exact"
    else:
        method_used = p.method

    res: Any = stats.mannwhitneyu(
        a1, a2, use_continuity=p.use_continuity, alternative=p.alternative, method=p.method
    )
    u1 = float(res.statistic)
    p_val = _safe_float(res.pvalue)
    # Explicit rank-biserial correlation: r_rb = (2 * U1) / (n1 * n2) - 1
    # Reversing (group_1, group_2) maps U1 -> n1*n2 - U1, so r_rb -> -r_rb exactly!
    r_rb = _safe_float((2.0 * u1) / (n1 * n2) - 1.0)
    reject = (p_val < p.alpha) if p_val is not None else None

    warnings: list[WarningItem] = [
        _MIN_NON_CAUSAL_WARNING,
        WarningItem(
            code="RANK_TEST_NOT_GENERAL_MEDIAN_TEST",
            message=(
                "Mann-Whitney U tests stochastic dominance / rank distributions. "
                "Do not interpret as a general test of median equality unless distribution "
                "shapes are identical (pure location shift)."
            ),
            non_dismissible=True,
        ),
    ]
    if has_ties and p.method == "exact":
        warnings.append(
            WarningItem(
                code="TIES_PRESENT",
                message="Ties detected in pooled sample; exact distribution may be conservative.",
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Mann-Whitney U Test",
        "valid_sample_count": valid_n,
        "values": {
            "null_hypothesis": h0,
            "alternative": p.alternative,
            "alpha": p.alpha,
            "method_requested": p.method,
            "method_used": method_used,
            "use_continuity": p.use_continuity,
            "group_1": g1_name,
            "group_2": g2_name,
            "n1": n1,
            "n2": n2,
            "ties_present": has_ties,
            "statistic": _safe_float(u1),
            "p_value": p_val,
            "reject_null": reject,
            "effect_size": {
                "rank_biserial_r": r_rb,
                "orientation": (
                    f"positive favors {g1_name} > {g2_name}; reversing groups negates r_rb"
                ),
                "formula": "(2 * U1) / (n1 * n2) - 1",
            },
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"statistic": "U", "p_value": "probability", "rank_biserial_r": "ratio"},
        "undefined": [],
        "warnings": warnings,
        "checks": _base_checks(valid_n, miss_n, inf_n),
    }


# ---------------------------------------------------------------------------
# 9. Wilcoxon Signed-Rank Test (SciPy 1.18.1 exact/permutation/asymptotic)
# ---------------------------------------------------------------------------


def _compute_wilcoxon(df: pd.DataFrame, p: StatsWilcoxonParams) -> dict[str, Any]:
    ax, ay, dropped, miss_n, inf_n = _resolve_paired(df, p)
    n_pairs = int(ax.size)
    h0 = (
        f"the distribution of paired differences ({p.column_x} - {p.column_y}) "
        "is symmetric about zero"
    )
    if n_pairs < 1:
        return _blocked_output(
            method_name="Wilcoxon Signed-Rank Test",
            valid_n=0,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message="Wilcoxon signed-rank test requires at least 1 complete pair.",
            metric_name="wilcoxon_statistic",
            values={"n_pairs": 0, "dropped_incomplete_pairs": dropped},
        )
    diffs = ax - ay
    zero_count = int(np.count_nonzero(diffs == 0.0))
    if zero_count == n_pairs:
        return _blocked_output(
            method_name="Wilcoxon Signed-Rank Test",
            valid_n=n_pairs,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="ALL_ZERO_DIFFERENCES",
            message="All paired differences are zero; Wilcoxon signed-rank test is undefined.",
            metric_name="wilcoxon_statistic",
            values={"n_pairs": n_pairs, "zero_difference_count": zero_count},
        )

    eff_diffs = diffs[diffs != 0.0] if p.zero_method == "wilcox" else diffs
    abs_eff = np.abs(eff_diffs)
    has_ties = len(np.unique(abs_eff)) < int(abs_eff.size)

    if p.method == "auto":
        # Exact SciPy 1.18.1 _wilcoxon_nd selection rule:
        if n_pairs > 50:
            method_used = "asymptotic"
        elif not (has_ties or zero_count > 0):
            method_used = "exact"
        elif n_pairs <= 13:
            method_used = "permutation"
        else:
            method_used = "asymptotic"
        scipy_method: Any = "auto"
    elif p.method == "permutation":
        method_used = "permutation"
        scipy_method = stats.PermutationMethod()
    else:
        method_used = p.method
        scipy_method = p.method

    # Manual W+ / W- for unambiguous matched-pairs rank-biserial correlation
    if p.zero_method == "wilcox":
        ranks = stats.rankdata(np.abs(eff_diffs), method="average")
        w_plus = float(np.sum(ranks[eff_diffs > 0.0]))
        w_minus = float(np.sum(ranks[eff_diffs < 0.0]))
    elif p.zero_method == "pratt":
        ranks = stats.rankdata(np.abs(diffs), method="average")
        w_plus = float(np.sum(ranks[diffs > 0.0]))
        w_minus = float(np.sum(ranks[diffs < 0.0]))
    else:  # zsplit
        ranks = stats.rankdata(np.abs(diffs), method="average")
        z_rank_sum = float(np.sum(ranks[diffs == 0.0]))
        w_plus = float(np.sum(ranks[diffs > 0.0]) + 0.5 * z_rank_sum)
        w_minus = float(np.sum(ranks[diffs < 0.0]) + 0.5 * z_rank_sum)

    w_total = w_plus + w_minus
    # Orientation: positive favors x > y; swapping (x, y) swaps W+ <-> W-, negating r_rb exactly!
    r_rb = _safe_float((w_plus - w_minus) / w_total) if w_total > 0.0 else None

    res: Any = stats.wilcoxon(
        ax,
        ay,
        zero_method=p.zero_method,
        correction=p.correction,
        alternative=p.alternative,
        method=scipy_method,
    )
    stat_val = _safe_float(res.statistic)
    p_val = _safe_float(res.pvalue)
    reject = (p_val < p.alpha) if p_val is not None else None

    warnings: list[WarningItem] = [
        _MIN_NON_CAUSAL_WARNING,
        WarningItem(
            code="SYMMETRY_ASSUMPTION_REQUIRED",
            message=(
                "Wilcoxon signed-rank tests symmetry of paired differences around zero; "
                "do not interpret as a general test of median equality without symmetry."
            ),
            non_dismissible=True,
        ),
    ]
    if has_ties or zero_count > 0:
        warnings.append(
            WarningItem(
                code="TIES_OR_ZEROS_PRESENT",
                message=(
                    f"Detected zero_diffs={zero_count}, ties_present={has_ties} "
                    f"(zero_method='{p.zero_method}', method_used='{method_used}')."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Wilcoxon Signed-Rank Test",
        "valid_sample_count": n_pairs,
        "values": {
            "null_hypothesis": h0,
            "alternative": p.alternative,
            "alpha": p.alpha,
            "zero_method": p.zero_method,
            "method_requested": p.method,
            "method_used": method_used,
            "correction": p.correction,
            "n_pairs": n_pairs,
            "dropped_incomplete_pairs": dropped,
            "zero_difference_count": zero_count,
            "ties_present": has_ties,
            "w_plus": _safe_float(w_plus),
            "w_minus": _safe_float(w_minus),
            "statistic": stat_val,
            "p_value": p_val,
            "reject_null": reject,
            "effect_size": {
                "rank_biserial_r": r_rb,
                "orientation": (
                    f"positive favors {p.column_x} > {p.column_y}; swapping columns negates r_rb"
                ),
                "formula": "(W_plus - W_minus) / (W_plus + W_minus)",
            },
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"statistic": "W", "p_value": "probability", "rank_biserial_r": "ratio"},
        "undefined": [],
        "warnings": warnings,
        "checks": _base_checks(n_pairs, miss_n, inf_n),
    }


# ---------------------------------------------------------------------------
# 10. Kruskal-Wallis H Test
# ---------------------------------------------------------------------------


def _compute_kruskal_wallis(df: pd.DataFrame, p: StatsMultiGroupParams) -> dict[str, Any]:
    groups, miss_n, inf_n = _resolve_multi_groups(df, p)
    k = len(groups)
    total_n = sum(int(g.size) for _, g in groups)
    h0 = "all group distributions have equal stochastic dominance"
    if k < 2 or any(int(g.size) < 1 for _, g in groups):
        return _blocked_output(
            method_name="Kruskal-Wallis H Test",
            valid_n=total_n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message="Kruskal-Wallis requires k >= 2 groups with n >= 1 observation per group.",
            metric_name="h_statistic",
            values={"group_count": k, "total_n": total_n},
        )
    arrays = [g for _, g in groups]
    combined = np.concatenate(arrays)
    if float(np.ptp(combined)) == 0.0:
        return _blocked_output(
            method_name="Kruskal-Wallis H Test",
            valid_n=total_n,
            missing_n=miss_n,
            non_finite_n=inf_n,
            check_code="ALL_VALUES_TIED",
            message="All observations across groups are identical; Kruskal-Wallis H is undefined.",
            metric_name="h_statistic",
            values={"group_count": k, "total_n": total_n},
        )

    res = stats.kruskal(*arrays)
    h_stat = float(res.statistic)
    p_val = _safe_float(res.pvalue)
    eps_sq = _safe_float((h_stat - k + 1.0) / (total_n - k)) if total_n > k else None
    has_ties = len(np.unique(combined)) < total_n
    reject = (p_val < p.alpha) if p_val is not None else None

    warnings: list[WarningItem] = [
        _MIN_NON_CAUSAL_WARNING,
        WarningItem(
            code="RANK_TEST_NOT_GENERAL_MEDIAN_TEST",
            message=(
                "Kruskal-Wallis tests stochastic dominance across ranked distributions. "
                "Do not interpret as a general test of equal medians or means without "
                "identical-shape assumptions."
            ),
            non_dismissible=True,
        ),
    ]
    if any(int(g.size) < 5 for g in arrays):
        warnings.append(
            WarningItem(
                code="SMALL_GROUP_CHI2_APPROX",
                message=(
                    "At least one group has n < 5; asymptotic chi-square p-value approximation "
                    "may be inaccurate."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Kruskal-Wallis H Test",
        "valid_sample_count": total_n,
        "values": {
            "null_hypothesis": h0,
            "alpha": p.alpha,
            "method_used": "asymptotic_chi2_tie_adjusted",
            "group_count": k,
            "total_n": total_n,
            "df": float(k - 1),
            "ties_present": has_ties,
            "statistic": _safe_float(h_stat),
            "p_value": p_val,
            "reject_null": reject,
            "effect_size": {
                "epsilon_squared": eps_sq,
                "formula": "(H - k + 1) / (N - k) [raw; may be negative if H < k - 1]",
            },
            "interpretation_note": _interpretation(reject, p.alpha, h0),
        },
        "units": {"statistic": "H", "p_value": "probability", "epsilon_squared": "ratio"},
        "undefined": [],
        "warnings": warnings,
        "checks": _base_checks(total_n, miss_n, inf_n),
    }


def dispatch_phase63_statistics_tool(
    tool_id: str, df: pd.DataFrame, params: BaseModel
) -> dict[str, Any]:
    """Execute one of the 10 authorized Phase 6.3 statistical hypothesis testing tools."""
    if tool_id == "statistics:ttest_one_sample":
        return _compute_ttest_one_sample(df, cast(StatsOneSampleTTestParams, params))
    if tool_id == "statistics:ttest_independent":
        return _compute_two_sample_ttest(
            df, cast(StatsTwoGroupNumericParams, params), equal_var=True
        )
    if tool_id == "statistics:ttest_welch":
        return _compute_two_sample_ttest(
            df, cast(StatsTwoGroupNumericParams, params), equal_var=False
        )
    if tool_id == "statistics:ttest_paired":
        return _compute_ttest_paired(df, cast(StatsPairedTTestParams, params))
    if tool_id == "statistics:anova_one_way":
        return _compute_anova_one_way(df, cast(StatsMultiGroupParams, params))
    if tool_id == "statistics:chi_square":
        return _compute_chi_square(df, cast(StatsChiSquareParams, params))
    if tool_id == "statistics:fisher_exact":
        return _compute_fisher_exact(df, cast(StatsFisherExactParams, params))
    if tool_id == "statistics:mann_whitney":
        return _compute_mann_whitney(df, cast(StatsMannWhitneyParams, params))
    if tool_id == "statistics:wilcoxon":
        return _compute_wilcoxon(df, cast(StatsWilcoxonParams, params))
    if tool_id == "statistics:kruskal_wallis":
        return _compute_kruskal_wallis(df, cast(StatsMultiGroupParams, params))
    raise ValidationAppError(
        f"Tool '{tool_id}' is not implemented in Phase 6.3 statistical tests.",
        code="TOOL_NOT_AVAILABLE",
    )
