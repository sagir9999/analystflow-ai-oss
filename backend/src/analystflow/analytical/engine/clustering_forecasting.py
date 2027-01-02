"""Deterministic Phase 6.5b Clustering & Forecasting (final 5 Conditional V1 tools).

Manual-only tools powered strictly by existing locked dependencies
(NumPy 2.5.5, SciPy 1.18.1, Pandas 3.1.2, scikit-learn 1.10.0, threadpoolctl 3.8.0):
- ml:kmeans
- ml:clustering_evaluation
- ml:forecast_naive
- ml:forecast_moving_average
- ml:forecast_evaluation

Security, governance & numerical invariants:
- Single-threaded execution enforced (`threadpoolctl.threadpool_limits(limits=1)`).
- ZERO pickle, cloudpickle, or joblib model serialization — bounded JSON summaries only.
- Bounded rows (<= 50,000), features (<= 50), clusters (2..12), iterations, restarts.
- Clustering: mandatory deterministic seed, explicit scaling (`standard`/`minmax`/`none`),
  strict exclusion of cluster/row_id/exclude_columns from features, deterministic silhouette
  subsampling disclosure, arbitrary-label (non-ranking) warning, safe degenerate handling.
- Forecasting: unique timestamps, strict chronological split (`max(train_time) < min(eval_time)`),
  explicit frequency & seasonal-period validation, explicit `fixed_origin` (recursive, never
  touches future actuals) vs `rolling` (1-step-ahead using strictly prior observed actuals),
  transparent MAE/MSE/RMSE/bias/MAPE/sMAPE/MASE with training-only MASE denominator,
  identical evaluation rows for model and baseline comparison.
"""

from __future__ import annotations

import math
import warnings
from typing import Any, cast

import numpy as np
import pandas as pd
from pydantic import BaseModel
from sklearn.cluster import KMeans  # type: ignore[import-untyped]
from sklearn.exceptions import ConvergenceWarning  # type: ignore[import-untyped]
from sklearn.metrics import (  # type: ignore[import-untyped]
    calinski_harabasz_score,
    davies_bouldin_score,
    silhouette_score,
)
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from analystflow.analytical.contracts import (
    UndefinedMetricExplanation,
    WarningItem,
)
from analystflow.analytical.engine.ml_scaling_models import (
    _base_checks,
    _blocked_output,
    _check_row_limit,
    _validate_feature_list,
)
from analystflow.analytical.engine.parameters import (
    MlClusteringEvaluationParams,
    MlForecastEvaluationParams,
    MlForecastMovingAverageParams,
    MlForecastNaiveParams,
    MlKmeansParams,
)
from analystflow.analytical.engine.regression_models import (
    _check_duplicate_row_ids,
    _check_strict_chronological,
    _extract_numeric,
    _require_col,
    _safe_float,
)
from analystflow.core.errors import ValidationAppError

_CLUSTER_LABEL_WARNING = WarningItem(
    code="CLUSTER_LABELS_ARBITRARY",
    message=(
        "Cluster labels (0..k-1) are arbitrary nominal identifiers, NOT ordinal rankings or "
        "value tiers. Interpret clusters through feature profiles and domain review."
    ),
    non_dismissible=True,
)
_EXTERNAL_LINEAGE_NOTE = (
    "Split and timestamp checks alone do not verify that externally supplied assignments, "
    "forecasts, or baselines are free from upstream preprocessing or future-data leakage."
)
_NON_CAUSAL_FORECAST_WARNING = WarningItem(
    code="CORRELATION_NOT_CAUSATION",
    message=(
        "Time-series forecasts extrapolate historical patterns under stationarity assumptions; "
        "they do not establish causal drivers or guarantee future outcomes."
    ),
    non_dismissible=True,
)

# Canonical frequency alias mapping to pandas offset strings (pandas 3.x safe).
_FREQ_ALIASES: dict[str, str] = {
    "D": "D",
    "W": "W",
    "MS": "MS",
    "M": "ME",
    "ME": "ME",
    "QS": "QS",
    "Q": "QE",
    "QE": "QE",
    "YS": "YS",
    "Y": "YE",
    "YE": "YE",
    "H": "h",
    "h": "h",
}


# ---------------------------------------------------------------------------
# 1. Shared Clustering Helpers
# ---------------------------------------------------------------------------


def _scale_matrix(
    x_raw: np.ndarray[Any, Any],
    feats: list[str],
    *,
    mode: str,
) -> tuple[np.ndarray[Any, Any], list[str], list[dict[str, Any]], list[str]]:
    """Scale features strictly within the evaluated matrix, skipping constant columns."""
    kept_cols: list[np.ndarray[Any, Any]] = []
    kept_names: list[str] = []
    constant_skipped: list[str] = []
    scaling_params: list[dict[str, Any]] = []

    for j, name in enumerate(feats):
        col = x_raw[:, j]
        if mode == "standard":
            mu = float(np.mean(col))
            sd = float(np.std(col, ddof=0))
            if sd == 0.0:
                constant_skipped.append(name)
                scaling_params.append(
                    {
                        "feature": name,
                        "status": "constant_skipped",
                        "mean": _safe_float(mu),
                        "std": 0.0,
                    }
                )
                continue
            kept_cols.append((col - mu) / sd)
            kept_names.append(name)
            scaling_params.append(
                {
                    "feature": name,
                    "status": "standard_scaled_ddof0",
                    "mean": _safe_float(mu),
                    "std": _safe_float(sd),
                }
            )
        elif mode == "minmax":
            lo = float(np.min(col))
            hi = float(np.max(col))
            span = hi - lo
            if span == 0.0:
                constant_skipped.append(name)
                scaling_params.append(
                    {
                        "feature": name,
                        "status": "constant_skipped",
                        "min": _safe_float(lo),
                        "max": _safe_float(hi),
                    }
                )
                continue
            kept_cols.append((col - lo) / span)
            kept_names.append(name)
            scaling_params.append(
                {
                    "feature": name,
                    "status": "minmax_scaled_0_1",
                    "min": _safe_float(lo),
                    "max": _safe_float(hi),
                }
            )
        else:
            sd = float(np.std(col, ddof=0))
            if sd == 0.0:
                constant_skipped.append(name)
                scaling_params.append({"feature": name, "status": "constant_skipped", "std": 0.0})
                continue
            kept_cols.append(col)
            kept_names.append(name)
            scaling_params.append({"feature": name, "status": "unscaled"})

    if not kept_cols:
        return np.empty((x_raw.shape[0], 0), dtype="float64"), [], scaling_params, constant_skipped
    return np.column_stack(kept_cols), kept_names, scaling_params, constant_skipped


def _compute_clustering_metrics(
    x_mat: np.ndarray[Any, Any],
    labels: list[str],
    *,
    seed: int,
    silhouette_sample_size: int,
    centers_by_label: dict[str, np.ndarray[Any, Any]] | None = None,
) -> tuple[dict[str, Any], list[UndefinedMetricExplanation], list[WarningItem]]:
    n_samples = int(x_mat.shape[0])
    counts: dict[str, int] = {}
    for lbl in labels:
        counts[lbl] = counts.get(lbl, 0) + 1
    unique_labels = sorted(counts.keys())
    n_clusters = len(unique_labels)

    distribution = [
        {
            "cluster_label": lbl,
            "count": counts[lbl],
            "proportion": _safe_float(counts[lbl] / float(n_samples)),
        }
        for lbl in unique_labels
    ]

    # Empirical inertia (within-cluster SSE)
    inertia = 0.0
    lbl_arr = np.asarray(labels, dtype=object)
    for lbl in unique_labels:
        pts = x_mat[lbl_arr == lbl]
        center = (
            centers_by_label[lbl]
            if (centers_by_label is not None and lbl in centers_by_label)
            else np.mean(pts, axis=0)
        )
        diffs = pts - center
        inertia += float(np.sum(diffs * diffs))

    undef: list[UndefinedMetricExplanation] = []
    warns: list[WarningItem] = []

    sil: float | None = None
    db_index: float | None = None
    ch_index: float | None = None
    sil_subsampled = False
    sil_n_used: int | None = None

    if n_clusters < 2:
        msg = "Clustering validity indices require at least 2 distinct non-empty clusters."
        for mname in ("silhouette_score", "davies_bouldin_score", "calinski_harabasz_score"):
            undef.append(UndefinedMetricExplanation(metric_name=mname, reason=msg))
    elif n_clusters >= n_samples:
        msg = "Clustering validity indices require strictly fewer clusters than observations."
        for mname in ("silhouette_score", "davies_bouldin_score", "calinski_harabasz_score"):
            undef.append(UndefinedMetricExplanation(metric_name=mname, reason=msg))
    else:
        with threadpool_limits(limits=1):
            if n_samples > silhouette_sample_size:
                rng = np.random.default_rng(seed)
                idx = np.sort(rng.choice(n_samples, size=silhouette_sample_size, replace=False))
                sub_x = x_mat[idx]
                sub_labels = [labels[int(i)] for i in idx]
                sil_subsampled = True
                sil_n_used = silhouette_sample_size
                if len(set(sub_labels)) >= 2:
                    sil = _safe_float(silhouette_score(sub_x, sub_labels))
                    warns.append(
                        WarningItem(
                            code="SILHOUETTE_SUBSAMPLED",
                            message=(
                                f"Silhouette score computed on a deterministic subsample of "
                                f"{silhouette_sample_size} of {n_samples} rows (seed={seed})."
                            ),
                            non_dismissible=True,
                        )
                    )
                else:
                    undef.append(
                        UndefinedMetricExplanation(
                            metric_name="silhouette_score",
                            reason=(
                                "Deterministic silhouette subsample contained fewer than "
                                "2 clusters."
                            ),
                        )
                    )
            else:
                sil_n_used = n_samples
                sil = _safe_float(silhouette_score(x_mat, labels))

            db_index = _safe_float(davies_bouldin_score(x_mat, labels))
            ch_index = _safe_float(calinski_harabasz_score(x_mat, labels))

    return (
        {
            "n_samples": n_samples,
            "n_clusters_observed": n_clusters,
            "inertia": _safe_float(inertia),
            "silhouette_score": sil,
            "silhouette_subsampled": sil_subsampled,
            "silhouette_sample_size_used": sil_n_used,
            "davies_bouldin_score": db_index,
            "calinski_harabasz_score": ch_index,
            "cluster_distribution": distribution,
        },
        undef,
        warns,
    )


def _compute_kmeans(df: pd.DataFrame, p: MlKmeansParams) -> dict[str, Any]:
    _check_row_limit(df)
    _check_duplicate_row_ids(df, p.row_id_column)
    forbidden: dict[str, str | None] = {"row_id_column": p.row_id_column}
    for i, ex in enumerate(p.exclude_columns):
        forbidden[f"exclude_columns[{i}]"] = ex
    feats = _validate_feature_list(p.feature_columns, forbidden=forbidden)

    miss_max = 0
    inf_max = 0
    num_cols: dict[str, pd.Series] = {}
    for fc in feats:
        s, m, inf_n = _extract_numeric(df, fc)
        num_cols[fc] = s
        miss_max = max(miss_max, m)
        inf_max = max(inf_max, inf_n)

    clean_df = pd.DataFrame(num_cols, index=df.index).dropna()
    n_rows = int(clean_df.shape[0])
    if n_rows < p.n_clusters:
        return _blocked_output(
            method_name="K-Means Clustering (Bounded, Seeded, Single-Threaded)",
            valid_n=n_rows,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=(
                f"K-means requires at least n_clusters={p.n_clusters} complete rows (got {n_rows})."
            ),
            metric_name="kmeans",
            values={"n_clusters_requested": p.n_clusters, "n_rows": n_rows, "seed": p.seed},
        )

    x_raw = clean_df[feats].to_numpy(dtype="float64")
    x_mat, kept_names, scaling_params, constant_skipped = _scale_matrix(
        x_raw, feats, mode=p.scale_features
    )
    if x_mat.shape[1] == 0:
        return _blocked_output(
            method_name="K-Means Clustering (Bounded, Seeded, Single-Threaded)",
            valid_n=n_rows,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="DEGENERATE_FEATURES",
            message="All requested features are constant; K-means clustering cannot proceed.",
            metric_name="kmeans",
            values={
                "n_clusters_requested": p.n_clusters,
                "constant_features_skipped": constant_skipped,
                "seed": p.seed,
            },
        )

    n_distinct = int(np.unique(x_mat, axis=0).shape[0])
    if n_distinct < p.n_clusters:
        return _blocked_output(
            method_name="K-Means Clustering (Bounded, Seeded, Single-Threaded)",
            valid_n=n_rows,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="INSUFFICIENT_DISTINCT_POINTS",
            message=(
                f"Dataset contains only {n_distinct} distinct feature point(s) for "
                f"n_clusters={p.n_clusters}."
            ),
            metric_name="kmeans",
            values={
                "n_clusters_requested": p.n_clusters,
                "n_distinct_points": n_distinct,
                "seed": p.seed,
            },
        )

    converged = True
    conv_msg: str | None = None
    with threadpool_limits(limits=1), warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        km = KMeans(
            n_clusters=p.n_clusters,
            init="k-means++",
            n_init=cast(Any, p.n_init),
            max_iter=p.max_iter,
            random_state=p.seed,
        )
        raw_labels = km.fit_predict(x_mat)
        for w in caught:
            if issubclass(w.category, ConvergenceWarning):
                converged = False
                conv_msg = str(w.message)
        n_iter_used = int(km.n_iter_)
        centers_arr = np.asarray(km.cluster_centers_, dtype="float64")
        sklearn_inertia = _safe_float(km.inertia_)

    labels = [str(int(c)) for c in raw_labels.tolist()]
    centers_map = {str(idx): centers_arr[idx] for idx in range(centers_arr.shape[0])}
    metrics, undef, warn_m = _compute_clustering_metrics(
        x_mat,
        labels,
        seed=p.seed,
        silhouette_sample_size=p.silhouette_sample_size,
        centers_by_label=centers_map,
    )
    metrics["inertia"] = sklearn_inertia

    warns: list[WarningItem] = [_CLUSTER_LABEL_WARNING, *warn_m]
    if p.scale_features == "none":
        warns.append(
            WarningItem(
                code="UNSCALED_CLUSTERING_WARNING",
                message=(
                    "K-means executed without feature scaling; large-magnitude features may "
                    "dominate Euclidean distances."
                ),
                non_dismissible=True,
            )
        )
    if constant_skipped:
        warns.append(
            WarningItem(
                code="CONSTANT_FEATURE_SKIPPED",
                message=f"Constant feature(s) skipped safely: {constant_skipped}.",
                non_dismissible=True,
            )
        )
    if metrics["n_clusters_observed"] < p.n_clusters:
        warns.append(
            WarningItem(
                code="DEGENERATE_CLUSTERS",
                message=(
                    f"Requested {p.n_clusters} clusters, but only "
                    f"{metrics['n_clusters_observed']} non-empty cluster(s) formed."
                ),
                non_dismissible=True,
            )
        )
    if not converged:
        warns.append(
            WarningItem(
                code="CONVERGENCE_WARNING",
                message=f"K-means emitted convergence warning: {conv_msg}",
                non_dismissible=True,
            )
        )

    centers_out = [
        {
            "cluster_label": str(idx),
            "center": {name: _safe_float(centers_arr[idx, j]) for j, name in enumerate(kept_names)},
        }
        for idx in range(centers_arr.shape[0])
        if str(idx) in set(labels)
    ]

    return {
        "method_name": "K-Means Clustering (Bounded, Seeded, Single-Threaded)",
        "valid_sample_count": n_rows,
        "values": {
            "serialization_disabled": True,
            "threads_limited_to": 1,
            "seed": p.seed,
            "n_clusters_requested": p.n_clusters,
            "scale_features": p.scale_features,
            "max_iter": p.max_iter,
            "n_init": p.n_init,
            "n_iter_used": n_iter_used,
            "converged": converged,
            "features_used": kept_names,
            "constant_features_skipped": constant_skipped,
            "scaling_parameters": scaling_params,
            "labels_are_arbitrary_nominal": True,
            "cluster_centers_in_clustering_space": centers_out,
            **metrics,
        },
        "units": {},
        "undefined": undef,
        "warnings": warns,
        "checks": _base_checks(n_rows, miss_max, inf_max),
    }


def _compute_clustering_evaluation(
    df: pd.DataFrame, p: MlClusteringEvaluationParams
) -> dict[str, Any]:
    _check_row_limit(df)
    _require_col(df, p.cluster_column)
    _check_duplicate_row_ids(df, p.row_id_column)
    forbidden: dict[str, str | None] = {
        "cluster_column": p.cluster_column,
        "row_id_column": p.row_id_column,
    }
    for i, ex in enumerate(p.exclude_columns):
        forbidden[f"exclude_columns[{i}]"] = ex
    feats = _validate_feature_list(p.feature_columns, forbidden=forbidden)

    miss_max = int(cast(pd.Series, df[p.cluster_column]).isna().sum())
    inf_max = 0
    num_cols: dict[str, pd.Series] = {}
    for fc in feats:
        s, m, inf_n = _extract_numeric(df, fc)
        num_cols[fc] = s
        miss_max = max(miss_max, m)
        inf_max = max(inf_max, inf_n)

    full = pd.DataFrame(num_cols, index=df.index)
    full["_lbl"] = cast(pd.Series, df[p.cluster_column])
    clean_df = full.dropna()
    n_rows = int(clean_df.shape[0])
    if n_rows < 2:
        return _blocked_output(
            method_name="Clustering Validity Evaluation",
            valid_n=n_rows,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="INSUFFICIENT_SAMPLE_SIZE",
            message=f"Clustering evaluation requires at least 2 complete rows (got {n_rows}).",
            metric_name="clustering_evaluation",
            values={"n_samples": n_rows},
        )

    labels = cast(pd.Series, clean_df["_lbl"]).astype(str).tolist()
    x_raw = clean_df[feats].to_numpy(dtype="float64")
    x_mat, kept_names, scaling_params, constant_skipped = _scale_matrix(
        x_raw, feats, mode=p.scale_features
    )
    if x_mat.shape[1] == 0:
        return _blocked_output(
            method_name="Clustering Validity Evaluation",
            valid_n=n_rows,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="DEGENERATE_FEATURES",
            message="All requested features are constant; validity metrics are undefined.",
            metric_name="clustering_evaluation",
            values={"n_samples": n_rows, "constant_features_skipped": constant_skipped},
        )

    n_unique_lbl = len(set(labels))
    if n_unique_lbl < 2:
        return _blocked_output(
            method_name="Clustering Validity Evaluation",
            valid_n=n_rows,
            missing_n=miss_max,
            non_finite_n=inf_max,
            check_code="SINGLE_CLUSTER_UNDEFINED",
            message="Cluster assignment contains fewer than 2 distinct clusters.",
            metric_name="silhouette_score",
            values={
                "n_samples": n_rows,
                "n_clusters_observed": n_unique_lbl,
                "silhouette_score": None,
                "davies_bouldin_score": None,
                "calinski_harabasz_score": None,
                "labels_are_arbitrary_nominal": True,
                "cluster_distribution": [
                    {"cluster_label": labels[0], "count": n_rows, "proportion": 1.0}
                ],
            },
            warnings_list=[_CLUSTER_LABEL_WARNING],
        )

    metrics, undef, warn_m = _compute_clustering_metrics(
        x_mat, labels, seed=p.seed, silhouette_sample_size=p.silhouette_sample_size
    )
    warns: list[WarningItem] = [
        _CLUSTER_LABEL_WARNING,
        WarningItem(
            code="EXTERNAL_ASSIGNMENT_LINEAGE_UNVERIFIED",
            message=_EXTERNAL_LINEAGE_NOTE,
            non_dismissible=True,
        ),
        *warn_m,
    ]
    if p.scale_features == "none":
        warns.append(
            WarningItem(
                code="UNSCALED_CLUSTERING_WARNING",
                message=(
                    "Clustering evaluation computed on unscaled features; large-magnitude "
                    "features may dominate distance-based validity indices."
                ),
                non_dismissible=True,
            )
        )
    if constant_skipped:
        warns.append(
            WarningItem(
                code="CONSTANT_FEATURE_SKIPPED",
                message=f"Constant feature(s) skipped safely: {constant_skipped}.",
                non_dismissible=True,
            )
        )

    return {
        "method_name": "Clustering Validity Evaluation",
        "valid_sample_count": n_rows,
        "values": {
            "serialization_disabled": True,
            "threads_limited_to": 1,
            "seed": p.seed,
            "scale_features": p.scale_features,
            "features_used": kept_names,
            "constant_features_skipped": constant_skipped,
            "scaling_parameters": scaling_params,
            "labels_are_arbitrary_nominal": True,
            "external_assignments_provenance": "external_supplied_unverified_lineage",
            **metrics,
        },
        "units": {},
        "undefined": undef,
        "warnings": warns,
        "checks": _base_checks(n_rows, miss_max, inf_max),
    }


# ---------------------------------------------------------------------------
# 2. Shared Time-Series & Forecasting Helpers
# ---------------------------------------------------------------------------


def _parse_and_validate_timestamps(
    raw_series: pd.Series,
    time_column: str,
    *,
    expected_frequency: str | None,
) -> tuple[pd.Series, str, list[WarningItem]]:
    """Parse timestamps cleanly, enforce uniqueness, and check frequency/spacing."""
    if bool(raw_series.isna().any()):
        raise ValidationAppError(
            f"time_column '{time_column}' contains missing timestamps.",
            code="MISSING_TIMESTAMP",
        )
    warns: list[WarningItem] = []
    if pd.api.types.is_numeric_dtype(raw_series):
        arr = raw_series.to_numpy(dtype="float64")
        if not bool(np.all(np.isfinite(arr))):
            raise ValidationAppError(
                f"time_column '{time_column}' contains non-finite numeric timestamps.",
                code="INVALID_TIMESTAMP",
            )
        if len(set(arr.tolist())) != len(arr):
            raise ValidationAppError(
                f"time_column '{time_column}' contains duplicate timestamps.",
                code="DUPLICATE_TIMESTAMPS",
            )
        sorted_arr = np.sort(arr)
        diffs = np.diff(sorted_arr)
        if diffs.size > 0 and expected_frequency is not None:
            try:
                exp_step = float(expected_frequency)
            except ValueError as exc:
                raise ValidationAppError(
                    f"Numeric time_column requires a numeric expected_frequency (got "
                    f"{expected_frequency!r}).",
                    code="FREQUENCY_MISMATCH",
                ) from exc
            if not bool(np.allclose(diffs, exp_step, rtol=1e-9, atol=1e-9)):
                raise ValidationAppError(
                    f"Numeric time_column spacing does not match expected_frequency={exp_step}.",
                    code="FREQUENCY_MISMATCH",
                )
        elif diffs.size > 1 and not bool(np.allclose(diffs, diffs[0], rtol=1e-9, atol=1e-9)):
            warns.append(
                WarningItem(
                    code="IRREGULAR_TIME_SPACING",
                    message=(
                        f"Numeric timestamps in '{time_column}' are irregularly spaced; "
                        "lag-based forecasts treat consecutive rows as adjacent steps."
                    ),
                    non_dismissible=True,
                )
            )
        return raw_series.astype("float64"), "numeric", warns

    # Datetime parsing (handles datetime64 and ISO date/timestamp strings)
    parsed = pd.to_datetime(raw_series, errors="coerce", utc=False)
    if bool(parsed.isna().any()):
        raise ValidationAppError(
            f"time_column '{time_column}' contains unparseable timestamps.",
            code="INVALID_TIMESTAMP",
        )
    if bool(parsed.duplicated().any()):
        raise ValidationAppError(
            f"time_column '{time_column}' contains duplicate timestamps.",
            code="DUPLICATE_TIMESTAMPS",
        )
    idx = pd.DatetimeIndex(sorted(parsed.tolist()))
    if expected_frequency is not None:
        canonical = _FREQ_ALIASES.get(expected_frequency)
        if canonical is None:
            raise ValidationAppError(
                f"Unsupported expected_frequency={expected_frequency!r}. Supported: "
                f"{sorted(_FREQ_ALIASES.keys())}.",
                code="INVALID_TOOL_PARAMETERS",
            )
        expected_idx = pd.date_range(start=idx[0], periods=len(idx), freq=canonical)
        if not idx.equals(expected_idx):
            raise ValidationAppError(
                f"Timestamps in '{time_column}' do not match strict expected_frequency="
                f"{expected_frequency!r} (gaps or misaligned dates detected).",
                code="FREQUENCY_MISMATCH",
            )
    elif len(idx) >= 3:
        with pd.option_context("future.infer_freq_returns_offset", True):
            inferred = pd.infer_freq(idx)
        if inferred is None:
            warns.append(
                WarningItem(
                    code="IRREGULAR_TIME_SPACING",
                    message=(
                        f"Timestamps in '{time_column}' have no uniform calendar frequency; "
                        "lag-based forecasts treat consecutive rows as adjacent steps."
                    ),
                    non_dismissible=True,
                )
            )
    return parsed, "datetime", warns


def _format_time_key(val: Any, kind: str) -> str | float:
    if kind == "numeric":
        return float(val)
    return pd.Timestamp(val).isoformat()


def _compute_forecast_metrics(
    y_true: np.ndarray[Any, Any],
    y_pred: np.ndarray[Any, Any],
    *,
    y_train: np.ndarray[Any, Any],
    seasonal_period: int,
    include_mape: bool,
) -> tuple[dict[str, Any], list[UndefinedMetricExplanation], list[WarningItem]]:
    undef: list[UndefinedMetricExplanation] = []
    warns: list[WarningItem] = []

    err = y_pred - y_true  # Explicit sign convention: forecast - actual
    abs_err = np.abs(err)
    mae = float(np.mean(abs_err))
    mse = float(np.mean(err * err))
    rmse = math.sqrt(mse)
    bias = float(np.mean(err))

    mape: float | None = None
    mape_zero_excluded = 0
    if include_mape:
        nonzero = y_true != 0.0
        mape_zero_excluded = int(np.sum(~nonzero))
        if mape_zero_excluded > 0:
            warns.append(
                WarningItem(
                    code="MAPE_ZERO_ACTUAL_EXCLUDED",
                    message=(
                        f"Excluded {mape_zero_excluded} zero-actual observation(s) from MAPE."
                    ),
                    non_dismissible=True,
                )
            )
        if bool(np.any(nonzero)):
            mape = _safe_float(100.0 * float(np.mean(abs_err[nonzero] / np.abs(y_true[nonzero]))))
        else:
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="mape",
                    reason="All evaluation actual values are zero; MAPE is undefined.",
                )
            )

    # sMAPE (standard symmetric 0%-200% definition)
    denom_s = np.abs(y_true) + np.abs(y_pred)
    nonzero_s = denom_s != 0.0
    smape_zero_excluded = int(np.sum(~nonzero_s))
    smape: float | None = None
    if bool(np.any(nonzero_s)):
        smape = _safe_float(100.0 * float(np.mean(2.0 * abs_err[nonzero_s] / denom_s[nonzero_s])))
    else:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="smape",
                reason="All |actual| + |forecast| denominators are zero; sMAPE is undefined.",
            )
        )

    # MASE denominator STRICTLY from training partition ONLY
    mase_denom: float | None = None
    mase: float | None = None
    if y_train.size <= seasonal_period:
        undef.append(
            UndefinedMetricExplanation(
                metric_name="mase",
                reason=(
                    f"Training length ({y_train.size}) must exceed seasonal_period="
                    f"{seasonal_period} to compute training-only MASE denominator."
                ),
            )
        )
    else:
        train_diffs = np.abs(y_train[seasonal_period:] - y_train[:-seasonal_period])
        scale = float(np.mean(train_diffs))
        mase_denom = _safe_float(scale)
        if scale == 0.0:
            undef.append(
                UndefinedMetricExplanation(
                    metric_name="mase",
                    reason=(
                        "Training-only seasonal naive MAE denominator is zero (constant series)."
                    ),
                )
            )
        else:
            mase = _safe_float(mae / scale)

    return (
        {
            "n": int(y_true.size),
            "mae": _safe_float(mae),
            "mse": _safe_float(mse),
            "rmse": _safe_float(rmse),
            "bias": _safe_float(bias),
            "bias_convention": "forecast_minus_actual",
            "mape": mape,
            "mape_zero_actual_excluded_count": mape_zero_excluded if include_mape else None,
            "smape": smape,
            "smape_convention": "200_pct_symmetric",
            "smape_zero_denom_excluded_count": smape_zero_excluded,
            "mase": mase,
            "mase_denominator_train_only": mase_denom,
            "mase_seasonal_period": seasonal_period,
        },
        undef,
        warns,
    )


def _forecast_naive_preds(
    y_train: np.ndarray[Any, Any],
    *,
    horizon: int,
    seasonal_period: int,
    forecast_mode: str,
    y_eval_for_rolling_only: np.ndarray[Any, Any] | None,
) -> np.ndarray[Any, Any]:
    """Generate naive / seasonal-naive forecasts with strict anti-leakage ordering."""
    if forecast_mode == "fixed_origin":
        # NEVER accesses y_eval!
        tail = y_train[-seasonal_period:]
        return np.array([float(tail[h % seasonal_period]) for h in range(horizon)], dtype="float64")

    # Rolling 1-step-ahead: step h uses ONLY history[:n_train + h] (never y_eval[h]!).
    if y_eval_for_rolling_only is None:
        raise ValidationAppError("Rolling forecast mode requires evaluation actuals.")
    history = y_train.tolist()
    preds: list[float] = []
    for h in range(horizon):
        preds.append(float(history[-seasonal_period]))
        history.append(float(y_eval_for_rolling_only[h]))
    return np.asarray(preds, dtype="float64")


def _forecast_ma_preds(
    y_train: np.ndarray[Any, Any],
    *,
    window: int,
    horizon: int,
    forecast_mode: str,
    y_eval_for_rolling_only: np.ndarray[Any, Any] | None,
) -> np.ndarray[Any, Any]:
    """Generate moving-average forecasts (fixed-origin recursive vs rolling observed)."""
    history = y_train[-window:].astype("float64").tolist()
    preds: list[float] = []
    if forecast_mode == "fixed_origin":
        # Recursive: append predicted y_hat[h] ONLY — never accesses y_eval!
        for _ in range(horizon):
            yhat = float(np.mean(history[-window:]))
            preds.append(yhat)
            history.append(yhat)
        return np.asarray(preds, dtype="float64")

    # Rolling 1-step-ahead: append observed y_eval[h] ONLY AFTER predicting step h!
    if y_eval_for_rolling_only is None:
        raise ValidationAppError("Rolling forecast mode requires evaluation actuals.")
    for h in range(horizon):
        yhat = float(np.mean(history[-window:]))
        preds.append(yhat)
        history.append(float(y_eval_for_rolling_only[h]))
    return np.asarray(preds, dtype="float64")


def _prepare_single_series(
    df: pd.DataFrame,
    *,
    time_column: str,
    value_column: str,
    expected_frequency: str | None,
    horizon: int,
    min_train_len: int,
) -> tuple[pd.Series, str, np.ndarray[Any, Any], np.ndarray[Any, Any], list[WarningItem]]:
    _check_row_limit(df)
    _require_col(df, time_column)
    parsed_t, t_kind, t_warns = _parse_and_validate_timestamps(
        cast(pd.Series, df[time_column]),
        time_column,
        expected_frequency=expected_frequency,
    )
    y_ser, miss_n, inf_n = _extract_numeric(df, value_column)
    if miss_n > 0 or inf_n > 0:
        raise ValidationAppError(
            f"value_column '{value_column}' contains {miss_n} missing and {inf_n} non-finite "
            "value(s); forecasting forbids silently collapsing time gaps.",
            code="MISSING_TIME_SERIES_VALUES",
        )
    ordered = pd.DataFrame({"_t": parsed_t, "_y": y_ser}).sort_values("_t", kind="mergesort")
    n_total = int(ordered.shape[0])
    if n_total < min_train_len + horizon:
        raise ValidationAppError(
            f"Series length ({n_total}) is insufficient for min_train={min_train_len} and "
            f"horizon={horizon}.",
            code="INSUFFICIENT_SAMPLE_SIZE",
        )
    t_ord = cast(pd.Series, ordered["_t"])
    y_ord = cast(pd.Series, ordered["_y"]).to_numpy(dtype="float64")
    cut = n_total - horizon
    _check_strict_chronological(
        cast(pd.Series, t_ord.iloc[:cut]), cast(pd.Series, t_ord.iloc[cut:]), time_column
    )
    return t_ord, t_kind, y_ord[:cut], y_ord[cut:], t_warns


def _compute_forecast_naive(df: pd.DataFrame, p: MlForecastNaiveParams) -> dict[str, Any]:
    min_train = max(p.seasonal_period, 1)
    t_ord, t_kind, y_tr, y_ev, t_warns = _prepare_single_series(
        df,
        time_column=p.time_column,
        value_column=p.value_column,
        expected_frequency=p.expected_frequency,
        horizon=p.horizon,
        min_train_len=min_train,
    )
    preds = _forecast_naive_preds(
        y_tr,
        horizon=p.horizon,
        seasonal_period=p.seasonal_period,
        forecast_mode=p.forecast_mode,
        y_eval_for_rolling_only=(y_ev if p.forecast_mode == "rolling" else None),
    )
    # Baseline: training-only mean (for seasonal naive, lag-1 naive is also clear; mean is always
    # strictly weaker/neutral baseline evaluated on exact same y_ev).
    base_mean = float(np.mean(y_tr))
    base_preds = np.full(p.horizon, base_mean, dtype="float64")

    m_metrics, undef_m, warn_m = _compute_forecast_metrics(
        y_ev, preds, y_train=y_tr, seasonal_period=p.seasonal_period, include_mape=p.include_mape
    )
    b_metrics, _, _ = _compute_forecast_metrics(
        y_ev,
        base_preds,
        y_train=y_tr,
        seasonal_period=p.seasonal_period,
        include_mape=p.include_mape,
    )
    t_ev = t_ord.iloc[y_tr.size :]
    forecast_rows = [
        {
            "timestamp": _format_time_key(t_ev.iloc[i], t_kind),
            "actual": _safe_float(y_ev[i]),
            "forecast": _safe_float(preds[i]),
            "baseline_mean": _safe_float(base_preds[i]),
        }
        for i in range(p.horizon)
    ]

    return {
        "method_name": (
            f"Naive Forecast (seasonal_period={p.seasonal_period}, mode={p.forecast_mode})"
        ),
        "valid_sample_count": int(y_tr.size),
        "values": {
            "serialization_disabled": True,
            "forecast_mode": p.forecast_mode,
            "future_actuals_accessed_during_prediction": p.forecast_mode == "rolling",
            "rolling_uses_strictly_prior_actuals_only": p.forecast_mode == "rolling",
            "seasonal_period": p.seasonal_period,
            "expected_frequency": p.expected_frequency,
            "n_train": int(y_tr.size),
            "horizon": p.horizon,
            "baseline_method": "train_mean",
            "model_metrics": m_metrics,
            "baseline_metrics": b_metrics,
            "beats_baseline_rmse": (
                bool(m_metrics["rmse"] < b_metrics["rmse"])
                if (m_metrics["rmse"] is not None and b_metrics["rmse"] is not None)
                else None
            ),
            "forecasts": forecast_rows,
        },
        "units": {"mape": "percent", "smape": "percent"},
        "undefined": undef_m,
        "warnings": [_NON_CAUSAL_FORECAST_WARNING, *t_warns, *warn_m],
        "checks": _base_checks(int(y_tr.size), 0, 0),
    }


def _compute_forecast_moving_average(
    df: pd.DataFrame, p: MlForecastMovingAverageParams
) -> dict[str, Any]:
    min_train = max(p.window, p.seasonal_period)
    t_ord, t_kind, y_tr, y_ev, t_warns = _prepare_single_series(
        df,
        time_column=p.time_column,
        value_column=p.value_column,
        expected_frequency=p.expected_frequency,
        horizon=p.horizon,
        min_train_len=min_train,
    )
    preds = _forecast_ma_preds(
        y_tr,
        window=p.window,
        horizon=p.horizon,
        forecast_mode=p.forecast_mode,
        y_eval_for_rolling_only=(y_ev if p.forecast_mode == "rolling" else None),
    )
    # Matched naive baseline on identical forecast_mode, seasonal_period, and y_ev rows!
    base_preds = _forecast_naive_preds(
        y_tr,
        horizon=p.horizon,
        seasonal_period=p.seasonal_period,
        forecast_mode=p.forecast_mode,
        y_eval_for_rolling_only=(y_ev if p.forecast_mode == "rolling" else None),
    )

    m_metrics, undef_m, warn_m = _compute_forecast_metrics(
        y_ev, preds, y_train=y_tr, seasonal_period=p.seasonal_period, include_mape=p.include_mape
    )
    b_metrics, _, _ = _compute_forecast_metrics(
        y_ev,
        base_preds,
        y_train=y_tr,
        seasonal_period=p.seasonal_period,
        include_mape=p.include_mape,
    )
    t_ev = t_ord.iloc[y_tr.size :]
    forecast_rows = [
        {
            "timestamp": _format_time_key(t_ev.iloc[i], t_kind),
            "actual": _safe_float(y_ev[i]),
            "forecast": _safe_float(preds[i]),
            "baseline_naive": _safe_float(base_preds[i]),
        }
        for i in range(p.horizon)
    ]

    return {
        "method_name": (f"Moving Average Forecast (window={p.window}, mode={p.forecast_mode})"),
        "valid_sample_count": int(y_tr.size),
        "values": {
            "serialization_disabled": True,
            "forecast_mode": p.forecast_mode,
            "future_actuals_accessed_during_prediction": p.forecast_mode == "rolling",
            "rolling_uses_strictly_prior_actuals_only": p.forecast_mode == "rolling",
            "window": p.window,
            "seasonal_period": p.seasonal_period,
            "expected_frequency": p.expected_frequency,
            "n_train": int(y_tr.size),
            "horizon": p.horizon,
            "baseline_method": (f"naive_seasonal_m{p.seasonal_period}_{p.forecast_mode}"),
            "model_metrics": m_metrics,
            "baseline_metrics": b_metrics,
            "beats_baseline_rmse": (
                bool(m_metrics["rmse"] < b_metrics["rmse"])
                if (m_metrics["rmse"] is not None and b_metrics["rmse"] is not None)
                else None
            ),
            "forecasts": forecast_rows,
        },
        "units": {"mape": "percent", "smape": "percent"},
        "undefined": undef_m,
        "warnings": [_NON_CAUSAL_FORECAST_WARNING, *t_warns, *warn_m],
        "checks": _base_checks(int(y_tr.size), 0, 0),
    }


def _compute_forecast_evaluation(df: pd.DataFrame, p: MlForecastEvaluationParams) -> dict[str, Any]:
    _check_row_limit(df)
    _require_col(df, p.time_column)
    _require_col(df, p.split_column)
    parsed_t, _t_kind, t_warns = _parse_and_validate_timestamps(
        cast(pd.Series, df[p.time_column]),
        p.time_column,
        expected_frequency=p.expected_frequency,
    )

    split_ser = cast(pd.Series, df[p.split_column]).astype(str)
    tr_mask = split_ser == p.train_label
    ev_mask = split_ser == p.eval_label
    if not bool(tr_mask.any()) or not bool(ev_mask.any()):
        raise ValidationAppError(
            f"Both train_label={p.train_label!r} and eval_label={p.eval_label!r} must exist "
            f"in '{p.split_column}'.",
            code="INVALID_EVALUATION_PARTITION",
        )
    _check_strict_chronological(
        cast(pd.Series, parsed_t.loc[tr_mask]),
        cast(pd.Series, parsed_t.loc[ev_mask]),
        p.time_column,
    )

    act_ser, a_miss, a_inf = _extract_numeric(df, p.actual_column)
    pred_ser, p_miss, p_inf = _extract_numeric(df, p.predicted_column)

    tr_df = pd.DataFrame({"_t": parsed_t.loc[tr_mask], "_y": act_ser.loc[tr_mask]}).sort_values(
        "_t", kind="mergesort"
    )
    if bool(tr_df["_y"].isna().any()):
        raise ValidationAppError(
            "Training partition contains missing or non-finite actual values.",
            code="MISSING_TIME_SERIES_VALUES",
        )
    y_tr = cast(pd.Series, tr_df["_y"]).to_numpy(dtype="float64")

    ev_dict: dict[str, Any] = {
        "_t": parsed_t.loc[ev_mask],
        "_y": act_ser.loc[ev_mask],
        "_p": pred_ser.loc[ev_mask],
    }
    if p.baseline_column is not None:
        base_ser, _, _ = _extract_numeric(df, p.baseline_column)
        ev_dict["_b"] = base_ser.loc[ev_mask]
    ev_df = pd.DataFrame(ev_dict).sort_values("_t", kind="mergesort")
    if bool(ev_df.isna().any().any()):
        raise ValidationAppError(
            "Evaluation partition contains missing or non-finite actual/forecast values.",
            code="MISSING_TIME_SERIES_VALUES",
        )

    y_ev = cast(pd.Series, ev_df["_y"]).to_numpy(dtype="float64")
    y_pred = cast(pd.Series, ev_df["_p"]).to_numpy(dtype="float64")
    if p.baseline_column is not None:
        base_preds = cast(pd.Series, ev_df["_b"]).to_numpy(dtype="float64")
        base_prov = "external_supplied_unverified_lineage"
    else:
        base_preds = _forecast_naive_preds(
            y_tr,
            horizon=int(y_ev.size),
            seasonal_period=p.seasonal_period,
            forecast_mode="fixed_origin",
            y_eval_for_rolling_only=None,
        )
        base_prov = f"naive_seasonal_m{p.seasonal_period}_fixed_origin_train_only"

    m_metrics, undef_m, warn_m = _compute_forecast_metrics(
        y_ev, y_pred, y_train=y_tr, seasonal_period=p.seasonal_period, include_mape=p.include_mape
    )
    b_metrics, _, _ = _compute_forecast_metrics(
        y_ev,
        base_preds,
        y_train=y_tr,
        seasonal_period=p.seasonal_period,
        include_mape=p.include_mape,
    )

    warns: list[WarningItem] = [
        _NON_CAUSAL_FORECAST_WARNING,
        WarningItem(
            code="EXTERNAL_PREDICTION_LINEAGE_UNVERIFIED",
            message=_EXTERNAL_LINEAGE_NOTE,
            non_dismissible=True,
        ),
        *t_warns,
        *warn_m,
    ]
    return {
        "method_name": "Chronological Out-of-Sample Forecast Evaluation",
        "valid_sample_count": int(y_ev.size),
        "values": {
            "n_train": int(y_tr.size),
            "n_eval": int(y_ev.size),
            "train_label": p.train_label,
            "eval_label": p.eval_label,
            "seasonal_period": p.seasonal_period,
            "expected_frequency": p.expected_frequency,
            "prediction_provenance": "external_supplied_unverified_lineage",
            "baseline_provenance": base_prov,
            "model_metrics": m_metrics,
            "baseline_metrics": b_metrics,
            "beats_baseline_rmse": (
                bool(m_metrics["rmse"] < b_metrics["rmse"])
                if (m_metrics["rmse"] is not None and b_metrics["rmse"] is not None)
                else None
            ),
            "beats_baseline_mae": (
                bool(m_metrics["mae"] < b_metrics["mae"])
                if (m_metrics["mae"] is not None and b_metrics["mae"] is not None)
                else None
            ),
            "leakage_checks": {
                "unique_timestamps_verified": True,
                "strict_chronological_verified": True,
                "mase_denominator_train_only": True,
                "external_predictions_verified_leakage_free": False,
                "note": _EXTERNAL_LINEAGE_NOTE,
            },
        },
        "units": {"mape": "percent", "smape": "percent"},
        "undefined": undef_m,
        "warnings": warns,
        "checks": _base_checks(int(y_ev.size), max(a_miss, p_miss), max(a_inf, p_inf)),
    }


def dispatch_phase65b_ml_tool(tool_id: str, df: pd.DataFrame, params: BaseModel) -> dict[str, Any]:
    """Execute one of the final 5 authorized Phase 6.5b clustering/forecasting tools."""
    if tool_id == "ml:kmeans":
        return _compute_kmeans(df, cast(MlKmeansParams, params))
    if tool_id == "ml:clustering_evaluation":
        return _compute_clustering_evaluation(df, cast(MlClusteringEvaluationParams, params))
    if tool_id == "ml:forecast_naive":
        return _compute_forecast_naive(df, cast(MlForecastNaiveParams, params))
    if tool_id == "ml:forecast_moving_average":
        return _compute_forecast_moving_average(df, cast(MlForecastMovingAverageParams, params))
    if tool_id == "ml:forecast_evaluation":
        return _compute_forecast_evaluation(df, cast(MlForecastEvaluationParams, params))
    raise ValidationAppError(
        f"Tool '{tool_id}' is not implemented in Phase 6.5b clustering/forecasting tools.",
        code="TOOL_NOT_AVAILABLE",
    )
