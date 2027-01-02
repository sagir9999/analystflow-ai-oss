"""Phase 6.5b tests: final 5 manual-only clustering & forecasting tools.

Covers:
- Exact final registry inventory (MANUAL=56, CORE=24, P62=8, P63=10, P64=3, P65A=6, P65B=5,
  AI_PLAN=24, AUTO=0, DISABLED=0, AI_DISABLED=32).
- All 32 Conditional V1 tools remain AI-blocked; unregistered tools fail closed.
- `ml:kmeans`: deterministic seed repeatability, scaling options & unscaled warning, constant
  feature skipping, degenerate/insufficient-points blocking, deterministic silhouette subsampling
  disclosure, arbitrary-label non-ranking warning, excluded column rejection, single-threaded &
  zero serialization.
- `ml:clustering_evaluation`: exact hand-derived inertia & silhouette (9/11), single-cluster
  blocking, external provenance disclosure, cluster_column excluded from predictors.
- `ml:forecast_naive` & `ml:forecast_moving_average`: independent hand-derived fixed-origin
  recursive vs rolling 1-step-ahead benchmarks, seasonal naive, explicit anti-leakage mutation
  test proving future actuals never affect fixed-origin or earlier rolling steps, unique timestamp
  & frequency validation, missing-value rejection, zero-actual MAPE exclusion, exact sMAPE &
  train-only MASE denominator.
- `ml:forecast_evaluation`: exact metrics, train-only MASE denominator, matched baseline cohort,
  external provenance disclosure, strict chronological tie rejection.
- Live HTTP Gate G1 flow (catalog `56/0/0`, unregistered `404`, `pending_gate`, 64-char SHA).
"""

from __future__ import annotations

import hashlib
import io
import math
import uuid
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from analystflow.ai.gateway import _validate_plan_draft_tools
from analystflow.ai.planning import SafeDatasetSchema, validate_ai_plan_draft
from analystflow.ai.planning_registry import build_ai_planning_registry
from analystflow.ai.schemas.contracts import StructuredPlanDraft, StructuredToolProposal
from analystflow.analytical.contracts import ExecutionStatus, ReleaseScope, ToolLifecycle
from analystflow.analytical.engine import (
    AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    CORE_MVP_ANALYTICAL_TOOL_IDS,
    DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    MANUAL_ENABLED_ANALYTICAL_TOOL_IDS,
    PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS,
    PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS,
    PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS,
    PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS,
    PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS,
    execute_internal_analytical_tool,
    is_core_mvp_analytical_tool,
    is_manual_analytical_tool,
)
from analystflow.analytical.registry import build_default_analytical_registry
from analystflow.core.config import Settings
from analystflow.core.errors import AIOutputValidationError, ValidationAppError
from analystflow.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    upgrade_database,
)
from analystflow.main import create_app
from analystflow.services.identity_bootstrap import provision_development_identity
from analystflow.services.workspace_bootstrap import provision_development_workspace

pytestmark = [pytest.mark.regression]

_TOL = 1e-8
_EXPECTED_PHASE_6_5B = frozenset(
    {
        "ml:kmeans",
        "ml:clustering_evaluation",
        "ml:forecast_naive",
        "ml:forecast_moving_average",
        "ml:forecast_evaluation",
    }
)


def _write_pq(tmp_path: Path, df: pd.DataFrame, name: str = "ml65b.parquet") -> tuple[Path, str]:
    path = tmp_path / name
    con = duckdb.connect(":memory:")
    try:
        con.register("src", df)
        con.execute(f"COPY src TO '{path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    return path, sha


def _assert_close(actual: float | None, expected: float, tol: float = _TOL) -> None:
    assert actual is not None
    assert math.isclose(actual, expected, rel_tol=tol, abs_tol=tol)


# ---------------------------------------------------------------------------
# 1. Exact Final Registry Inventory & AI Isolation
# ---------------------------------------------------------------------------


def test_phase65b_final_inventory_and_all_32_conditional_ai_blocked() -> None:
    assert PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS == _EXPECTED_PHASE_6_5B
    assert len(MANUAL_ENABLED_ANALYTICAL_TOOL_IDS) == 56
    assert len(CORE_MVP_ANALYTICAL_TOOL_IDS) == 24
    assert len(PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS) == 8
    assert len(PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS) == 10
    assert len(PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS) == 3
    assert len(PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS) == 6
    assert len(PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS) == 5
    assert len(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 0
    assert len(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 32

    assert build_default_analytical_registry().list_tools(lifecycle=ToolLifecycle.ENABLED) == ()
    assert build_default_analytical_registry().list_ai_proposable_tools() == ()

    ai_plan_reg = build_ai_planning_registry()
    proposable_ids = {d.tool_id for d in ai_plan_reg.list_ai_proposable_tools()}
    assert proposable_ids == CORE_MVP_ANALYTICAL_TOOL_IDS
    assert proposable_ids.isdisjoint(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS)

    # Every single one of the 32 Conditional V1 tools MUST stay AI-blocked!
    for tool_id in sorted(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS):
        assert is_manual_analytical_tool(tool_id) is True
        assert is_core_mvp_analytical_tool(tool_id) is False
        draft = StructuredPlanDraft(
            summary=f"Unauthorized AI proposal for {tool_id}",
            steps=(
                StructuredToolProposal(
                    step_id="s1",
                    tool_id=tool_id,
                    tool_version="1.0.0",
                    parameters={},
                    depends_on=(),
                    rationale="Must be rejected by AI governance.",
                ),
            ),
        )
        with pytest.raises(AIOutputValidationError):
            _validate_plan_draft_tools(
                draft,
                tool_registry=ai_plan_reg,
                authorized_scopes=frozenset({ReleaseScope.CORE_MVP, ReleaseScope.CONDITIONAL_V1}),
            )
        with pytest.raises(ValidationAppError) as exc_info:
            validate_ai_plan_draft(
                draft=draft,
                safe_schema=SafeDatasetSchema(
                    columns=({"name": "x", "dtype": "DOUBLE"},),
                    column_types={"x": "DOUBLE"},
                    row_count=10,
                    column_count=1,
                    profile_summary=None,
                ),
            )
        assert exc_info.value.code == "TOOL_NOT_AVAILABLE"


def test_unregistered_tools_fail_closed(tmp_path: Path) -> None:
    pq, sha = _write_pq(tmp_path, pd.DataFrame({"x": [1.0, 2.0, 3.0]}))
    for bad_id in ("ml:unregistered_model", "custom:arbitrary_sql", "forecast:arima"):
        assert is_manual_analytical_tool(bad_id) is False
        with pytest.raises(ValidationAppError) as exc_info:
            execute_internal_analytical_tool(
                tool_id=bad_id, parquet_path=pq, parameters={}, expected_sha256=sha
            )
        assert exc_info.value.code == "TOOL_NOT_AVAILABLE"


# ---------------------------------------------------------------------------
# 2. Clustering Benchmarks (`ml:kmeans`, `ml:clustering_evaluation`)
# ---------------------------------------------------------------------------


def test_kmeans_determinism_scaling_subsampling_and_edge_cases(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    c1 = rng.normal(loc=(0.0, 0.0), scale=0.3, size=(40, 2))
    c2 = rng.normal(loc=(10.0, 10.0), scale=0.3, size=(40, 2))
    pts = np.vstack([c1, c2])
    df = pd.DataFrame(
        {
            "rid": [f"r_{i}" for i in range(80)],
            "x": pts[:, 0],
            "y": pts[:, 1],
            "const_col": [5.0] * 80,
            "excluded_col": np.arange(80, dtype="float64"),
        }
    )
    pq, sha = _write_pq(tmp_path, df, "km.parquet")

    params = {
        "feature_columns": ["x", "y", "const_col"],
        "n_clusters": 2,
        "seed": 17,
        "scale_features": "standard",
        "row_id_column": "rid",
        "exclude_columns": ["excluded_col"],
        "silhouette_sample_size": 50,
    }
    r1 = execute_internal_analytical_tool(
        tool_id="ml:kmeans", parquet_path=pq, parameters=params, expected_sha256=sha
    )
    r2 = execute_internal_analytical_tool(
        tool_id="ml:kmeans", parquet_path=pq, parameters=params, expected_sha256=sha
    )
    assert r1.execution_status == ExecutionStatus.SUCCEEDED
    assert r1.governance_status == "pending_gate"
    assert r1.values == r2.values  # Deterministic repeatability (incl. subsampled silhouette!)
    assert r1.values["threads_limited_to"] == 1
    assert r1.values["serialization_disabled"] is True
    assert r1.values["labels_are_arbitrary_nominal"] is True
    assert r1.values["constant_features_skipped"] == ["const_col"]
    assert r1.values["silhouette_subsampled"] is True
    assert r1.values["silhouette_sample_size_used"] == 50
    assert r1.values["silhouette_score"] > 0.9
    assert r1.values["davies_bouldin_score"] < 0.2
    assert r1.values["calinski_harabasz_score"] > 100.0
    assert sum(d["count"] for d in r1.values["cluster_distribution"]) == 80
    warn_codes = {w.code for w in r1.warnings}
    assert "CLUSTER_LABELS_ARBITRARY" in warn_codes
    assert "SILHOUETTE_SUBSAMPLED" in warn_codes
    assert "CONSTANT_FEATURE_SKIPPED" in warn_codes

    # Unscaled emits explicit non-dismissible warning
    r_un = execute_internal_analytical_tool(
        tool_id="ml:kmeans",
        parquet_path=pq,
        parameters={
            "feature_columns": ["x", "y"],
            "n_clusters": 2,
            "seed": 17,
            "scale_features": "none",
        },
        expected_sha256=sha,
    )
    assert any(w.code == "UNSCALED_CLUSTERING_WARNING" for w in r_un.warnings)

    # All-constant features -> blocked
    df_c = pd.DataFrame({"a": [3.0, 3.0, 3.0, 3.0]})
    pq_c, sha_c = _write_pq(tmp_path, df_c, "km_const.parquet")
    bc = execute_internal_analytical_tool(
        tool_id="ml:kmeans",
        parquet_path=pq_c,
        parameters={"feature_columns": ["a"], "n_clusters": 2, "seed": 1},
        expected_sha256=sha_c,
    )
    assert bc.governance_status == "blocked"
    assert any(c.check_code == "DEGENERATE_FEATURES" for c in bc.validation.checks)

    # Fewer distinct points than n_clusters -> blocked
    df_dp = pd.DataFrame({"a": [1.0, 1.0, 2.0, 2.0], "b": [0.0, 0.0, 1.0, 1.0]})
    pq_dp, sha_dp = _write_pq(tmp_path, df_dp, "km_dp.parquet")
    bdp = execute_internal_analytical_tool(
        tool_id="ml:kmeans",
        parquet_path=pq_dp,
        parameters={"feature_columns": ["a", "b"], "n_clusters": 3, "seed": 1},
        expected_sha256=sha_dp,
    )
    assert bdp.governance_status == "blocked"
    assert any(c.check_code == "INSUFFICIENT_DISTINCT_POINTS" for c in bdp.validation.checks)

    # Excluded column listed in feature_columns -> rejected
    with pytest.raises(ValidationAppError) as exc_ex:
        execute_internal_analytical_tool(
            tool_id="ml:kmeans",
            parquet_path=pq,
            parameters={
                "feature_columns": ["x", "excluded_col"],
                "n_clusters": 2,
                "seed": 1,
                "exclude_columns": ["excluded_col"],
            },
            expected_sha256=sha,
        )
    assert exc_ex.value.code == "INVALID_TOOL_PARAMETERS"


def test_clustering_evaluation_exact_hand_answer_and_single_cluster(tmp_path: Path) -> None:
    # 1D unscaled: x=[0, 2, 10, 12], clusters=[A, A, B, B]
    # Centroids: 1 and 11 -> inertia = 1^2 + 1^2 + 1^2 + 1^2 = 4.0
    # Silhouette: x=0,12 -> a=2, b=11 -> s=9/11; x=2,10 -> a=2, b=9 -> s=7/9
    # Mean silhouette = (9/11 + 7/9) / 2 = 79/99
    df = pd.DataFrame({"x": [0.0, 2.0, 10.0, 12.0], "c": ["A", "A", "B", "B"]})
    pq, sha = _write_pq(tmp_path, df, "ce.parquet")
    res = execute_internal_analytical_tool(
        tool_id="ml:clustering_evaluation",
        parquet_path=pq,
        parameters={"feature_columns": ["x"], "cluster_column": "c", "scale_features": "none"},
        expected_sha256=sha,
    )
    assert res.governance_status == "pending_gate"
    _assert_close(res.values["inertia"], 4.0)
    _assert_close(res.values["silhouette_score"], 79.0 / 99.0)
    assert res.values["silhouette_subsampled"] is False
    assert res.values["external_assignments_provenance"] == "external_supplied_unverified_lineage"
    assert any(w.code == "CLUSTER_LABELS_ARBITRARY" for w in res.warnings)
    assert any(w.code == "EXTERNAL_ASSIGNMENT_LINEAGE_UNVERIFIED" for w in res.warnings)

    # Single-cluster assignment -> blocked with null indices
    df_one = pd.DataFrame({"x": [0.0, 2.0, 10.0], "c": ["ONLY", "ONLY", "ONLY"]})
    pq_o, sha_o = _write_pq(tmp_path, df_one, "ce_one.parquet")
    bo = execute_internal_analytical_tool(
        tool_id="ml:clustering_evaluation",
        parquet_path=pq_o,
        parameters={"feature_columns": ["x"], "cluster_column": "c"},
        expected_sha256=sha_o,
    )
    assert bo.governance_status == "blocked"
    assert bo.values["silhouette_score"] is None
    assert bo.values["davies_bouldin_score"] is None
    assert bo.values["calinski_harabasz_score"] is None
    assert any(c.check_code == "SINGLE_CLUSTER_UNDEFINED" for c in bo.validation.checks)

    # cluster_column inside feature_columns -> rejected
    with pytest.raises(ValidationAppError) as exc_c:
        execute_internal_analytical_tool(
            tool_id="ml:clustering_evaluation",
            parquet_path=pq,
            parameters={"feature_columns": ["x", "c"], "cluster_column": "c"},
            expected_sha256=sha,
        )
    assert exc_c.value.code == "INVALID_TOOL_PARAMETERS"


# ---------------------------------------------------------------------------
# 3. Forecasting Benchmarks & Anti-Leakage Verification
# ---------------------------------------------------------------------------


def test_forecast_naive_and_ma_hand_answers_and_anti_leakage(tmp_path: Path) -> None:
    dates = pd.date_range("2026-01-01", periods=7, freq="D").strftime("%Y-%m-%d").tolist()
    df = pd.DataFrame({"dt": dates, "y": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0]})
    pq, sha = _write_pq(tmp_path, df, "fc.parquet")

    # Mutated future eval[-1] MUST NOT leak into fixed_origin or earlier rolling steps!
    df_mut = df.copy()
    df_mut.loc[6, "y"] = 99999.0
    pq_m, sha_m = _write_pq(tmp_path, df_mut, "fc_mut.parquet")

    # 1. Naive fixed_origin (m=1): preds=[40,40,40], errors=[-10,-20,-30], MAE=20, MASE_denom=10
    nf = execute_internal_analytical_tool(
        tool_id="ml:forecast_naive",
        parquet_path=pq,
        parameters={
            "time_column": "dt",
            "value_column": "y",
            "horizon": 3,
            "forecast_mode": "fixed_origin",
            "expected_frequency": "D",
        },
        expected_sha256=sha,
    )
    nf_m = execute_internal_analytical_tool(
        tool_id="ml:forecast_naive",
        parquet_path=pq_m,
        parameters={
            "time_column": "dt",
            "value_column": "y",
            "horizon": 3,
            "forecast_mode": "fixed_origin",
            "expected_frequency": "D",
        },
        expected_sha256=sha_m,
    )
    assert [r["forecast"] for r in nf.values["forecasts"]] == [40.0, 40.0, 40.0]
    assert [r["forecast"] for r in nf.values["forecasts"]] == [
        r["forecast"] for r in nf_m.values["forecasts"]
    ]
    assert nf.values["future_actuals_accessed_during_prediction"] is False
    mm = nf.values["model_metrics"]
    _assert_close(mm["mae"], 20.0)
    _assert_close(mm["mse"], 1400.0 / 3.0)
    _assert_close(mm["rmse"], math.sqrt(1400.0 / 3.0))
    _assert_close(mm["bias"], -20.0)
    _assert_close(mm["mase_denominator_train_only"], 10.0)
    _assert_close(mm["mase"], 2.0)

    # 2. Naive rolling (m=1): preds=[40,50,60]; step 0 & 1 unaffected by mutated eval[-1]!
    nr = execute_internal_analytical_tool(
        tool_id="ml:forecast_naive",
        parquet_path=pq,
        parameters={
            "time_column": "dt",
            "value_column": "y",
            "horizon": 3,
            "forecast_mode": "rolling",
            "expected_frequency": "D",
        },
        expected_sha256=sha,
    )
    nr_m = execute_internal_analytical_tool(
        tool_id="ml:forecast_naive",
        parquet_path=pq_m,
        parameters={
            "time_column": "dt",
            "value_column": "y",
            "horizon": 3,
            "forecast_mode": "rolling",
            "expected_frequency": "D",
        },
        expected_sha256=sha_m,
    )
    assert [r["forecast"] for r in nr.values["forecasts"]] == [40.0, 50.0, 60.0]
    assert [r["forecast"] for r in nr.values["forecasts"][:2]] == [
        r["forecast"] for r in nr_m.values["forecasts"][:2]
    ]
    _assert_close(nr.values["model_metrics"]["mae"], 10.0)
    _assert_close(nr.values["model_metrics"]["mase"], 1.0)

    # 3. Moving average (window=2) fixed_origin recursive: [35.0, 37.5, 36.25]
    mf = execute_internal_analytical_tool(
        tool_id="ml:forecast_moving_average",
        parquet_path=pq,
        parameters={
            "time_column": "dt",
            "value_column": "y",
            "window": 2,
            "horizon": 3,
            "forecast_mode": "fixed_origin",
            "expected_frequency": "D",
        },
        expected_sha256=sha,
    )
    assert [r["forecast"] for r in mf.values["forecasts"]] == [35.0, 37.5, 36.25]
    assert [r["baseline_naive"] for r in mf.values["forecasts"]] == [40.0, 40.0, 40.0]

    # 4. Moving average (window=2) rolling: [35.0, 45.0, 55.0]
    mr = execute_internal_analytical_tool(
        tool_id="ml:forecast_moving_average",
        parquet_path=pq,
        parameters={
            "time_column": "dt",
            "value_column": "y",
            "window": 2,
            "horizon": 3,
            "forecast_mode": "rolling",
            "expected_frequency": "D",
        },
        expected_sha256=sha,
    )
    assert [r["forecast"] for r in mr.values["forecasts"]] == [35.0, 45.0, 55.0]
    assert [r["baseline_naive"] for r in mr.values["forecasts"]] == [40.0, 50.0, 60.0]

    # 5. Seasonal naive m=2
    df_s = pd.DataFrame({"dt": dates, "y": [10.0, 100.0, 20.0, 110.0, 30.0, 120.0, 40.0]})
    pq_s, sha_s = _write_pq(tmp_path, df_s, "fc_seas.parquet")
    ns = execute_internal_analytical_tool(
        tool_id="ml:forecast_naive",
        parquet_path=pq_s,
        parameters={
            "time_column": "dt",
            "value_column": "y",
            "horizon": 3,
            "seasonal_period": 2,
            "forecast_mode": "fixed_origin",
        },
        expected_sha256=sha_s,
    )
    assert [r["forecast"] for r in ns.values["forecasts"]] == [20.0, 110.0, 20.0]
    _assert_close(ns.values["model_metrics"]["mase_denominator_train_only"], 10.0)


def test_forecast_validation_guards_and_evaluation_metrics(tmp_path: Path) -> None:
    # Duplicate timestamp rejected
    df_dup = pd.DataFrame({"dt": ["2026-01-01", "2026-01-01", "2026-01-02"], "y": [1.0, 2.0, 3.0]})
    pq_d, sha_d = _write_pq(tmp_path, df_dup, "fc_dup.parquet")
    with pytest.raises(ValidationAppError) as exc_d:
        execute_internal_analytical_tool(
            tool_id="ml:forecast_naive",
            parquet_path=pq_d,
            parameters={"time_column": "dt", "value_column": "y", "horizon": 1},
            expected_sha256=sha_d,
        )
    assert exc_d.value.code == "DUPLICATE_TIMESTAMPS"

    # Frequency mismatch rejected (gap on 2026-01-03)
    df_gap = pd.DataFrame({"dt": ["2026-01-01", "2026-01-02", "2026-01-04"], "y": [1.0, 2.0, 3.0]})
    pq_g, sha_g = _write_pq(tmp_path, df_gap, "fc_gap.parquet")
    with pytest.raises(ValidationAppError) as exc_g:
        execute_internal_analytical_tool(
            tool_id="ml:forecast_naive",
            parquet_path=pq_g,
            parameters={
                "time_column": "dt",
                "value_column": "y",
                "horizon": 1,
                "expected_frequency": "D",
            },
            expected_sha256=sha_g,
        )
    assert exc_g.value.code == "FREQUENCY_MISMATCH"

    # Missing target value rejected (forbids silently collapsing time gaps)
    df_na = pd.DataFrame(
        {"dt": ["2026-01-01", "2026-01-02", "2026-01-03"], "y": [1.0, np.nan, 3.0]}
    )
    pq_n, sha_n = _write_pq(tmp_path, df_na, "fc_na.parquet")
    with pytest.raises(ValidationAppError) as exc_n:
        execute_internal_analytical_tool(
            tool_id="ml:forecast_naive",
            parquet_path=pq_n,
            parameters={"time_column": "dt", "value_column": "y", "horizon": 1},
            expected_sha256=sha_n,
        )
    assert exc_n.value.code == "MISSING_TIME_SERIES_VALUES"

    # Forecast evaluation with zero actual -> MAPE exclusion, exact sMAPE & train-only MASE
    # train actual=[10, 20, 30] -> MASE_denom = mean(10, 10) = 10.0; naive fixed_origin = [30, 30]
    # eval actual=[0, 20], pred=[2, 18] -> err=[2, -2], MAE=2, MSE=4, RMSE=2, bias=0
    # MAPE (exclude actual==0): mean(|-2|/20)*100 = 10.0%
    # sMAPE: mean(2*2/(0+2), 2*2/(20+18))*100 = mean(2.0, 4/38)*100
    df_ev = pd.DataFrame(
        {
            "dt": pd.date_range("2026-01-01", periods=5, freq="D").strftime("%Y-%m-%d").tolist(),
            "split": ["train", "train", "train", "test", "test"],
            "actual": [10.0, 20.0, 30.0, 0.0, 20.0],
            "pred": [10.0, 20.0, 30.0, 2.0, 18.0],
        }
    )
    pq_e, sha_e = _write_pq(tmp_path, df_ev, "feval.parquet")
    res = execute_internal_analytical_tool(
        tool_id="ml:forecast_evaluation",
        parquet_path=pq_e,
        parameters={
            "time_column": "dt",
            "actual_column": "actual",
            "predicted_column": "pred",
            "split_column": "split",
            "expected_frequency": "D",
        },
        expected_sha256=sha_e,
    )
    mm = res.values["model_metrics"]
    bm = res.values["baseline_metrics"]
    _assert_close(mm["mae"], 2.0)
    _assert_close(mm["mse"], 4.0)
    _assert_close(mm["rmse"], 2.0)
    _assert_close(mm["bias"], 0.0)
    _assert_close(mm["mape"], 10.0)
    assert mm["mape_zero_actual_excluded_count"] == 1
    _assert_close(mm["smape"], 100.0 * (2.0 + 4.0 / 38.0) / 2.0)
    _assert_close(mm["mase_denominator_train_only"], 10.0)
    _assert_close(mm["mase"], 0.2)
    assert bm["n"] == mm["n"] == 2
    assert res.values["beats_baseline_rmse"] is True
    assert res.values["leakage_checks"]["external_predictions_verified_leakage_free"] is False
    assert any(w.code == "EXTERNAL_PREDICTION_LINEAGE_UNVERIFIED" for w in res.warnings)
    assert any(w.code == "MAPE_ZERO_ACTUAL_EXCLUDED" for w in res.warnings)

    # Non-chronological split rejected strictly
    df_bad_split = df_ev.copy()
    df_bad_split.loc[1, "split"] = "test"
    pq_bs, sha_bs = _write_pq(tmp_path, df_bad_split, "feval_bad.parquet")
    with pytest.raises(ValidationAppError) as exc_bs:
        execute_internal_analytical_tool(
            tool_id="ml:forecast_evaluation",
            parquet_path=pq_bs,
            parameters={
                "time_column": "dt",
                "actual_column": "actual",
                "predicted_column": "pred",
                "split_column": "split",
            },
            expected_sha256=sha_bs,
        )
    assert exc_bs.value.code == "CHRONOLOGICAL_LEAKAGE_DETECTED"


# ---------------------------------------------------------------------------
# 4. Live HTTP Gate G1 Governance Verification (Catalog 56/0/0)
# ---------------------------------------------------------------------------


def _make_settings(tmp_path: Path) -> Settings:
    runtime_root = tmp_path / "p65b_http"
    db_file = runtime_root / "database" / "analystflow.db"
    ckpt_file = runtime_root / "checkpoints" / "langgraph.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    ckpt_file.parent.mkdir(parents=True, exist_ok=True)
    return Settings(
        app_env="development",
        local_runtime_root=str(runtime_root),
        database_url=SecretStr(f"sqlite:///{db_file.as_posix()}"),
        checkpoint_database_url=SecretStr(f"sqlite:///{ckpt_file.as_posix()}"),
        backend_host="127.0.0.1",
        backend_port=18996,
        frontend_url="http://127.0.0.1:18998",
        cors_allowed_origins=["http://127.0.0.1:18998"],
    )


def test_phase65b_http_g1_governance_and_final_catalog(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    upgrade_database(settings.get_database_url(), "head", allow_test_db_path=True)
    engine = create_database_engine(settings.get_database_url())
    try:
        sf = create_session_factory(engine)
        provision_development_identity(sf, settings)
        provision_development_workspace(sf, settings)
    finally:
        engine.dispose()

    app = create_app(settings=settings)
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.backend_port}") as client:
        h1 = {"Origin": "http://127.0.0.1:18998"}
        proj = client.post(
            "/api/v1/projects",
            headers=h1,
            json={"name": "Phase 6.5b Catalog Project", "business_objective": "Final 5 tools"},
        )
        assert proj.status_code == 201, proj.text
        project_id = proj.json()["id"]
        wf = client.post(
            f"/api/v1/projects/{project_id}/workflows",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={},
        )
        assert wf.status_code == 201, wf.text
        workflow_id = wf.json()["id"]

        buf = io.BytesIO()
        pd.DataFrame(
            {
                "dt": pd.date_range("2026-01-01", periods=6, freq="D")
                .strftime("%Y-%m-%d")
                .tolist(),
                "y": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
                "x": [1.0, 1.1, 10.0, 10.2, 20.0, 20.1],
            }
        ).to_csv(buf, index=False)
        up = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=h1,
            files={"file": ("p65b.csv", buf.getvalue(), "text/csv")},
        )
        assert up.status_code == 201, up.text
        ds_id = up.json()["id"]
        vers = client.get(f"/api/v1/datasets/{ds_id}/versions", headers=h1).json()["items"]
        v1_id = next(v["id"] for v in vers if v["version_number"] == 1)

        tools_body = client.get("/api/v1/analytical-tools", headers=h1).json()
        assert tools_body["core_mvp_manual_count"] == 56
        assert tools_body["conditional_v1_disabled_count"] == 0
        assert tools_body["ai_enabled_count"] == 0

        assert (
            client.get(
                "/api/v1/analytical-tools/ml:unregistered_model/schema", headers=h1
            ).status_code
            == 404
        )
        for tid in ("ml:kmeans", "ml:forecast_naive"):
            sc = client.get(f"/api/v1/analytical-tools/{tid}/schema", headers=h1)
            assert sc.status_code == 200
            assert sc.json()["available_for_manual_plans"] is True
            assert sc.json()["enabled_for_ai_agents"] is False

        plan_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Phase 6.5b Forecast Plan",
                "objective": "Verify governed naive forecast execution",
                "steps": [
                    {
                        "step_key": "fc1",
                        "tool_id": "ml:forecast_naive",
                        "parameters": {
                            "time_column": "dt",
                            "value_column": "y",
                            "horizon": 2,
                            "expected_frequency": "D",
                        },
                    }
                ],
            },
        )
        assert plan_resp.status_code == 201, plan_resp.text
        pv_id = plan_resp.json()["active_version"]["id"]
        pv_hash = plan_resp.json()["active_version"]["canonical_hash"]

        g1 = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Approve Phase 6.5b forecast plan"},
        )
        assert g1.status_code == 201, g1.text
        dec = client.post(
            f"/api/v1/approval-requests/{g1.json()['id']}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": pv_hash,
                "expected_row_version": 1,
                "comments": "Approved for governed manual execution",
            },
        )
        assert dec.status_code == 201, dec.text

        results = client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1).json()["items"]
        assert len(results) == 1
        assert results[0]["tool_id"] == "ml:forecast_naive"
        assert results[0]["governance_status"] == "pending_gate"
        assert len(results[0]["result_sha256"]) == 64
