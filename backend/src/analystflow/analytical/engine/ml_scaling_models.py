"""Deterministic Phase 6.5a Scaling, Classification & Evaluation (6 Conditional V1 tools).

Manual-only tools powered by locked scikit-learn 1.10.0, NumPy 2.5.5, SciPy 1.18.1, Pandas 3.1.2:
- preprocessing:standard_scale
- preprocessing:minmax_scale
- ml:logistic_regression
- ml:decision_tree
- ml:random_forest
- ml:classification_evaluation

Security, governance & numerical invariants:
- Single-threaded execution enforced (`n_jobs=1` + `threadpoolctl.threadpool_limits(limits=1)`).
- ZERO pickle, cloudpickle, or joblib model serialization — bounded JSON summaries only.
- Bounded rows (<= 50,000), features (<= 50), classes (<= 20), iterations, depth, trees.
- Training-only fitting for scaling, models, and majority-class baselines.
- Excludes target, split, row_id, group, and time columns strictly from predictors.
- Pre-exclusion leakage checks (duplicate row_id, group disjointness, strict
  max(train_time) < min(test_time)) execute BEFORE dropping missing rows.
- Binary ROC-AUC uses continuous scores/probabilities ONLY (never hard labels) and explicitly
  identifies `positive_class`.
- Scaling tools explicitly record `material_transformation_persisted=False` and `required_gates`
  `["G1", "G2"]` so read-only summaries never bypass standalone V1->V2 Gate G2 governance.
"""

from __future__ import annotations

import math
import warnings
from collections import Counter
from typing import Any, cast

import numpy as np
import pandas as pd
from pydantic import BaseModel
from sklearn.ensemble import RandomForestClassifier  # type: ignore[import-untyped]
from sklearn.exceptions import ConvergenceWarning  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from sklearn.metrics import (  # type: ignore[import-untyped]
    accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.preprocessing import StandardScaler  # type: ignore[import-untyped]
from sklearn.tree import DecisionTreeClassifier  # type: ignore[import-untyped]
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from analystflow.analytical.contracts import (
    UndefinedMetricExplanation,
    ValidationCheckOutcome,
    ValidationLevel,
    ValidationSeverity,
    WarningItem,
)
from analystflow.analytical.engine.parameters import (
    MlClassificationEvaluationParams,
    MlDecisionTreeParams,
    MlLogisticRegressionParams,
    MlRandomForestParams,
    MlScalingParams,
    MlStandardScalingParams,
)
from analystflow.analytical.engine.regression_models import (
    _check_duplicate_row_ids,
    _check_group_disjoint,
    _check_strict_chronological,
    _extract_numeric,
    _order_key_series,
    _require_col,
    _safe_float,
)
from analystflow.core.errors import ValidationAppError

_MAX_ML_ROWS = 50_000
_MAX_CLASSES = 20

_NON_CAUSAL_WARNING = WarningItem(
    code="CORRELATION_NOT_CAUSATION",
    message=(
        "Predictive classification captures statistical patterns in historical data; "
        "it does not establish causation."
    ),
    non_dismissible=True,
)
_EXTERNAL_LINEAGE_NOTE = (
    "Split hygiene checks alone do not verify that externally supplied predictions, scores, or "
    "baselines are free from upstream preprocessing, feature, or target leakage."
)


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
                else "No valid observations available; outputs returned as null."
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
    warnings_list: list[WarningItem] | None = None,
) -> dict[str, Any]:
    return {
        "method_name": method_name,
        "valid_sample_count": valid_n,
        "values": values,
        "units": {},
        "undefined": [UndefinedMetricExplanation(metric_name=metric_name, reason=message)],
        "warnings": list(warnings_list or []),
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


def _check_row_limit(df: pd.DataFrame) -> None:
    if int(df.shape[0]) > _MAX_ML_ROWS:
        raise ValidationAppError(
            f"Dataset row count ({df.shape[0]}) exceeds ML analytical limit ({_MAX_ML_ROWS}).",
            code="DATASET_ROW_LIMIT_EXCEEDED",
        )


def _validate_feature_list(
    feature_cols: tuple[str, ...],
    *,
    forbidden: dict[str, str | None],
) -> list[str]:
    feats = list(feature_cols)
    if len(set(feats)) != len(feats):
        raise ValidationAppError(
            "Duplicate columns detected in feature_columns.",
            code="INVALID_TOOL_PARAMETERS",
        )
    for role, col_name in forbidden.items():
        if col_name is not None and col_name in feats:
            raise ValidationAppError(
                f"Column '{col_name}' ({role}) must not appear in feature_columns.",
                code="INVALID_TOOL_PARAMETERS",
            )
    return feats


def _majority_class_deterministic(y_train: list[str]) -> str:
    """Deterministic majority class: highest count, breaking ties by smallest sorted label."""
    counts = Counter(y_train)
    best_count = max(counts.values())
    tied = sorted(label for label, c in counts.items() if c == best_count)
    return tied[0]


def _compute_classification_metrics(
    y_true: list[str],
    y_pred: list[str],
    *,
    labels: list[str],
    pos_class: str | None = None,
    pos_scores: np.ndarray[Any, Any] | None = None,
) -> tuple[dict[str, Any], list[UndefinedMetricExplanation], list[WarningItem]]:
    undef: list[UndefinedMetricExplanation] = []
    warns: list[WarningItem] = []

    acc = _safe_float(accuracy_score(y_true, y_pred))
    p_mac, r_mac, f1_mac, _ = precision_recall_fscore_support(
        y_true, y_pred, labels=labels, average="macro", zero_division=cast(Any, 0)
    )
    p_w, r_w, f1_w, _ = precision_recall_fscore_support(
        y_true, y_pred, labels=labels, average="weighted", zero_division=cast(Any, 0)
    )
    cm = confusion_matrix(y_true, y_pred, labels=labels).tolist()

    unique_true = sorted(set(y_true))
    roc_auc: float | None = None
    auc_status = "not_applicable"
    if len(labels) == 2 and pos_class is not None:
        if pos_scores is None:
            auc_status = "unavailable_no_scores"
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="roc_auc",
                    reason=(
                        "ROC-AUC requires continuous positive-class scores or probabilities "
                        "(never computed from hard predicted labels)."
                    ),
                )
            )
        elif len(unique_true) < 2:
            auc_status = "undefined_single_class_eval"
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="roc_auc",
                    reason="Evaluation partition contains fewer than 2 classes; AUC is undefined.",
                )
            )
        else:
            y_bin = np.array([1 if y == pos_class else 0 for y in y_true], dtype="int64")
            roc_auc = _safe_float(roc_auc_score(y_bin, pos_scores))
            auc_status = "evaluated"
    elif len(labels) > 2:
        auc_status = "not_applicable_multiclass"
    elif len(unique_true) < 2:
        auc_status = "undefined_single_class_eval"

    if len(unique_true) < len(labels):
        warns.append(
            WarningItem(
                code="ABSENT_EVAL_CLASS",
                message=(
                    f"Evaluation partition contains {len(unique_true)} of {len(labels)} known "
                    "classes; macro metrics reflect zero_division=0 for absent labels."
                ),
                non_dismissible=True,
            )
        )

    return (
        {
            "n": len(y_true),
            "accuracy": acc,
            "precision_macro": _safe_float(p_mac),
            "recall_macro": _safe_float(r_mac),
            "f1_macro": _safe_float(f1_mac),
            "precision_weighted": _safe_float(p_w),
            "recall_weighted": _safe_float(r_w),
            "f1_weighted": _safe_float(f1_w),
            "roc_auc": roc_auc,
            "roc_auc_status": auc_status,
            "positive_class": pos_class if len(labels) == 2 else None,
            "labels": labels,
            "confusion_matrix": cm,
        },
        undef,
        warns,
    )


def _split_dataframe_pre_exclusion(
    df: pd.DataFrame,
    *,
    split_mode: str,
    test_fraction: float,
    seed: int,
    target_col: str,
    stratify: bool,
    time_col: str | None,
    group_col: str | None,
    row_id_col: str | None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    _check_duplicate_row_ids(df, row_id_col)
    n_all = int(df.shape[0])
    if n_all < 4:
        raise ValidationAppError(
            f"Classification split requires at least 4 rows (got {n_all}).",
            code="INSUFFICIENT_SAMPLE_SIZE",
        )

    if split_mode == "chronological":
        if time_col is None:
            raise ValidationAppError(
                "split_mode='chronological' requires time_column.",
                code="INVALID_TOOL_PARAMETERS",
            )
        _require_col(df, time_col)
        t_keys = _order_key_series(cast(pd.Series, df[time_col]))
        ordered_idx = df.assign(_tk=t_keys).sort_values("_tk", kind="mergesort").index
        full_ord = df.loc[ordered_idx]
        cut = max(1, math.floor(n_all * (1.0 - test_fraction)))
        tk_ord = _order_key_series(cast(pd.Series, full_ord[time_col])).to_numpy()
        while cut < n_all and tk_ord[cut - 1] == tk_ord[cut]:
            cut += 1
        if cut >= n_all:
            raise ValidationAppError(
                f"Chronological split on '{time_col}' cannot separate train and test without "
                "timestamp ties.",
                code="CHRONOLOGICAL_LEAKAGE_DETECTED",
            )
        tr_df = full_ord.iloc[:cut]
        ev_df = full_ord.iloc[cut:]
        _check_strict_chronological(
            cast(pd.Series, tr_df[time_col]), cast(pd.Series, ev_df[time_col]), time_col
        )
        return tr_df, ev_df

    if split_mode == "group":
        if group_col is None:
            raise ValidationAppError(
                "split_mode='group' requires group_column.",
                code="INVALID_TOOL_PARAMETERS",
            )
        _require_col(df, group_col)
        grp_ser = cast(pd.Series, df[group_col])
        if bool(grp_ser.isna().any()):
            raise ValidationAppError(
                f"group_column '{group_col}' contains missing values.",
                code="INVALID_GROUP_VALUE",
            )
        uniq = sorted(grp_ser.astype(str).unique().tolist())
        if len(uniq) < 2:
            raise ValidationAppError(
                "split_mode='group' requires at least 2 distinct groups.",
                code="INVALID_GROUP_COUNT",
            )
        rng = np.random.default_rng(seed)
        perm = rng.permutation(len(uniq))
        n_test_g = max(1, min(len(uniq) - 1, round(len(uniq) * test_fraction)))
        eval_groups = {uniq[int(i)] for i in perm[:n_test_g]}
        is_eval = grp_ser.astype(str).isin(eval_groups)
        tr_df = df.loc[~is_eval]
        ev_df = df.loc[is_eval]
        _check_group_disjoint(
            cast(pd.Series, tr_df[group_col]), cast(pd.Series, ev_df[group_col]), group_col
        )
        return tr_df, ev_df

    # Random split (deterministic stratified when requested and feasible)
    rng = np.random.default_rng(seed)
    target_ser = cast(pd.Series, df[target_col])
    if stratify and not bool(target_ser.isna().any()):
        y_str = target_ser.astype(str)
        counts = y_str.value_counts()
        if int(counts.min()) >= 2:
            tr_idx: list[Any] = []
            ev_idx: list[Any] = []
            for label in sorted(counts.index.tolist()):
                lbl_idx = df.index[y_str == label].to_numpy()
                perm = rng.permutation(len(lbl_idx))
                n_ev = max(1, min(len(lbl_idx) - 1, round(len(lbl_idx) * test_fraction)))
                ev_idx.extend(lbl_idx[perm[:n_ev]].tolist())
                tr_idx.extend(lbl_idx[perm[n_ev:]].tolist())
            return df.loc[tr_idx], df.loc[ev_idx]
    perm = rng.permutation(n_all)
    cut = max(1, min(n_all - 1, math.floor(n_all * (1.0 - test_fraction))))
    return df.iloc[perm[:cut]], df.iloc[perm[cut:]]


# ---------------------------------------------------------------------------
# 1 & 2. Training-Only Scaling (read-only parameter summary; G1 + G2 noted)
# ---------------------------------------------------------------------------


def _run_training_only_scaler(
    df: pd.DataFrame,
    *,
    tool_id: str,
    feature_cols_tuple: tuple[str, ...],
    split_column: str,
    train_label: str,
    eval_label: str,
    row_id_column: str | None,
    group_column: str | None,
    time_column: str | None,
    feature_range: tuple[float, float] = (0.0, 1.0),
) -> dict[str, Any]:
    _check_row_limit(df)
    _require_col(df, split_column)
    _check_duplicate_row_ids(df, row_id_column)
    feats = _validate_feature_list(
        feature_cols_tuple,
        forbidden={
            "split_column": split_column,
            "row_id_column": row_id_column,
            "group_column": group_column,
            "time_column": time_column,
        },
    )
    if tool_id == "preprocessing:minmax_scale" and feature_range[0] >= feature_range[1]:
        raise ValidationAppError(
            "feature_range_min must be strictly less than feature_range_max.",
            code="INVALID_TOOL_PARAMETERS",
        )

    split_ser = cast(pd.Series, df[split_column]).astype(str)
    tr_mask = split_ser == train_label
    ev_mask = split_ser == eval_label
    if not bool(tr_mask.any()) or not bool(ev_mask.any()):
        raise ValidationAppError(
            f"Both train_label={train_label!r} and eval_label={eval_label!r} must exist "
            f"in '{split_column}'.",
            code="INVALID_EVALUATION_PARTITION",
        )
    if group_column is not None:
        _require_col(df, group_column)
        g_ser = cast(pd.Series, df[group_column])
        _check_group_disjoint(
            cast(pd.Series, g_ser.loc[tr_mask]), cast(pd.Series, g_ser.loc[ev_mask]), group_column
        )
    if time_column is not None:
        _require_col(df, time_column)
        t_ser = cast(pd.Series, df[time_column])
        _check_strict_chronological(
            cast(pd.Series, t_ser.loc[tr_mask]), cast(pd.Series, t_ser.loc[ev_mask]), time_column
        )

    miss_max = 0
    inf_max = 0
    num_cols: dict[str, pd.Series] = {}
    for fc in feats:
        s, m, inf_n = _extract_numeric(df, fc)
        num_cols[fc] = s
        miss_max = max(miss_max, m)
        inf_max = max(inf_max, inf_n)

    num_df = pd.DataFrame(num_cols, index=df.index)
    tr_df = num_df.loc[tr_mask].dropna()
    ev_df = num_df.loc[ev_mask].dropna()
    n_tr = int(tr_df.shape[0])
    n_ev = int(ev_df.shape[0])
    method_name = (
        "Training-Only Standard Scaler (z-score, ddof=0)"
        if tool_id == "preprocessing:standard_scale"
        else "Training-Only Min-Max Scaler"
    )
    if n_tr < 1:
        return _blocked_output(
            method_name=method_name,
            valid_n=0,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message="No complete numeric rows available in training partition.",
            metric_name="scaler_parameters",
            values={"n_train": 0, "n_eval": n_ev},
        )

    params_out: list[dict[str, Any]] = []
    constant_skipped: list[str] = []
    rmin, rmax = feature_range
    for fc in feats:
        tr_vals = cast(pd.Series, tr_df[fc]).to_numpy(dtype="float64")
        ev_vals = cast(pd.Series, ev_df[fc]).to_numpy(dtype="float64") if n_ev > 0 else np.array([])
        if tool_id == "preprocessing:standard_scale":
            mean_v = float(np.mean(tr_vals))
            std_v = float(np.std(tr_vals, ddof=0))
            if std_v == 0.0:
                constant_skipped.append(fc)
                params_out.append(
                    {
                        "feature": fc,
                        "status": "constant_skipped",
                        "train_mean": _safe_float(mean_v),
                        "train_std_ddof0": 0.0,
                        "eval_scaled_min": None,
                        "eval_scaled_max": None,
                    }
                )
            else:
                ev_sc = (ev_vals - mean_v) / std_v if ev_vals.size > 0 else np.array([])
                params_out.append(
                    {
                        "feature": fc,
                        "status": "fitted_train_only",
                        "train_mean": _safe_float(mean_v),
                        "train_std_ddof0": _safe_float(std_v),
                        "eval_scaled_min": _safe_float(np.min(ev_sc)) if ev_sc.size > 0 else None,
                        "eval_scaled_max": _safe_float(np.max(ev_sc)) if ev_sc.size > 0 else None,
                    }
                )
        else:
            lo = float(np.min(tr_vals))
            hi = float(np.max(tr_vals))
            span = hi - lo
            if span == 0.0:
                constant_skipped.append(fc)
                params_out.append(
                    {
                        "feature": fc,
                        "status": "constant_skipped",
                        "train_min": _safe_float(lo),
                        "train_max": _safe_float(hi),
                        "feature_range": [rmin, rmax],
                        "eval_scaled_min": None,
                        "eval_scaled_max": None,
                    }
                )
            else:
                ev_sc = (
                    rmin + ((ev_vals - lo) / span) * (rmax - rmin)
                    if ev_vals.size > 0
                    else np.array([])
                )
                params_out.append(
                    {
                        "feature": fc,
                        "status": "fitted_train_only",
                        "train_min": _safe_float(lo),
                        "train_max": _safe_float(hi),
                        "feature_range": [rmin, rmax],
                        "eval_scaled_min": _safe_float(np.min(ev_sc)) if ev_sc.size > 0 else None,
                        "eval_scaled_max": _safe_float(np.max(ev_sc)) if ev_sc.size > 0 else None,
                    }
                )

    warnings_list: list[WarningItem] = [
        WarningItem(
            code="G2_REQUIRED_FOR_PERSISTENCE",
            message=(
                "Gate G1 authorizes this read-only training-only scaling summary only; "
                "persisting a transformed dataset version (V2+) requires explicit Gate G2 "
                "approval through the preprocessing governance workflow."
            ),
            non_dismissible=True,
        )
    ]
    if constant_skipped:
        warnings_list.append(
            WarningItem(
                code="CONSTANT_FEATURE_SKIPPED",
                message=f"Constant training feature(s) skipped safely: {constant_skipped}.",
                non_dismissible=True,
            )
        )

    return {
        "method_name": method_name,
        "valid_sample_count": n_tr,
        "values": {
            "execution_mode": "training_only_summary_no_dataset_mutation",
            "material_transformation_persisted": False,
            "required_gates": ["G1", "G2"],
            "n_train": n_tr,
            "n_eval": n_ev,
            "train_label": train_label,
            "eval_label": eval_label,
            "fitted_on": "training_partition_only",
            "parameters": params_out,
            "constant_features_skipped": constant_skipped,
        },
        "units": {},
        "undefined": [],
        "warnings": warnings_list,
        "checks": _base_checks(n_tr, miss_max, inf_max),
    }


# ---------------------------------------------------------------------------
# 3, 4, 5. Supervised Classification (Logistic Regression, Decision Tree, RF)
# ---------------------------------------------------------------------------


def _run_classifier(
    df: pd.DataFrame,
    *,
    tool_id: str,
    target_column: str,
    feature_columns: tuple[str, ...],
    seed: int,
    split_mode: str,
    test_fraction: float,
    stratify: bool,
    positive_class: str | None,
    time_column: str | None,
    group_column: str | None,
    row_id_column: str | None,
    hyperparams: dict[str, Any],
) -> dict[str, Any]:
    _check_row_limit(df)
    _require_col(df, target_column)
    feats = _validate_feature_list(
        feature_columns,
        forbidden={
            "target_column": target_column,
            "time_column": time_column,
            "group_column": group_column,
            "row_id_column": row_id_column,
        },
    )
    miss_max = int(cast(pd.Series, df[target_column]).isna().sum())
    inf_max = 0
    num_data: dict[str, pd.Series] = {}
    for fc in feats:
        s, m, inf_n = _extract_numeric(df, fc)
        num_data[fc] = s
        miss_max = max(miss_max, m)
        inf_max = max(inf_max, inf_n)

    # Pre-exclusion split & leakage checks run on raw df BEFORE dropping NaNs
    tr_raw, ev_raw = _split_dataframe_pre_exclusion(
        df,
        split_mode=split_mode,
        test_fraction=test_fraction,
        seed=seed,
        target_col=target_column,
        stratify=stratify,
        time_col=time_column,
        group_col=group_column,
        row_id_col=row_id_column,
    )

    num_df = pd.DataFrame(num_data, index=df.index)
    tr_full = num_df.loc[tr_raw.index].copy()
    tr_full["_y"] = cast(pd.Series, tr_raw[target_column])
    ev_full = num_df.loc[ev_raw.index].copy()
    ev_full["_y"] = cast(pd.Series, ev_raw[target_column])

    tr_clean = tr_full.dropna()
    ev_clean = ev_full.dropna()
    n_tr = int(tr_clean.shape[0])
    n_ev = int(ev_clean.shape[0])

    method_map = {
        "ml:logistic_regression": "Logistic Regression Classifier (Single-Threaded, Seeded)",
        "ml:decision_tree": "Decision Tree Classifier (Bounded Depth, Seeded)",
        "ml:random_forest": "Random Forest Classifier (n_jobs=1, Bounded, Seeded)",
    }
    method_name = method_map[tool_id]

    if n_tr < 2 or n_ev < 1:
        return _blocked_output(
            method_name=method_name,
            valid_n=n_tr,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=f"Classifier requires n_train >= 2 and n_eval >= 1 (got {n_tr}, {n_ev}).",
            metric_name="classification_metrics",
            values={"n_train": n_tr, "n_eval": n_ev, "seed": seed},
        )

    y_tr = cast(pd.Series, tr_clean["_y"]).astype(str).tolist()
    y_ev = cast(pd.Series, ev_clean["_y"]).astype(str).tolist()
    train_classes = sorted(set(y_tr))
    if len(train_classes) < 2:
        return _blocked_output(
            method_name=method_name,
            valid_n=n_tr,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="SINGLE_CLASS_PARTITION",
            message="Training partition contains fewer than 2 distinct target classes.",
            metric_name="classification_metrics",
            values={"n_train": n_tr, "train_classes": train_classes, "seed": seed},
        )
    if len(train_classes) > _MAX_CLASSES:
        raise ValidationAppError(
            f"Target class count ({len(train_classes)}) exceeds limit ({_MAX_CLASSES}).",
            code="CLASS_LIMIT_EXCEEDED",
        )

    unseen_eval = sorted(set(y_ev) - set(train_classes))
    all_labels = sorted(set(train_classes) | set(y_ev))

    pos_class: str | None = None
    if len(train_classes) == 2:
        if positive_class is not None:
            if positive_class not in train_classes:
                raise ValidationAppError(
                    f"positive_class={positive_class!r} not in training classes {train_classes}.",
                    code="INVALID_TOOL_PARAMETERS",
                )
            pos_class = positive_class
        else:
            pos_class = train_classes[1]

    x_tr = tr_clean[feats].to_numpy(dtype="float64")
    x_ev = ev_clean[feats].to_numpy(dtype="float64")

    converged = True
    convergence_msg: str | None = None
    with threadpool_limits(limits=1), warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        if tool_id == "ml:logistic_regression":
            scaler = StandardScaler()
            x_tr_s = scaler.fit_transform(x_tr)
            x_ev_s = scaler.transform(x_ev)
            model: Any = LogisticRegression(
                C=hyperparams["c_regularization"],
                max_iter=hyperparams["max_iter"],
                random_state=seed,
                solver="lbfgs",
            )
            model.fit(x_tr_s, y_tr)
            preds = [str(v) for v in model.predict(x_ev_s).tolist()]
            proba = model.predict_proba(x_ev_s)
            model_classes = [str(c) for c in model.classes_.tolist()]
            interpretability: dict[str, Any] = {
                "type": "standardized_coefficients",
                "classes": model_classes,
                "coefficients": [[_safe_float(v) for v in row] for row in model.coef_.tolist()],
                "intercept": [_safe_float(v) for v in model.intercept_.tolist()],
                "features": feats,
            }
        elif tool_id == "ml:decision_tree":
            model = DecisionTreeClassifier(
                max_depth=hyperparams["max_depth"],
                min_samples_leaf=hyperparams["min_samples_leaf"],
                random_state=seed,
            )
            model.fit(x_tr, y_tr)
            preds = [str(v) for v in model.predict(x_ev).tolist()]
            proba = model.predict_proba(x_ev)
            model_classes = [str(c) for c in model.classes_.tolist()]
            interpretability = {
                "type": "gini_feature_importances",
                "importances": [
                    {"feature": fc, "importance": _safe_float(v)}
                    for fc, v in zip(feats, model.feature_importances_.tolist(), strict=True)
                ],
            }
        else:  # random_forest
            model = RandomForestClassifier(
                n_estimators=hyperparams["n_estimators"],
                max_depth=hyperparams["max_depth"],
                min_samples_leaf=hyperparams["min_samples_leaf"],
                n_jobs=1,
                random_state=seed,
            )
            model.fit(x_tr, y_tr)
            preds = [str(v) for v in model.predict(x_ev).tolist()]
            proba = model.predict_proba(x_ev)
            model_classes = [str(c) for c in model.classes_.tolist()]
            interpretability = {
                "type": "gini_feature_importances",
                "importances": [
                    {"feature": fc, "importance": _safe_float(v)}
                    for fc, v in zip(feats, model.feature_importances_.tolist(), strict=True)
                ],
            }
        for w in caught:
            if issubclass(w.category, ConvergenceWarning):
                converged = False
                convergence_msg = str(w.message)

    pos_scores: np.ndarray[Any, Any] | None = None
    if len(train_classes) == 2 and pos_class is not None and pos_class in model_classes:
        pos_idx = model_classes.index(pos_class)
        pos_scores = np.asarray(proba[:, pos_idx], dtype="float64")

    # Majority-class baseline fitted on y_tr ONLY (deterministic tie-break: smallest sorted label)
    maj_label = _majority_class_deterministic(y_tr)
    base_preds = [maj_label] * n_ev
    base_scores = (
        np.full(n_ev, float(y_tr.count(pos_class)) / float(n_tr), dtype="float64")
        if (len(train_classes) == 2 and pos_class is not None)
        else None
    )

    # Model and baseline evaluated on identical y_ev rows!
    model_metrics, undef_m, warn_m = _compute_classification_metrics(
        y_ev, y_pred=preds, labels=all_labels, pos_class=pos_class, pos_scores=pos_scores
    )
    base_metrics, _, _ = _compute_classification_metrics(
        y_ev, y_pred=base_preds, labels=all_labels, pos_class=pos_class, pos_scores=base_scores
    )

    warnings_list: list[WarningItem] = [_NON_CAUSAL_WARNING, *warn_m]
    if unseen_eval:
        warnings_list.append(
            WarningItem(
                code="UNSEEN_EVAL_CLASS",
                message=(
                    f"Evaluation partition contains class(es) absent from training: {unseen_eval}."
                ),
                non_dismissible=True,
            )
        )
    if not converged:
        warnings_list.append(
            WarningItem(
                code="CONVERGENCE_WARNING",
                message=f"Optimizer did not converge within max_iter: {convergence_msg}",
                non_dismissible=True,
            )
        )

    acc_m, acc_b = model_metrics["accuracy"], base_metrics["accuracy"]
    f1_m, f1_b = model_metrics["f1_macro"], base_metrics["f1_macro"]
    return {
        "method_name": method_name,
        "valid_sample_count": n_tr,
        "values": {
            "serialization_disabled": True,
            "threads_limited_to": 1,
            "seed": seed,
            "split_mode": split_mode,
            "n_train": n_tr,
            "n_eval": n_ev,
            "train_classes": train_classes,
            "unseen_eval_classes": unseen_eval,
            "positive_class": pos_class,
            "converged": converged,
            "baseline_method": "majority_class_train_only (ties broken by smallest sorted label)",
            "baseline_majority_class": maj_label,
            "model_metrics": model_metrics,
            "baseline_metrics": base_metrics,
            "accuracy_vs_baseline": (
                _safe_float(acc_m - acc_b) if (acc_m is not None and acc_b is not None) else None
            ),
            "f1_macro_vs_baseline": (
                _safe_float(f1_m - f1_b) if (f1_m is not None and f1_b is not None) else None
            ),
            "beats_baseline_accuracy": (
                bool(acc_m > acc_b) if (acc_m is not None and acc_b is not None) else None
            ),
            "beats_baseline_f1_macro": (
                bool(f1_m > f1_b) if (f1_m is not None and f1_b is not None) else None
            ),
            "interpretability": interpretability,
            "hyperparameters": hyperparams,
        },
        "units": {"accuracy": "ratio", "f1_macro": "ratio", "roc_auc": "ratio"},
        "undefined": undef_m,
        "warnings": warnings_list,
        "checks": _base_checks(n_tr, miss_max, inf_max),
    }


# ---------------------------------------------------------------------------
# 6. External Classification Evaluation (`ml:classification_evaluation`)
# ---------------------------------------------------------------------------


def _compute_classification_evaluation(
    df: pd.DataFrame, p: MlClassificationEvaluationParams
) -> dict[str, Any]:
    _check_row_limit(df)
    _require_col(df, p.actual_column)
    _require_col(df, p.predicted_column)
    _require_col(df, p.split_column)
    _check_duplicate_row_ids(df, p.row_id_column)

    split_ser = cast(pd.Series, df[p.split_column]).astype(str)
    tr_mask = split_ser == p.train_label
    ev_mask = split_ser == p.eval_label
    if not bool(tr_mask.any()) or not bool(ev_mask.any()):
        raise ValidationAppError(
            f"Both train_label={p.train_label!r} and eval_label={p.eval_label!r} must exist "
            f"in '{p.split_column}'.",
            code="INVALID_EVALUATION_PARTITION",
        )
    if p.group_column is not None:
        _require_col(df, p.group_column)
        g_ser = cast(pd.Series, df[p.group_column])
        _check_group_disjoint(
            cast(pd.Series, g_ser.loc[tr_mask]), cast(pd.Series, g_ser.loc[ev_mask]), p.group_column
        )
    if p.time_column is not None:
        _require_col(df, p.time_column)
        t_ser = cast(pd.Series, df[p.time_column])
        _check_strict_chronological(
            cast(pd.Series, t_ser.loc[tr_mask]), cast(pd.Series, t_ser.loc[ev_mask]), p.time_column
        )

    score_ser: pd.Series | None = None
    s_miss = 0
    s_inf = 0
    if p.score_column is not None:
        score_ser, s_miss, s_inf = _extract_numeric(df, p.score_column)

    tr_actual_ser = cast(pd.Series, df.loc[tr_mask, p.actual_column]).dropna()
    y_tr = tr_actual_ser.astype(str).tolist()
    if not y_tr:
        raise ValidationAppError(
            "Training partition contains no valid actual target values.",
            code="INVALID_EVALUATION_PARTITION",
        )

    ev_dict: dict[str, Any] = {
        "actual": cast(pd.Series, df.loc[ev_mask, p.actual_column]),
        "pred": cast(pd.Series, df.loc[ev_mask, p.predicted_column]),
    }
    if score_ser is not None:
        ev_dict["score"] = score_ser.loc[ev_mask]
    if p.baseline_column is not None:
        _require_col(df, p.baseline_column)
        ev_dict["base"] = cast(pd.Series, df.loc[ev_mask, p.baseline_column])

    ev_df = pd.DataFrame(ev_dict).dropna()
    n_eval = int(ev_df.shape[0])
    if n_eval < 1:
        return _blocked_output(
            method_name="Out-of-Sample Classification Evaluation",
            valid_n=0,
            missing_n=s_miss,
            non_finite_n=s_inf,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message="No complete evaluation rows remain after excluding missing values.",
            metric_name="classification_metrics",
            values={"n_eval": 0, "n_train": len(y_tr)},
        )

    y_ev = cast(pd.Series, ev_df["actual"]).astype(str).tolist()
    y_pred = cast(pd.Series, ev_df["pred"]).astype(str).tolist()
    labels = sorted(set(y_tr) | set(y_ev) | set(y_pred))
    if len(labels) > _MAX_CLASSES:
        raise ValidationAppError(
            f"Class count ({len(labels)}) exceeds limit ({_MAX_CLASSES}).",
            code="CLASS_LIMIT_EXCEEDED",
        )

    pos_class: str | None = None
    if len(labels) == 2:
        if p.positive_class is not None:
            if p.positive_class not in labels:
                raise ValidationAppError(
                    f"positive_class={p.positive_class!r} not in classes {labels}.",
                    code="INVALID_TOOL_PARAMETERS",
                )
            pos_class = p.positive_class
        else:
            pos_class = labels[1]

    pos_scores = (
        cast(pd.Series, ev_df["score"]).to_numpy(dtype="float64") if score_ser is not None else None
    )
    if p.baseline_column is not None:
        base_preds = cast(pd.Series, ev_df["base"]).astype(str).tolist()
        base_prov = "external_supplied_unverified_lineage"
    else:
        maj = _majority_class_deterministic(y_tr)
        base_preds = [maj] * n_eval
        base_prov = "majority_class_train_only (ties broken by smallest sorted label)"

    model_metrics, undef_m, warn_m = _compute_classification_metrics(
        y_ev, y_pred=y_pred, labels=labels, pos_class=pos_class, pos_scores=pos_scores
    )
    base_metrics, _, _ = _compute_classification_metrics(
        y_ev, y_pred=base_preds, labels=labels, pos_class=pos_class, pos_scores=None
    )

    warnings_list: list[WarningItem] = [
        _NON_CAUSAL_WARNING,
        WarningItem(
            code="EXTERNAL_PREDICTION_LINEAGE_UNVERIFIED",
            message=_EXTERNAL_LINEAGE_NOTE,
            non_dismissible=True,
        ),
        *warn_m,
    ]
    unseen = sorted(set(y_ev) - set(y_tr))
    if unseen:
        warnings_list.append(
            WarningItem(
                code="UNSEEN_EVAL_CLASS",
                message=f"Evaluation partition contains class(es) absent from training: {unseen}.",
                non_dismissible=True,
            )
        )

    acc_m, acc_b = model_metrics["accuracy"], base_metrics["accuracy"]
    f1_m, f1_b = model_metrics["f1_macro"], base_metrics["f1_macro"]
    return {
        "method_name": "Out-of-Sample Classification Evaluation",
        "valid_sample_count": n_eval,
        "values": {
            "n_train": len(y_tr),
            "n_eval": n_eval,
            "train_label": p.train_label,
            "eval_label": p.eval_label,
            "positive_class": pos_class,
            "prediction_provenance": "external_supplied_unverified_lineage",
            "baseline_provenance": base_prov,
            "model_metrics": model_metrics,
            "baseline_metrics": base_metrics,
            "accuracy_vs_baseline": (
                _safe_float(acc_m - acc_b) if (acc_m is not None and acc_b is not None) else None
            ),
            "f1_macro_vs_baseline": (
                _safe_float(f1_m - f1_b) if (f1_m is not None and f1_b is not None) else None
            ),
            "beats_baseline_accuracy": (
                bool(acc_m > acc_b) if (acc_m is not None and acc_b is not None) else None
            ),
            "beats_baseline_f1_macro": (
                bool(f1_m > f1_b) if (f1_m is not None and f1_b is not None) else None
            ),
            "leakage_checks": {
                "duplicate_row_id_checked": p.row_id_column is not None,
                "group_disjointness_checked": p.group_column is not None,
                "strict_chronological_checked": p.time_column is not None,
                "external_predictions_verified_leakage_free": False,
                "note": _EXTERNAL_LINEAGE_NOTE,
            },
        },
        "units": {"accuracy": "ratio", "f1_macro": "ratio", "roc_auc": "ratio"},
        "undefined": undef_m,
        "warnings": warnings_list,
        "checks": _base_checks(n_eval, s_miss, s_inf),
    }


def dispatch_phase65a_ml_tool(tool_id: str, df: pd.DataFrame, params: BaseModel) -> dict[str, Any]:
    """Execute one of the 6 authorized Phase 6.5a scaling/classification tools."""
    if tool_id == "preprocessing:standard_scale":
        p = cast(MlStandardScalingParams, params)
        return _run_training_only_scaler(
            df,
            tool_id=tool_id,
            feature_cols_tuple=p.feature_columns,
            split_column=p.split_column,
            train_label=p.train_label,
            eval_label=p.eval_label,
            row_id_column=p.row_id_column,
            group_column=p.group_column,
            time_column=p.time_column,
        )
    if tool_id == "preprocessing:minmax_scale":
        p = cast(MlScalingParams, params)
        return _run_training_only_scaler(
            df,
            tool_id=tool_id,
            feature_cols_tuple=p.feature_columns,
            split_column=p.split_column,
            train_label=p.train_label,
            eval_label=p.eval_label,
            row_id_column=p.row_id_column,
            group_column=p.group_column,
            time_column=p.time_column,
            feature_range=(p.feature_range_min, p.feature_range_max),
        )
    if tool_id == "ml:logistic_regression":
        p = cast(MlLogisticRegressionParams, params)
        return _run_classifier(
            df,
            tool_id=tool_id,
            target_column=p.target_column,
            feature_columns=p.feature_columns,
            seed=p.seed,
            split_mode=p.split_mode,
            test_fraction=p.test_fraction,
            stratify=p.stratify,
            positive_class=p.positive_class,
            time_column=p.time_column,
            group_column=p.group_column,
            row_id_column=p.row_id_column,
            hyperparams={"max_iter": p.max_iter, "c_regularization": p.c_regularization},
        )
    if tool_id == "ml:decision_tree":
        p = cast(MlDecisionTreeParams, params)
        return _run_classifier(
            df,
            tool_id=tool_id,
            target_column=p.target_column,
            feature_columns=p.feature_columns,
            seed=p.seed,
            split_mode=p.split_mode,
            test_fraction=p.test_fraction,
            stratify=p.stratify,
            positive_class=p.positive_class,
            time_column=p.time_column,
            group_column=p.group_column,
            row_id_column=p.row_id_column,
            hyperparams={
                "max_depth": p.max_depth,
                "min_samples_leaf": p.min_samples_leaf,
            },
        )
    if tool_id == "ml:random_forest":
        p = cast(MlRandomForestParams, params)
        return _run_classifier(
            df,
            tool_id=tool_id,
            target_column=p.target_column,
            feature_columns=p.feature_columns,
            seed=p.seed,
            split_mode=p.split_mode,
            test_fraction=p.test_fraction,
            stratify=p.stratify,
            positive_class=p.positive_class,
            time_column=p.time_column,
            group_column=p.group_column,
            row_id_column=p.row_id_column,
            hyperparams={
                "n_estimators": p.n_estimators,
                "max_depth": p.max_depth,
                "min_samples_leaf": p.min_samples_leaf,
            },
        )
    if tool_id == "ml:classification_evaluation":
        return _compute_classification_evaluation(
            df, cast(MlClassificationEvaluationParams, params)
        )
    raise ValidationAppError(
        f"Tool '{tool_id}' is not implemented in Phase 6.5a ML/scaling tools.",
        code="TOOL_NOT_AVAILABLE",
    )
