"""Deterministic Phase 6.4 Linear Regression & Model Evaluation (3 Conditional V1 tools).

Implemented strictly with locked NumPy 2.5.5 and SciPy 1.18.1 (zero statsmodels/scikit-learn):
- regression:linear_simple
- regression:linear_multiple
- ml:regression_evaluation

Numerical, statistical, and leakage-safety invariants:
- SVD-based OLS (`scipy.linalg.svd(..., full_matrices=False)`); NEVER inverts X'X.
- Scale-aware rank tolerance (`max(n, p) * eps * s_max`) and near-perfect-fit residual tolerance
  (`max(n, 1) * eps * sst_ref`, strictly scale-invariant for tiny and huge targets).
- Distinguishes centered vs uncentered R^2 and adjusted R^2 when `fit_intercept=False`.
- Uses centered out-of-sample R^2 for prediction evaluation and baseline comparisons.
- Labels coefficient inference strictly as conventional OLS (homoscedastic, independent, normal).
- Pre-exclusion leakage checks: duplicate `row_id`, group disjointness, and strict
  `max(train_time) < min(test_time)` (including timestamp ties) run BEFORE dropping NaN rows.
- Never claims external predictions are verified leakage-free merely because split checks passed.
- Explicitly discloses MAPE zero-actual exclusions and `abs(actual)` denominator convention.
- Durbin-Watson warns whenever no explicit `order_column` is provided.
- Bounded diagnostic summaries only (zero raw row-level residual/leverage dumps).
"""

from __future__ import annotations

import math
from typing import Any, cast

import numpy as np
import pandas as pd
from pydantic import BaseModel
from scipy import linalg, stats  # type: ignore[import-untyped]

from analystflow.analytical.contracts import (
    UndefinedMetricExplanation,
    ValidationCheckOutcome,
    ValidationLevel,
    ValidationSeverity,
    WarningItem,
)
from analystflow.analytical.engine.parameters import (
    RegressionEvaluationParams,
    RegressionMultipleParams,
    RegressionSimpleParams,
)
from analystflow.analytical.numerical import normalize_float
from analystflow.core.errors import ValidationAppError

_SHAPIRO_MIN_N = 3
_SHAPIRO_MAX_N = 5000
_EPS = float(np.finfo(np.float64).eps)

_NON_CAUSAL_WARNING = WarningItem(
    code="CORRELATION_NOT_CAUSATION",
    message=(
        "Linear regression estimates conditional association under stated assumptions; "
        "it does not establish causation without valid causal identification."
    ),
    non_dismissible=True,
)
_NON_SIGNIFICANT_DISCLAIMER = (
    "A coefficient p-value >= alpha indicates insufficient evidence to reject beta_j = 0; "
    "it does not prove the true coefficient is zero."
)
_EXTERNAL_LINEAGE_NOTE = (
    "Split hygiene checks alone do not verify that externally supplied predictions or baselines "
    "are free from upstream preprocessing, feature, or target leakage."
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


def _order_key_series(series: pd.Series) -> pd.Series:
    """Convert numeric or datetime-parseable series to a sortable float64 key."""
    if pd.api.types.is_numeric_dtype(series.dtype) and not pd.api.types.is_bool_dtype(series.dtype):
        return series.astype("float64")
    if pd.api.types.is_datetime64_any_dtype(series.dtype):
        return series.astype("int64").astype("float64")
    try:
        parsed = pd.to_datetime(series, errors="raise", utc=True)
        return cast(pd.Series, parsed.astype("int64").astype("float64"))
    except (ValueError, TypeError) as exc:
        raise ValidationAppError(
            "Order/time column must be numeric or parseable timestamps.",
            code="INVALID_COLUMN_TYPE",
        ) from exc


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
                else "No valid observations available; regression metrics returned as null."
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


def _check_duplicate_row_ids(df: pd.DataFrame, row_id_col: str | None) -> None:
    """Run BEFORE any NaN exclusion so dropped rows cannot hide duplicate identities."""
    if row_id_col is None:
        return
    _require_col(df, row_id_col)
    ids = cast(pd.Series, df[row_id_col])
    if bool(ids.isna().any()):
        raise ValidationAppError(
            f"row_id_column '{row_id_col}' contains missing values.",
            code="INVALID_ROW_ID",
        )
    if bool(ids.duplicated(keep=False).any()):
        raise ValidationAppError(
            f"Duplicate row identifiers detected in '{row_id_col}' (checked before exclusions).",
            code="DUPLICATE_ROW_ID",
        )


def _check_group_disjoint(train_groups: pd.Series, eval_groups: pd.Series, group_col: str) -> None:
    tr_set = set(train_groups.dropna().astype(str).tolist())
    ev_set = set(eval_groups.dropna().astype(str).tolist())
    overlap = tr_set & ev_set
    if overlap:
        raise ValidationAppError(
            f"Group leakage detected in '{group_col}': {len(overlap)} group(s) appear in both "
            "training and evaluation partitions (checked before exclusions).",
            code="GROUP_LEAKAGE_DETECTED",
        )


def _check_strict_chronological(
    train_times: pd.Series, eval_times: pd.Series, time_col: str
) -> None:
    tr_keys = _order_key_series(train_times.dropna())
    ev_keys = _order_key_series(eval_times.dropna())
    if tr_keys.empty or ev_keys.empty:
        raise ValidationAppError(
            f"time_column '{time_col}' lacks non-null values in train or evaluation partition.",
            code="CHRONOLOGICAL_LEAKAGE_DETECTED",
        )
    max_tr = float(tr_keys.max())
    min_ev = float(ev_keys.min())
    if max_tr >= min_ev:
        raise ValidationAppError(
            f"Chronological leakage detected in '{time_col}': requires strict "
            "max(train_time) < min(test_time) (timestamp ties rejected).",
            code="CHRONOLOGICAL_LEAKAGE_DETECTED",
        )


def _compute_eval_metrics(
    actual: np.ndarray[Any, Any],
    predicted: np.ndarray[Any, Any],
    *,
    include_mape: bool = False,
) -> tuple[dict[str, Any], list[UndefinedMetricExplanation]]:
    """Compute centered out-of-sample regression metrics cleanly."""
    n = int(actual.size)
    undef: list[UndefinedMetricExplanation] = []
    errors = predicted - actual
    mae = float(np.mean(np.abs(errors)))
    mse = float(np.mean(errors**2))
    rmse = float(math.sqrt(mse))
    bias = float(np.mean(errors))
    sse = float(np.sum(errors**2))
    sst = float(np.sum((actual - float(np.mean(actual))) ** 2))
    r2_val: float | None
    if sst <= _EPS * float(np.sum(actual**2)):
        r2_val = None
        undef.append(
            UndefinedMetricExplanation(
                metric_name="r2_centered",
                reason="Zero target variance in evaluation partition; centered R^2 is undefined.",
            )
        )
    else:
        r2_val = _safe_float(1.0 - sse / sst)

    out: dict[str, Any] = {
        "n": n,
        "mae": _safe_float(mae),
        "mse": _safe_float(mse),
        "rmse": _safe_float(rmse),
        "bias": _safe_float(bias),
        "r2_centered": r2_val,
        "r2_convention": "centered (1 - SSE / sum((y_eval - mean(y_eval))^2))",
    }
    if include_mape:
        nonzero_mask = actual != 0.0
        zero_excluded = int(np.sum(~nonzero_mask))
        valid_count = int(np.sum(nonzero_mask))
        if valid_count == 0:
            mape_val: float | None = None
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="mape",
                    reason="All evaluation actual values are zero; MAPE is undefined.",
                )
            )
        else:
            mape_val = _safe_float(
                float(np.mean(np.abs(errors[nonzero_mask] / actual[nonzero_mask])) * 100.0)
            )
        out["mape"] = mape_val
        out["mape_unit"] = "percent"
        out["mape_formula"] = "mean(|pred - actual| / |actual|) * 100 (actual == 0 excluded)"
        out["mape_valid_count"] = valid_count
        out["mape_zero_actual_excluded_count"] = zero_excluded
    return out, undef


def _svd_ols_fit(x_mat: np.ndarray[Any, Any], y_vec: np.ndarray[Any, Any]) -> dict[str, Any]:
    """Compute SVD-based OLS, effective rank, condition number, and leverage without X'X inv."""
    n, p = x_mat.shape
    u_mat, s_vals, vt_mat = linalg.svd(x_mat, full_matrices=False)
    s_max = float(s_vals[0]) if s_vals.size > 0 else 0.0
    rank_tol = float(max(n, p) * _EPS * s_max)
    eff_rank = int(np.sum(s_vals > rank_tol))
    s_min = float(s_vals[-1]) if s_vals.size > 0 else 0.0
    cond_raw = float(s_max / s_min) if (s_min > rank_tol) else math.inf

    if eff_rank < p:
        return {
            "rank_deficient": True,
            "effective_rank": eff_rank,
            "rank_tolerance": rank_tol,
            "condition_number_raw": None if not math.isfinite(cond_raw) else cond_raw,
        }

    # Exact OLS via SVD: beta = V * diag(1/s) * U^T * y
    ut_y = u_mat.T @ y_vec
    beta = vt_mat.T @ (ut_y / s_vals)
    fitted = x_mat @ beta
    residuals = y_vec - fitted
    leverage = np.sum(u_mat**2, axis=1)
    # Gram-inverse factor (X'X)^(-1) = V * diag(1/s^2) * V^T (computed strictly via SVD)
    scaled_vt = vt_mat / s_vals[:, np.newaxis]
    xtx_inv_diag = np.sum(scaled_vt**2, axis=0)
    return {
        "rank_deficient": False,
        "effective_rank": eff_rank,
        "rank_tolerance": rank_tol,
        "condition_number_raw": None if not math.isfinite(cond_raw) else cond_raw,
        "beta": beta,
        "fitted": fitted,
        "residuals": residuals,
        "leverage": leverage,
        "xtx_inv_diag": xtx_inv_diag,
    }


def _compute_standardized_cond(x_pred: np.ndarray[Any, Any]) -> float | None:
    means = np.mean(x_pred, axis=0)
    stds = np.std(x_pred, axis=0, ddof=1)
    if bool((stds == 0.0).any()):
        return None
    z = (x_pred - means) / stds
    _, s_vals, _ = linalg.svd(z, full_matrices=False)
    if s_vals.size == 0 or float(s_vals[-1]) == 0.0:
        return None
    return _safe_float(float(s_vals[0] / s_vals[-1]))


def _compute_vifs(
    x_pred: np.ndarray[Any, Any], feature_names: list[str]
) -> tuple[list[dict[str, Any]], float]:
    """Compute exact VIF_j = 1 / (1 - R_j^2) via SVD OLS on centered predictors."""
    n, k = x_pred.shape
    if k == 1:
        return (
            [
                {
                    "feature": feature_names[0],
                    "vif": 1.0,
                    "status": "finite",
                    "r2_auxiliary": 0.0,
                }
            ],
            1.0,
        )
    out: list[dict[str, Any]] = []
    max_vif = 1.0
    for j in range(k):
        yj = x_pred[:, j]
        others = np.delete(x_pred, j, axis=1)
        x_aux = np.column_stack([np.ones(n, dtype="float64"), others])
        fit_j = _svd_ols_fit(x_aux, yj)
        if fit_j["rank_deficient"]:
            out.append(
                {
                    "feature": feature_names[j],
                    "vif": None,
                    "status": "infinite",
                    "r2_auxiliary": 1.0,
                }
            )
            max_vif = math.inf
            continue
        sse_j = float(np.sum(fit_j["residuals"] ** 2))
        sst_j = float(np.sum((yj - float(np.mean(yj))) ** 2))
        if sst_j <= _EPS * float(np.sum(yj**2)):
            out.append(
                {
                    "feature": feature_names[j],
                    "vif": None,
                    "status": "undefined_constant_feature",
                    "r2_auxiliary": None,
                }
            )
            continue
        r2_j = max(0.0, min(1.0, 1.0 - sse_j / sst_j))
        if 1.0 - r2_j <= _EPS * max(1.0, float(n)):
            out.append(
                {
                    "feature": feature_names[j],
                    "vif": None,
                    "status": "infinite",
                    "r2_auxiliary": _safe_float(r2_j),
                }
            )
            max_vif = math.inf
        else:
            vif_j = 1.0 / (1.0 - r2_j)
            max_vif = max(max_vif, vif_j)
            out.append(
                {
                    "feature": feature_names[j],
                    "vif": _safe_float(vif_j),
                    "status": "finite",
                    "r2_auxiliary": _safe_float(r2_j),
                }
            )
    return out, max_vif


def _compute_breusch_pagan(
    x_pred: np.ndarray[Any, Any], residuals: np.ndarray[Any, Any], alpha: float
) -> dict[str, Any]:
    """Koenker studentized Breusch-Pagan LM test: n * R_aux^2 ~ chi2(df=k)."""
    n, k = x_pred.shape
    if n <= k + 1:
        return {
            "test": "breusch_pagan_koenker",
            "status": "unavailable",
            "lm_statistic": None,
            "df": k,
            "p_value": None,
            "homoscedastic_at_alpha": None,
            "formula": "LM = n * R_aux^2 (aux OLS of e^2 on [1, X]) ~ chi2(df=k)",
            "reason": f"Requires n > k + 1 (got n={n}, k={k}).",
        }
    e2 = residuals**2
    sst_e2 = float(np.sum((e2 - float(np.mean(e2))) ** 2))
    if sst_e2 <= _EPS * float(np.sum(e2**2)):
        return {
            "test": "breusch_pagan_koenker",
            "status": "degenerate",
            "lm_statistic": None,
            "df": k,
            "p_value": None,
            "homoscedastic_at_alpha": None,
            "formula": "LM = n * R_aux^2 (aux OLS of e^2 on [1, X]) ~ chi2(df=k)",
            "reason": "Squared residuals have zero variance; LM statistic is undefined.",
        }
    x_aux = np.column_stack([np.ones(n, dtype="float64"), x_pred])
    fit = _svd_ols_fit(x_aux, e2)
    if fit["rank_deficient"]:
        return {
            "test": "breusch_pagan_koenker",
            "status": "unavailable",
            "lm_statistic": None,
            "df": k,
            "p_value": None,
            "homoscedastic_at_alpha": None,
            "formula": "LM = n * R_aux^2 (aux OLS of e^2 on [1, X]) ~ chi2(df=k)",
            "reason": "Auxiliary design matrix is rank-deficient.",
        }
    sse_e2 = float(np.sum(fit["residuals"] ** 2))
    r2_aux = max(0.0, min(1.0, 1.0 - sse_e2 / sst_e2))
    lm_stat = float(n * r2_aux)
    p_val = _safe_float(stats.chi2.sf(lm_stat, df=k))
    return {
        "test": "breusch_pagan_koenker",
        "status": "evaluated",
        "lm_statistic": _safe_float(lm_stat),
        "df": k,
        "p_value": p_val,
        "homoscedastic_at_alpha": (p_val >= alpha) if p_val is not None else None,
        "formula": "LM = n * R_aux^2 (aux OLS of e^2 on [1, X]) ~ chi2(df=k)",
        "reason": None,
    }


def _shapiro_residual_diag(residuals: np.ndarray[Any, Any], alpha: float) -> dict[str, Any]:
    n = int(residuals.size)
    if n < _SHAPIRO_MIN_N or n > _SHAPIRO_MAX_N:
        return {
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
    if float(np.ptp(residuals)) == 0.0:
        return {
            "test": "shapiro_wilk",
            "status": "degenerate",
            "n": n,
            "statistic": None,
            "p_value": None,
            "normal_at_alpha": None,
            "reason": "Residuals have near-zero variance; normality test is degenerate.",
        }
    res: Any = stats.shapiro(residuals)
    p_val = _safe_float(res.pvalue)
    return {
        "test": "shapiro_wilk",
        "status": "evaluated",
        "n": n,
        "statistic": _safe_float(res.statistic),
        "p_value": p_val,
        "normal_at_alpha": (p_val >= alpha) if p_val is not None else None,
        "reason": None,
    }


def _run_ols_regression(
    df: pd.DataFrame,
    *,
    method_name: str,
    target_col: str,
    feature_cols: list[str],
    fit_intercept: bool,
    alpha: float,
    split_mode: str,
    test_fraction: float,
    seed: int | None,
    order_col: str | None,
    time_col: str | None,
    group_col: str | None,
    row_id_col: str | None,
) -> dict[str, Any]:
    if len(set(feature_cols)) != len(feature_cols):
        raise ValidationAppError(
            "Duplicate columns detected in feature_columns.",
            code="INVALID_TOOL_PARAMETERS",
        )
    if target_col in feature_cols:
        raise ValidationAppError(
            "target_column cannot also appear in feature_columns.",
            code="INVALID_TOOL_PARAMETERS",
        )

    # Pre-exclusion duplicate row_id guard!
    _check_duplicate_row_ids(df, row_id_col)

    y_ser, y_miss, y_inf = _extract_numeric(df, target_col)
    x_sers: list[pd.Series] = []
    miss_total = y_miss
    inf_total = y_inf
    for fc in feature_cols:
        xs, fm, fi = _extract_numeric(df, fc)
        x_sers.append(xs)
        miss_total = max(miss_total, fm)
        inf_total = max(inf_total, fi)

    # Validate split columns BEFORE exclusion so missing targets cannot hide leakage
    if split_mode == "chronological":
        if time_col is None:
            raise ValidationAppError(
                "split_mode='chronological' requires time_column.",
                code="INVALID_TOOL_PARAMETERS",
            )
        _require_col(df, time_col)
    if split_mode == "group":
        if group_col is None:
            raise ValidationAppError(
                "split_mode='group' requires group_column.",
                code="INVALID_TOOL_PARAMETERS",
            )
        _require_col(df, group_col)
    if split_mode == "random" and seed is None:
        raise ValidationAppError(
            "split_mode='random' requires an explicit deterministic seed.",
            code="INVALID_TOOL_PARAMETERS",
        )
    if order_col is not None:
        _require_col(df, order_col)

    # Build aligned full dataframe
    cols_dict: dict[str, Any] = {"_y": y_ser}
    for i in range(len(feature_cols)):
        cols_dict[f"_x{i}"] = x_sers[i]
    if order_col is not None:
        cols_dict["_order"] = _order_key_series(cast(pd.Series, df[order_col]))
    if time_col is not None:
        cols_dict["_time"] = cast(pd.Series, df[time_col])
    if group_col is not None:
        cols_dict["_group"] = cast(pd.Series, df[group_col])
    full_df = pd.DataFrame(cols_dict, index=df.index)

    # Partition BEFORE dropping NaNs where chronological/group split applies
    n_all = int(full_df.shape[0])
    train_raw: pd.DataFrame
    eval_raw: pd.DataFrame | None = None
    if split_mode == "none":
        train_raw = full_df
    elif split_mode == "chronological":
        if time_col is None:
            raise ValidationAppError(
                "split_mode='chronological' requires time_column.",
                code="INVALID_TOOL_PARAMETERS",
            )
        t_keys = _order_key_series(cast(pd.Series, full_df["_time"]))
        ordered_idx = full_df.assign(_tk=t_keys).sort_values("_tk", kind="mergesort").index
        full_ord = full_df.loc[ordered_idx]
        cut = max(1, math.floor(n_all * (1.0 - test_fraction)))
        # Advance cut past ties so max(train_time) < min(test_time) strictly when possible
        tk_ord = _order_key_series(cast(pd.Series, full_ord["_time"])).to_numpy()
        while cut < n_all and tk_ord[cut - 1] == tk_ord[cut]:
            cut += 1
        if cut >= n_all:
            raise ValidationAppError(
                f"Chronological split on '{time_col}' cannot separate train and test without "
                "timestamp ties.",
                code="CHRONOLOGICAL_LEAKAGE_DETECTED",
            )
        train_raw = full_ord.iloc[:cut]
        ev_part = full_ord.iloc[cut:]
        _check_strict_chronological(
            cast(pd.Series, train_raw["_time"]),
            cast(pd.Series, ev_part["_time"]),
            time_col,
        )
        eval_raw = ev_part
    elif split_mode == "group":
        if group_col is None:
            raise ValidationAppError(
                "split_mode='group' requires group_column.",
                code="INVALID_TOOL_PARAMETERS",
            )
        grp_ser = cast(pd.Series, full_df["_group"])
        if bool(grp_ser.isna().any()):
            raise ValidationAppError(
                f"group_column '{group_col}' contains missing values.",
                code="INVALID_GROUP_VALUE",
            )
        uniq_groups = sorted(grp_ser.astype(str).unique().tolist())
        if len(uniq_groups) < 2:
            raise ValidationAppError(
                "split_mode='group' requires at least 2 distinct groups.",
                code="INVALID_GROUP_COUNT",
            )
        rng = np.random.default_rng(seed if seed is not None else 0)
        perm = rng.permutation(len(uniq_groups))
        n_test_g = max(1, round(len(uniq_groups) * test_fraction))
        n_test_g = min(n_test_g, len(uniq_groups) - 1)
        eval_groups = {uniq_groups[int(i)] for i in perm[:n_test_g]}
        is_eval = grp_ser.astype(str).isin(eval_groups)
        train_raw = full_df.loc[~is_eval]
        ev_part = full_df.loc[is_eval]
        _check_group_disjoint(
            cast(pd.Series, train_raw["_group"]),
            cast(pd.Series, ev_part["_group"]),
            group_col,
        )
        eval_raw = ev_part
    else:  # random
        if seed is None:
            raise ValidationAppError(
                "split_mode='random' requires an explicit deterministic seed.",
                code="INVALID_TOOL_PARAMETERS",
            )
        rng = np.random.default_rng(seed)
        perm = rng.permutation(n_all)
        cut = max(1, min(n_all - 1, math.floor(n_all * (1.0 - test_fraction))))
        train_raw = full_df.iloc[perm[:cut]]
        eval_raw = full_df.iloc[perm[cut:]]

    needed_cols = ["_y"] + [f"_x{i}" for i in range(len(feature_cols))]
    train_df = train_raw.dropna(subset=needed_cols)
    if order_col is not None:
        train_df = train_df.sort_values("_order", kind="mergesort")
    elif time_col is not None and split_mode == "chronological":
        tk_tr = _order_key_series(cast(pd.Series, train_df["_time"]))
        train_df = train_df.assign(_tk=tk_tr).sort_values("_tk", kind="mergesort")

    n = int(train_df.shape[0])
    k = len(feature_cols)
    p = k + (1 if fit_intercept else 0)
    if n <= p:
        return _blocked_output(
            method_name=method_name,
            valid_n=n,
            missing_n=miss_total,
            non_finite_n=inf_total,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=(
                f"OLS requires n > p observations in training sample (got n={n}, p={p} parameters)."
            ),
            metric_name="coefficients",
            values={
                "n_train": n,
                "p_parameters": p,
                "split_mode": split_mode,
                "fit_intercept": fit_intercept,
            },
        )

    y_tr = cast(pd.Series, train_df["_y"]).to_numpy(dtype="float64")
    x_pred = np.column_stack(
        [cast(pd.Series, train_df[f"_x{i}"]).to_numpy(dtype="float64") for i in range(k)]
    )
    x_mat = np.column_stack([np.ones(n, dtype="float64"), x_pred]) if fit_intercept else x_pred
    param_names = (["intercept"] if fit_intercept else []) + feature_cols

    fit = _svd_ols_fit(x_mat, y_tr)
    if fit["rank_deficient"]:
        return _blocked_output(
            method_name=method_name,
            valid_n=n,
            missing_n=miss_total,
            non_finite_n=inf_total,
            check_code="RANK_DEFICIENT",
            message=(
                f"Design matrix is rank-deficient (effective_rank={fit['effective_rank']} < p={p} "
                f"at scale-aware tolerance {fit['rank_tolerance']:.3e}). Remove collinear or "
                "constant predictors."
            ),
            metric_name="coefficients",
            values={
                "n_train": n,
                "p_parameters": p,
                "effective_rank": fit["effective_rank"],
                "rank_tolerance": _safe_float(fit["rank_tolerance"]),
                "condition_number_raw": _safe_float(fit["condition_number_raw"]),
            },
        )

    beta: np.ndarray[Any, Any] = fit["beta"]
    residuals: np.ndarray[Any, Any] = fit["residuals"]
    leverage: np.ndarray[Any, Any] = fit["leverage"]
    xtx_inv_diag: np.ndarray[Any, Any] = fit["xtx_inv_diag"]

    df_resid = n - p
    sse = float(np.sum(residuals**2))
    sst_centered = float(np.sum((y_tr - float(np.mean(y_tr))) ** 2))
    sst_uncentered = float(np.sum(y_tr**2))
    sse_tol = float(max(n, 1) * _EPS * (sst_centered if fit_intercept else sst_uncentered))
    near_perfect_fit = sse <= sse_tol

    mse_resid = 0.0 if near_perfect_fit else sse / df_resid
    rmse_in = math.sqrt(sse / n)
    mae_in = float(np.mean(np.abs(residuals)))

    undef: list[UndefinedMetricExplanation] = []
    warnings: list[WarningItem] = [_NON_CAUSAL_WARNING]

    if near_perfect_fit:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="coefficient_t_and_p",
                reason=(
                    f"Near-perfect fit (SSE={sse:.3e} <= tolerance {sse_tol:.3e}); "
                    "t-statistics, p-values, and confidence intervals are omitted."
                ),
            )
        )
        warnings.append(
            WarningItem(
                code="NEAR_PERFECT_FIT",
                message=(
                    "Residuals are within machine numerical tolerance; conventional OLS "
                    "inference statistics are reported as null."
                ),
                non_dismissible=True,
            )
        )

    # Coefficient table (conventional homoscedastic normal OLS inference)
    t_crit = float(stats.t.ppf(1.0 - alpha / 2.0, df_resid))
    coefficients: list[dict[str, Any]] = []
    for idx, pname in enumerate(param_names):
        est = float(beta[idx])
        if near_perfect_fit:
            coefficients.append(
                {
                    "term": pname,
                    "estimate": _safe_float(est),
                    "std_error": 0.0,
                    "t_statistic": None,
                    "p_value": None,
                    "ci_lower": None,
                    "ci_upper": None,
                    "significant_at_alpha": None,
                }
            )
        else:
            se = math.sqrt(max(0.0, mse_resid * float(xtx_inv_diag[idx])))
            if se <= 0.0:
                t_val = None
                p_val = None
                ci_lo = None
                ci_hi = None
            else:
                t_val = _safe_float(est / se)
                p_val = _safe_float(2.0 * stats.t.sf(abs(est / se), df_resid))
                ci_lo = _safe_float(est - t_crit * se)
                ci_hi = _safe_float(est + t_crit * se)
            coefficients.append(
                {
                    "term": pname,
                    "estimate": _safe_float(est),
                    "std_error": _safe_float(se),
                    "t_statistic": t_val,
                    "p_value": p_val,
                    "ci_lower": ci_lo,
                    "ci_upper": ci_hi,
                    "significant_at_alpha": (p_val < alpha) if p_val is not None else None,
                }
            )

    # R^2, adjusted R^2 (explicit centered vs uncentered!)
    r2_centered: float | None = (
        _safe_float(1.0 - sse / sst_centered) if sst_centered > 0.0 else None
    )
    if fit_intercept:
        r2_primary = r2_centered
        adj_r2_primary = (
            _safe_float(1.0 - (1.0 - r2_centered) * ((n - 1) / df_resid))
            if r2_centered is not None
            else None
        )
        r2_uncentered: float | None = None
        adj_r2_uncentered: float | None = None
        r2_conv = "centered"
        df_model = k
        ssr = max(0.0, sst_centered - sse)
    else:
        r2_uncentered = _safe_float(1.0 - sse / sst_uncentered) if sst_uncentered > 0.0 else None
        adj_r2_uncentered = (
            _safe_float(1.0 - (1.0 - r2_uncentered) * (n / df_resid))
            if r2_uncentered is not None
            else None
        )
        r2_primary = r2_uncentered
        adj_r2_primary = adj_r2_uncentered
        r2_conv = "uncentered_primary (no intercept); centered R^2 also reported"
        df_model = p
        ssr = max(0.0, sst_uncentered - sse)

    if near_perfect_fit or df_model <= 0 or mse_resid <= 0.0:
        f_stat: float | None = None
        f_p: float | None = None
    else:
        f_raw = (ssr / df_model) / mse_resid
        f_stat = _safe_float(f_raw)
        f_p = _safe_float(stats.f.sf(f_raw, df_model, df_resid))

    # Diagnostics
    cond_std = _compute_standardized_cond(x_pred)
    vifs, max_vif = _compute_vifs(x_pred, feature_cols)
    if (cond_std is not None and cond_std > 30.0) or max_vif > 10.0:
        warnings.append(
            WarningItem(
                code="MULTICOLLINEARITY_WARNING",
                message=(
                    f"Elevated multicollinearity detected (standardized cond={cond_std}, "
                    f"max_vif={'inf' if not math.isfinite(max_vif) else f'{max_vif:.2f}'}). "
                    "Coefficient estimates may be unstable."
                ),
                non_dismissible=True,
            )
        )

    shapiro = _shapiro_residual_diag(residuals, alpha)
    bp = _compute_breusch_pagan(x_pred, residuals, alpha)
    if bp["status"] == "evaluated" and bp["homoscedastic_at_alpha"] is False:
        warnings.append(
            WarningItem(
                code="HETEROSCEDASTICITY_DETECTED",
                message=(
                    "Koenker Breusch-Pagan test suggests heteroscedastic residuals (p < alpha); "
                    "conventional OLS standard errors and p-values may be biased."
                ),
                non_dismissible=True,
            )
        )

    order_explicit = order_col is not None or split_mode == "chronological"
    if not near_perfect_fit and sse > 0.0:
        dw_val = _safe_float(float(np.sum(np.diff(residuals) ** 2)) / sse)
    else:
        dw_val = None
    if not order_explicit:
        warnings.append(
            WarningItem(
                code="DW_ORDER_UNSPECIFIED",
                message=(
                    "No explicit order_column provided; Durbin-Watson statistic has no "
                    "meaningful temporal or serial autocorrelation interpretation."
                ),
                non_dismissible=True,
            )
        )

    # Leverage & Cook's distance (bounded summaries only)
    lev_max = float(np.max(leverage))
    high_lev_count = int(np.sum(leverage > (2.0 * p / n)))
    if near_perfect_fit or mse_resid <= 0.0:
        max_cooks: float | None = None
        cooks_status = "undefined_near_perfect_fit"
        high_cooks_count = 0
    elif bool((1.0 - leverage <= _EPS).any()):
        max_cooks = None
        cooks_status = "infinite_leverage"
        high_cooks_count = int(np.sum(1.0 - leverage <= _EPS))
    else:
        cooks = ((residuals**2) / (p * mse_resid)) * (leverage / ((1.0 - leverage) ** 2))
        max_cooks = _safe_float(float(np.max(cooks)))
        cooks_status = "finite"
        high_cooks_count = int(np.sum(cooks > (4.0 / n)))

    # Out-of-sample evaluation when split_mode != "none"
    eval_section: dict[str, Any] | None = None
    if eval_raw is not None:
        eval_df = eval_raw.dropna(subset=needed_cols)
        if eval_df.empty:
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="out_of_sample_metrics",
                    reason="No complete evaluation rows remained after listwise NaN exclusion.",
                )
            )
        else:
            y_ev = cast(pd.Series, eval_df["_y"]).to_numpy(dtype="float64")
            x_ev_pred = np.column_stack(
                [cast(pd.Series, eval_df[f"_x{i}"]).to_numpy(dtype="float64") for i in range(k)]
            )
            x_ev = (
                np.column_stack([np.ones(int(eval_df.shape[0]), dtype="float64"), x_ev_pred])
                if fit_intercept
                else x_ev_pred
            )
            preds_ev = x_ev @ beta
            # Mean baseline computed strictly from training targets ONLY
            y_train_mean = float(np.mean(y_tr))
            base_preds = np.full(int(eval_df.shape[0]), y_train_mean, dtype="float64")
            model_ev, ev_undef = _compute_eval_metrics(y_ev, preds_ev, include_mape=False)
            base_ev, _ = _compute_eval_metrics(y_ev, base_preds, include_mape=False)
            undef.extend(ev_undef)
            rmse_m = model_ev["rmse"]
            rmse_b = base_ev["rmse"]
            mae_m = model_ev["mae"]
            mae_b = base_ev["mae"]
            eval_section = {
                "split_mode": split_mode,
                "seed": seed,
                "n_train": n,
                "n_eval": int(eval_df.shape[0]),
                "baseline_method": "training_mean_target_only",
                "training_target_mean": _safe_float(y_train_mean),
                "model_metrics": model_ev,
                "baseline_metrics": base_ev,
                "rmse_vs_baseline": (
                    _safe_float(rmse_m - rmse_b)
                    if (rmse_m is not None and rmse_b is not None)
                    else None
                ),
                "mae_vs_baseline": (
                    _safe_float(mae_m - mae_b)
                    if (mae_m is not None and mae_b is not None)
                    else None
                ),
                "beats_baseline_rmse": (
                    bool(rmse_m < rmse_b) if (rmse_m is not None and rmse_b is not None) else None
                ),
                "beats_baseline_mae": (
                    bool(mae_m < mae_b) if (mae_m is not None and mae_b is not None) else None
                ),
            }

    return {
        "method_name": method_name,
        "valid_sample_count": n,
        "values": {
            "evaluation_scope": (
                "in_sample_inference_only" if split_mode == "none" else "out_of_sample_evaluated"
            ),
            "inference_convention": "conventional_ols_homoscedastic_normal",
            "solver": "scipy.linalg.svd (full_matrices=False; no X'X inversion)",
            "fit_intercept": fit_intercept,
            "alpha": alpha,
            "ci_level": normalize_float(1.0 - alpha),
            "n_train": n,
            "p_parameters": p,
            "df_model": df_model,
            "df_residual": df_resid,
            "effective_rank": fit["effective_rank"],
            "rank_tolerance": _safe_float(fit["rank_tolerance"]),
            "sse_tolerance": _safe_float(sse_tol),
            "coefficients": coefficients,
            "fit_metrics": {
                "r2_convention": r2_conv,
                "r2": r2_primary,
                "adjusted_r2": adj_r2_primary,
                "r2_centered": r2_centered,
                "r2_uncentered": r2_uncentered,
                "adjusted_r2_uncentered": adj_r2_uncentered,
                "sse": _safe_float(sse),
                "rmse_in_sample": _safe_float(rmse_in),
                "mae_in_sample": _safe_float(mae_in),
                "f_statistic": f_stat,
                "f_p_value": f_p,
            },
            "diagnostics": {
                "condition_number_raw": _safe_float(fit["condition_number_raw"]),
                "condition_number_standardized": cond_std,
                "condition_number_formula": "s_max / s_min from SVD",
                "vif": vifs,
                "vif_formula": "1 / (1 - R_j^2) via SVD OLS on centered predictors",
                "residual_normality": shapiro,
                "heteroscedasticity": bp,
                "durbin_watson": {
                    "statistic": dw_val,
                    "order_meaningful": order_explicit,
                    "formula": "sum((e_t - e_{t-1})^2) / sum(e_t^2)",
                },
                "leverage": {
                    "max_leverage": _safe_float(lev_max),
                    "high_leverage_threshold": _safe_float(2.0 * p / n),
                    "high_leverage_count": high_lev_count,
                    "formula": "h_ii = sum_r U[i, r]^2 (thin SVD left singular vectors)",
                },
                "cooks_distance": {
                    "max_cooks_distance": max_cooks,
                    "status": cooks_status,
                    "high_cooks_threshold": _safe_float(4.0 / n),
                    "high_cooks_count": high_cooks_count,
                    "formula": "D_i = (e_i^2 / (p * MSE)) * (h_ii / (1 - h_ii)^2)",
                },
            },
            "out_of_sample": eval_section,
            "interpretation_note": (
                f"Conventional OLS inference assumes linearity, independent errors, "
                f"homoscedasticity, and normality. {_NON_SIGNIFICANT_DISCLAIMER}"
            ),
        },
        "units": {"r2": "ratio", "p_value": "probability"},
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(n, miss_total, inf_total),
    }


def _compute_regression_evaluation(
    df: pd.DataFrame, p: RegressionEvaluationParams
) -> dict[str, Any]:
    _require_col(df, p.split_column)
    _check_duplicate_row_ids(df, p.row_id_column)

    actual_ser, a_miss, a_inf = _extract_numeric(df, p.actual_column)
    pred_ser, pr_miss, pr_inf = _extract_numeric(df, p.predicted_column)
    base_ser: pd.Series | None = None
    if p.baseline_column is not None:
        base_ser, _, _ = _extract_numeric(df, p.baseline_column)

    split_ser = cast(pd.Series, df[p.split_column]).astype(str)
    train_mask = split_ser == p.train_label
    eval_mask = split_ser == p.eval_label
    if not bool(train_mask.any()):
        raise ValidationAppError(
            f"No rows found matching train_label={p.train_label!r} in '{p.split_column}'.",
            code="INVALID_EVALUATION_PARTITION",
        )
    if not bool(eval_mask.any()):
        raise ValidationAppError(
            f"No rows found matching eval_label={p.eval_label!r} in '{p.split_column}'.",
            code="INVALID_EVALUATION_PARTITION",
        )

    # Pre-exclusion group disjointness and strict chronological leakage checks!
    if p.group_column is not None:
        _require_col(df, p.group_column)
        grp_ser = cast(pd.Series, df[p.group_column])
        _check_group_disjoint(
            cast(pd.Series, grp_ser.loc[train_mask]),
            cast(pd.Series, grp_ser.loc[eval_mask]),
            p.group_column,
        )
    if p.time_column is not None:
        _require_col(df, p.time_column)
        tm_ser = cast(pd.Series, df[p.time_column])
        _check_strict_chronological(
            cast(pd.Series, tm_ser.loc[train_mask]),
            cast(pd.Series, tm_ser.loc[eval_mask]),
            p.time_column,
        )

    train_actual = actual_ser.loc[train_mask].dropna().to_numpy(dtype="float64")
    if train_actual.size == 0:
        raise ValidationAppError(
            "Training partition contains no valid actual target values for baseline calculation.",
            code="INVALID_EVALUATION_PARTITION",
        )

    eval_data: dict[str, Any] = {
        "actual": actual_ser.loc[eval_mask],
        "pred": pred_ser.loc[eval_mask],
    }
    if base_ser is not None:
        eval_data["base"] = base_ser.loc[eval_mask]
    eval_df = pd.DataFrame(eval_data).dropna(subset=["actual", "pred"])
    if base_ser is not None:
        eval_df = eval_df.dropna(subset=["base"])

    n_eval = int(eval_df.shape[0])
    if n_eval < 2:
        return _blocked_output(
            method_name="Out-of-Sample Regression Evaluation",
            valid_n=n_eval,
            missing_n=max(a_miss, pr_miss),
            non_finite_n=max(a_inf, pr_inf),
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=f"Regression evaluation requires n >= 2 evaluation rows (got {n_eval}).",
            metric_name="evaluation_metrics",
            values={"n_eval": n_eval, "n_train": int(train_actual.size)},
        )

    y_ev = cast(pd.Series, eval_df["actual"]).to_numpy(dtype="float64")
    pred_ev = cast(pd.Series, eval_df["pred"]).to_numpy(dtype="float64")
    if base_ser is not None:
        base_ev = cast(pd.Series, eval_df["base"]).to_numpy(dtype="float64")
        baseline_provenance = "external_supplied_unverified_lineage"
    else:
        train_mean = float(np.mean(train_actual))
        base_ev = np.full(n_eval, train_mean, dtype="float64")
        baseline_provenance = "computed_from_training_partition_mean"

    model_metrics, undef = _compute_eval_metrics(y_ev, pred_ev, include_mape=p.include_mape)
    baseline_metrics, _ = _compute_eval_metrics(y_ev, base_ev, include_mape=p.include_mape)
    rmse_m, rmse_b = model_metrics["rmse"], baseline_metrics["rmse"]
    mae_m, mae_b = model_metrics["mae"], baseline_metrics["mae"]

    warnings: list[WarningItem] = [
        _NON_CAUSAL_WARNING,
        WarningItem(
            code="EXTERNAL_PREDICTION_LINEAGE_UNVERIFIED",
            message=_EXTERNAL_LINEAGE_NOTE,
            non_dismissible=True,
        ),
    ]
    if p.include_mape and model_metrics.get("mape_zero_actual_excluded_count", 0) > 0:
        warnings.append(
            WarningItem(
                code="MAPE_ZERO_ACTUAL_EXCLUDED",
                message=(
                    f"Excluded {model_metrics['mape_zero_actual_excluded_count']} zero-actual "
                    "row(s) from MAPE calculation (denominator=abs(actual), no epsilon added)."
                ),
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Out-of-Sample Regression Evaluation",
        "valid_sample_count": n_eval,
        "values": {
            "n_train": int(train_actual.size),
            "n_eval": n_eval,
            "train_label": p.train_label,
            "eval_label": p.eval_label,
            "prediction_provenance": "external_supplied_unverified_lineage",
            "baseline_provenance": baseline_provenance,
            "model_metrics": model_metrics,
            "baseline_metrics": baseline_metrics,
            "rmse_vs_baseline": (
                _safe_float(rmse_m - rmse_b)
                if (rmse_m is not None and rmse_b is not None)
                else None
            ),
            "mae_vs_baseline": (
                _safe_float(mae_m - mae_b) if (mae_m is not None and mae_b is not None) else None
            ),
            "beats_baseline_rmse": (
                bool(rmse_m < rmse_b) if (rmse_m is not None and rmse_b is not None) else None
            ),
            "beats_baseline_mae": (
                bool(mae_m < mae_b) if (mae_m is not None and mae_b is not None) else None
            ),
            "leakage_checks": {
                "duplicate_row_id_checked": p.row_id_column is not None,
                "group_disjointness_checked": p.group_column is not None,
                "strict_chronological_checked": p.time_column is not None,
                "external_predictions_verified_leakage_free": False,
                "note": _EXTERNAL_LINEAGE_NOTE,
            },
        },
        "units": {"r2_centered": "ratio"},
        "undefined": undef,
        "warnings": warnings,
        "checks": _base_checks(n_eval, max(a_miss, pr_miss), max(a_inf, pr_inf)),
    }


def dispatch_phase64_regression_tool(
    tool_id: str, df: pd.DataFrame, params: BaseModel
) -> dict[str, Any]:
    """Execute one of the 3 authorized Phase 6.4 regression/evaluation tools."""
    if tool_id == "regression:linear_simple":
        p = cast(RegressionSimpleParams, params)
        return _run_ols_regression(
            df,
            method_name="Simple Linear Regression (SVD OLS)",
            target_col=p.target_column,
            feature_cols=[p.feature_column],
            fit_intercept=p.fit_intercept,
            alpha=p.alpha,
            split_mode=p.split_mode,
            test_fraction=p.test_fraction,
            seed=p.seed,
            order_col=p.order_column,
            time_col=p.time_column,
            group_col=p.group_column,
            row_id_col=p.row_id_column,
        )
    if tool_id == "regression:linear_multiple":
        p = cast(RegressionMultipleParams, params)
        return _run_ols_regression(
            df,
            method_name="Multiple Linear Regression (SVD OLS)",
            target_col=p.target_column,
            feature_cols=list(p.feature_columns),
            fit_intercept=p.fit_intercept,
            alpha=p.alpha,
            split_mode=p.split_mode,
            test_fraction=p.test_fraction,
            seed=p.seed,
            order_col=p.order_column,
            time_col=p.time_column,
            group_col=p.group_column,
            row_id_col=p.row_id_column,
        )
    if tool_id == "ml:regression_evaluation":
        return _compute_regression_evaluation(df, cast(RegressionEvaluationParams, params))
    raise ValidationAppError(
        f"Tool '{tool_id}' is not implemented in Phase 6.4 regression tools.",
        code="TOOL_NOT_AVAILABLE",
    )
