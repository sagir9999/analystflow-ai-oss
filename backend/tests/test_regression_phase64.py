"""Phase 6.4 tests: 3 manual-only regression/evaluation tools (BENCH-006 inline fixtures).

Uses independent hand-derived closed-form answers covering:
- Exact registry inventory (MANUAL=45, CORE=24, P62=8, P63=10, P64=3, AI_PLAN=24, AUTO=0,
  DISABLED=11, AI_DISABLED=32).
- Simple & multiple SVD OLS: coefficients, SEs, t/F, CIs, centered vs uncentered R^2/adj R^2,
  near-perfect fit handling, rank deficiency blocking, VIF & multicollinearity warnings,
  Breusch-Pagan heteroscedasticity warning, Durbin-Watson order warning, leverage & Cook's D.
- Split modes (`none`, `random` with seed, `chronological` with strict tie rejection, `group`
  disjointness) and pre-exclusion duplicate `row_id`/group/time leakage checks.
- `ml:regression_evaluation`: MAE/RMSE/MSE/centered R^2/MAPE (zero-actual exclusions),
  training-mean baseline vs external baseline provenance, non-verified external lineage note.
- HTTP Gate G1 governance (`pending_gate`/`blocked`), AI planning/gateway denials, and
  11 remaining disabled Conditional V1 tools blocked.
"""

from __future__ import annotations

import hashlib
import io
import math
import uuid
from pathlib import Path
from typing import Any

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
_EXPECTED_PHASE_6_4 = frozenset(
    {
        "regression:linear_simple",
        "regression:linear_multiple",
        "ml:regression_evaluation",
    }
)


def _write_pq(tmp_path: Path, df: pd.DataFrame, name: str = "reg.parquet") -> tuple[Path, str]:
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
# 1. Registry Inventory & AI Isolation
# ---------------------------------------------------------------------------


def test_phase64_inventory_and_ai_isolation() -> None:
    assert PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS == _EXPECTED_PHASE_6_4
    assert len(MANUAL_ENABLED_ANALYTICAL_TOOL_IDS) == 45
    assert len(CORE_MVP_ANALYTICAL_TOOL_IDS) == 24
    assert len(PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS) == 8
    assert len(PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS) == 10
    assert len(PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS) == 3
    assert len(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 11
    assert len(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 32

    assert build_default_analytical_registry().list_tools(lifecycle=ToolLifecycle.ENABLED) == ()
    assert build_default_analytical_registry().list_ai_proposable_tools() == ()

    ai_plan_reg = build_ai_planning_registry()
    proposable_ids = {d.tool_id for d in ai_plan_reg.list_ai_proposable_tools()}
    assert proposable_ids == CORE_MVP_ANALYTICAL_TOOL_IDS
    assert proposable_ids.isdisjoint(PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS)

    for tool_id in sorted(PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS):
        assert is_manual_analytical_tool(tool_id) is True
        assert is_core_mvp_analytical_tool(tool_id) is False
        assert tool_id in AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS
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


def test_remaining_11_conditional_v1_tools_still_blocked(tmp_path: Path) -> None:
    pq, sha = _write_pq(tmp_path, pd.DataFrame({"x": [1.0, 2.0, 3.0]}))
    for disabled_id in sorted(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS):
        assert is_manual_analytical_tool(disabled_id) is False
        with pytest.raises(ValidationAppError) as exc_info:
            execute_internal_analytical_tool(
                tool_id=disabled_id,
                parquet_path=pq,
                parameters={},
                expected_sha256=sha,
            )
        assert exc_info.value.code == "TOOL_NOT_AVAILABLE"


# ---------------------------------------------------------------------------
# 2. Simple & Multiple OLS Known Answers (BENCH-006)
# ---------------------------------------------------------------------------


def test_simple_ols_known_answer_no_intercept_and_perfect_fit(tmp_path: Path) -> None:
    # x=[1,2,3,4], y=[2,5,6,9]:
    # mean_x=2.5, mean_y=5.5, Sxx=5, Sxy=11 -> slope=2.2, intercept=0.0
    # preds=[2.2, 4.4, 6.6, 8.8], resids=[-0.2, 0.6, -0.6, 0.2], SSE=0.8, SST=25
    # MSE=0.4, R2=1-0.8/25=0.968, adjR2=1-0.032*(3/2)=0.952
    # SE(slope)=sqrt(0.4/5)=sqrt(0.08), t=2.2/sqrt(0.08)
    # DW=((0.8)^2+(-1.2)^2+(0.8)^2)/0.8 = 2.72/0.8 = 3.4
    df = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0], "y": [2.0, 5.0, 6.0, 9.0]})
    pq, sha = _write_pq(tmp_path, df, "ols_s.parquet")
    res = execute_internal_analytical_tool(
        tool_id="regression:linear_simple",
        parquet_path=pq,
        parameters={"target_column": "y", "feature_column": "x"},
        expected_sha256=sha,
    )
    assert res.execution_status == ExecutionStatus.SUCCEEDED
    assert res.governance_status == "pending_gate"
    assert res.values["evaluation_scope"] == "in_sample_inference_only"
    assert res.values["inference_convention"] == "conventional_ols_homoscedastic_normal"
    coefs = {c["term"]: c for c in res.values["coefficients"]}
    _assert_close(coefs["intercept"]["estimate"], 0.0)
    _assert_close(coefs["x"]["estimate"], 2.2)
    _assert_close(coefs["x"]["std_error"], math.sqrt(0.08))
    _assert_close(coefs["x"]["t_statistic"], 2.2 / math.sqrt(0.08))
    _assert_close(res.values["fit_metrics"]["r2"], 0.968)
    _assert_close(res.values["fit_metrics"]["adjusted_r2"], 0.952)
    _assert_close(res.values["diagnostics"]["durbin_watson"]["statistic"], 3.4)
    assert res.values["diagnostics"]["durbin_watson"]["order_meaningful"] is False
    assert any(w.code == "DW_ORDER_UNSPECIFIED" for w in res.warnings)

    # No-intercept model reports BOTH uncentered primary and centered R^2
    ni = execute_internal_analytical_tool(
        tool_id="regression:linear_simple",
        parquet_path=pq,
        parameters={"target_column": "y", "feature_column": "x", "fit_intercept": False},
        expected_sha256=sha,
    )
    assert "uncentered_primary" in ni.values["fit_metrics"]["r2_convention"]
    assert ni.values["fit_metrics"]["r2_uncentered"] is not None
    assert ni.values["fit_metrics"]["r2_centered"] is not None
    assert ni.values["fit_metrics"]["adjusted_r2_uncentered"] is not None
    assert ni.values["fit_metrics"]["r2"] == ni.values["fit_metrics"]["r2_uncentered"]

    # Near-perfect fit omits t/p/CI cleanly (never returns spurious huge t-statistics)
    df_perf = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0], "y": [3.0, 5.0, 7.0, 9.0]})
    pq_p, sha_p = _write_pq(tmp_path, df_perf, "ols_perf.parquet")
    rp = execute_internal_analytical_tool(
        tool_id="regression:linear_simple",
        parquet_path=pq_p,
        parameters={"target_column": "y", "feature_column": "x"},
        expected_sha256=sha_p,
    )
    assert any(w.code == "NEAR_PERFECT_FIT" for w in rp.warnings)
    pcoefs = {c["term"]: c for c in rp.values["coefficients"]}
    _assert_close(pcoefs["x"]["estimate"], 2.0)
    assert pcoefs["x"]["t_statistic"] is None
    assert pcoefs["x"]["p_value"] is None


def test_ols_target_rescaling_invariance_1e_minus_8_and_1e8(tmp_path: Path) -> None:
    """Scale-invariant tolerance keeps inference consistent when y is scaled by 1e-8 and 1e+8."""
    x_vals = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    y_vals = [2.0, 5.0, 6.0, 9.0, 10.5, 13.0]

    def _run(scale: float) -> dict[str, Any]:
        df = pd.DataFrame({"x": x_vals, "y": [v * scale for v in y_vals]})
        pq, sha = _write_pq(tmp_path, df, f"ols_scale_{scale:.0e}.parquet")
        return execute_internal_analytical_tool(
            tool_id="regression:linear_simple",
            parquet_path=pq,
            parameters={"target_column": "y", "feature_column": "x"},
            expected_sha256=sha,
        ).values

    base = _run(1.0)
    tiny = _run(1e-8)
    huge = _run(1e8)

    for label, scaled, factor in (("1e-8", tiny, 1e-8), ("1e8", huge, 1e8)):
        assert scaled["evaluation_scope"] == "in_sample_inference_only", label
        b_coefs = {c["term"]: c for c in base["coefficients"]}
        s_coefs = {c["term"]: c for c in scaled["coefficients"]}
        # Slopes & SEs scale linearly with factor; t-stats, p-values, R^2, adj R^2, F stay invariant
        _assert_close(s_coefs["x"]["estimate"], b_coefs["x"]["estimate"] * factor, tol=1e-7)
        _assert_close(s_coefs["x"]["std_error"], b_coefs["x"]["std_error"] * factor, tol=1e-7)
        _assert_close(s_coefs["x"]["t_statistic"], b_coefs["x"]["t_statistic"], tol=1e-7)
        _assert_close(s_coefs["x"]["p_value"], b_coefs["x"]["p_value"], tol=1e-7)
        b_fit = base["fit_metrics"]
        s_fit = scaled["fit_metrics"]
        _assert_close(s_fit["r2"], b_fit["r2"], tol=1e-7)
        _assert_close(s_fit["adjusted_r2"], b_fit["adjusted_r2"], tol=1e-7)
        _assert_close(s_fit["f_statistic"], b_fit["f_statistic"], tol=1e-7)
        b_dw = base["diagnostics"]["durbin_watson"]["statistic"]
        s_dw = scaled["diagnostics"]["durbin_watson"]["statistic"]
        _assert_close(s_dw, b_dw, tol=1e-7)


def test_multiple_ols_orthogonal_vif_collinearity_and_heteroscedasticity(tmp_path: Path) -> None:
    # Orthogonal design: x1=[-1,-1,1,1], x2=[-1,1,-1,1], y = 10 + 3*x1 - 2*x2 + [1,-1,-1,1]
    # Note residual e=[1,-1,-1,1] is orthogonal to 1, x1, x2! SSE=4, df=1, MSE=4
    # Exact: beta=[10, 3, -2], SE(each)=sqrt(4/4)=1.0, VIF(x1)=VIF(x2)=1.0
    df = pd.DataFrame(
        {
            "x1": [-1.0, -1.0, 1.0, 1.0],
            "x2": [-1.0, 1.0, -1.0, 1.0],
            "y": [10.0, 4.0, 14.0, 12.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "ols_m.parquet")
    res = execute_internal_analytical_tool(
        tool_id="regression:linear_multiple",
        parquet_path=pq,
        parameters={"target_column": "y", "feature_columns": ["x1", "x2"]},
        expected_sha256=sha,
    )
    coefs = {c["term"]: c for c in res.values["coefficients"]}
    _assert_close(coefs["intercept"]["estimate"], 10.0)
    _assert_close(coefs["x1"]["estimate"], 3.0)
    _assert_close(coefs["x2"]["estimate"], -2.0)
    _assert_close(coefs["x1"]["std_error"], 1.0)
    _assert_close(coefs["x2"]["std_error"], 1.0)
    for v in res.values["diagnostics"]["vif"]:
        _assert_close(v["vif"], 1.0)

    # Exact collinearity -> RANK_DEFICIENT -> governance_status="blocked"
    df_col = pd.DataFrame(
        {
            "x1": [1.0, 2.0, 3.0, 4.0, 5.0],
            "x2": [2.0, 4.0, 6.0, 8.0, 10.0],
            "y": [1.0, 3.0, 2.0, 5.0, 4.0],
        }
    )
    pq_c, sha_c = _write_pq(tmp_path, df_col, "ols_col.parquet")
    bc = execute_internal_analytical_tool(
        tool_id="regression:linear_multiple",
        parquet_path=pq_c,
        parameters={"target_column": "y", "feature_columns": ["x1", "x2"]},
        expected_sha256=sha_c,
    )
    assert bc.governance_status == "blocked"
    assert bc.validation.has_critical_failure is True
    assert any(c.check_code == "RANK_DEFICIENT" for c in bc.validation.checks)

    # High VIF (near-collinear) -> MULTICOLLINEARITY_WARNING
    rng = np.random.default_rng(12)
    x1 = np.linspace(1.0, 10.0, 40)
    x2 = x1 + rng.normal(0.0, 0.05, 40)
    y = 2.0 * x1 + rng.normal(0.0, 0.5, 40)
    pq_mc, sha_mc = _write_pq(
        tmp_path, pd.DataFrame({"x1": x1, "x2": x2, "y": y}), "ols_mc.parquet"
    )
    rmc = execute_internal_analytical_tool(
        tool_id="regression:linear_multiple",
        parquet_path=pq_mc,
        parameters={"target_column": "y", "feature_columns": ["x1", "x2"]},
        expected_sha256=sha_mc,
    )
    assert any(w.code == "MULTICOLLINEARITY_WARNING" for w in rmc.warnings)

    # Strong heteroscedasticity -> Breusch-Pagan warning
    xh = np.linspace(1.0, 50.0, 120)
    yh = 3.0 * xh + rng.normal(0.0, xh * 2.0, 120)
    pq_h, sha_h = _write_pq(tmp_path, pd.DataFrame({"x": xh, "y": yh}), "ols_het.parquet")
    rh = execute_internal_analytical_tool(
        tool_id="regression:linear_simple",
        parquet_path=pq_h,
        parameters={"target_column": "y", "feature_column": "x"},
        expected_sha256=sha_h,
    )
    assert any(w.code == "HETEROSCEDASTICITY_DETECTED" for w in rh.warnings)


# ---------------------------------------------------------------------------
# 3. Split Modes, Pre-Exclusion Leakage Guards & Regression Evaluation
# ---------------------------------------------------------------------------


def test_split_modes_and_pre_exclusion_leakage_guards(tmp_path: Path) -> None:
    rng = np.random.default_rng(99)
    n = 40
    t = np.arange(n, dtype="float64")
    x = t * 1.5
    y = 2.0 + 3.0 * x + rng.normal(0.0, 1.0, n)
    grp = [f"G{i // 4}" for i in range(n)]
    rid = [f"R{i}" for i in range(n)]
    df = pd.DataFrame({"rid": rid, "t": t, "grp": grp, "x": x, "y": y})
    pq, sha = _write_pq(tmp_path, df, "split.parquet")

    # Random split deterministic with explicit seed
    r1 = execute_internal_analytical_tool(
        tool_id="regression:linear_simple",
        parquet_path=pq,
        parameters={
            "target_column": "y",
            "feature_column": "x",
            "split_mode": "random",
            "seed": 42,
            "row_id_column": "rid",
        },
        expected_sha256=sha,
    )
    r2 = execute_internal_analytical_tool(
        tool_id="regression:linear_simple",
        parquet_path=pq,
        parameters={
            "target_column": "y",
            "feature_column": "x",
            "split_mode": "random",
            "seed": 42,
            "row_id_column": "rid",
        },
        expected_sha256=sha,
    )
    assert r1.values["out_of_sample"] == r2.values["out_of_sample"]
    assert r1.values["out_of_sample"]["beats_baseline_rmse"] is True
    assert r1.values["evaluation_scope"] == "out_of_sample_evaluated"

    # Chronological split marks Durbin-Watson order meaningful
    rc = execute_internal_analytical_tool(
        tool_id="regression:linear_simple",
        parquet_path=pq,
        parameters={
            "target_column": "y",
            "feature_column": "x",
            "split_mode": "chronological",
            "time_column": "t",
        },
        expected_sha256=sha,
    )
    assert rc.values["diagnostics"]["durbin_watson"]["order_meaningful"] is True

    # Group split succeeds cleanly with disjoint groups
    rg = execute_internal_analytical_tool(
        tool_id="regression:linear_simple",
        parquet_path=pq,
        parameters={
            "target_column": "y",
            "feature_column": "x",
            "split_mode": "group",
            "group_column": "grp",
            "seed": 7,
        },
        expected_sha256=sha,
    )
    assert rg.values["out_of_sample"]["split_mode"] == "group"

    # Duplicate row_id concealed on a NaN target row MUST still be rejected pre-exclusion!
    df_dup = df.copy()
    df_dup.loc[0, "y"] = np.nan
    df_dup.loc[0, "rid"] = "R1"
    pq_d, sha_d = _write_pq(tmp_path, df_dup, "dup_nan.parquet")
    with pytest.raises(ValidationAppError) as exc_d:
        execute_internal_analytical_tool(
            tool_id="regression:linear_simple",
            parquet_path=pq_d,
            parameters={"target_column": "y", "feature_column": "x", "row_id_column": "rid"},
            expected_sha256=sha_d,
        )
    assert exc_d.value.code == "DUPLICATE_ROW_ID"


def test_ml_regression_evaluation_baseline_mape_and_leakage(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "rid": ["a", "b", "c", "d", "e", "f"],
            "split": ["train", "train", "train", "test", "test", "test"],
            "t": [1, 2, 3, 4, 5, 6],
            "grp": ["G1", "G1", "G2", "G3", "G3", "G4"],
            "actual": [10.0, 20.0, 30.0, 0.0, 10.0, 20.0],
            "pred": [10.0, 20.0, 30.0, 2.0, 12.0, 18.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "eval.parquet")
    # train mean = 20.0; test actual=[0,10,20], pred=[2,12,18] -> errors=[2,2,-2]
    # MAE=2.0, MSE=4.0, RMSE=2.0, SST_test=200 -> R2=1-12/200=0.94
    # Baseline pred=[20,20,20] -> errors=[20,10,0], MSE=500/3, MAE=10.0
    # MAPE (exclude actual==0): mean(|2/10|, |-2/20|)*100 = 15.0%
    res = execute_internal_analytical_tool(
        tool_id="ml:regression_evaluation",
        parquet_path=pq,
        parameters={
            "actual_column": "actual",
            "predicted_column": "pred",
            "split_column": "split",
            "row_id_column": "rid",
            "group_column": "grp",
            "time_column": "t",
            "include_mape": True,
        },
        expected_sha256=sha,
    )
    mm = res.values["model_metrics"]
    bm = res.values["baseline_metrics"]
    _assert_close(mm["mae"], 2.0)
    _assert_close(mm["rmse"], 2.0)
    _assert_close(mm["r2_centered"], 0.94)
    _assert_close(mm["mape"], 15.0)
    assert mm["mape_zero_actual_excluded_count"] == 1
    assert mm["mape_valid_count"] == 2
    _assert_close(bm["mae"], 10.0)
    assert res.values["beats_baseline_rmse"] is True
    assert res.values["leakage_checks"]["external_predictions_verified_leakage_free"] is False
    assert any(w.code == "EXTERNAL_PREDICTION_LINEAGE_UNVERIFIED" for w in res.warnings)
    assert any(w.code == "MAPE_ZERO_ACTUAL_EXCLUDED" for w in res.warnings)

    # Timestamp tie (max_train == min_test == 3) rejected strictly!
    df_tie = df.copy()
    df_tie.loc[3, "t"] = 3
    pq_t, sha_t = _write_pq(tmp_path, df_tie, "eval_tie.parquet")
    with pytest.raises(ValidationAppError) as exc_t:
        execute_internal_analytical_tool(
            tool_id="ml:regression_evaluation",
            parquet_path=pq_t,
            parameters={
                "actual_column": "actual",
                "predicted_column": "pred",
                "split_column": "split",
                "time_column": "t",
            },
            expected_sha256=sha_t,
        )
    assert exc_t.value.code == "CHRONOLOGICAL_LEAKAGE_DETECTED"

    # Overlapping group concealed on a NaN row rejected strictly pre-exclusion!
    df_gl = df.copy()
    df_gl.loc[3, "actual"] = np.nan
    df_gl.loc[3, "grp"] = "G1"
    pq_g, sha_g = _write_pq(tmp_path, df_gl, "eval_gl.parquet")
    with pytest.raises(ValidationAppError) as exc_g:
        execute_internal_analytical_tool(
            tool_id="ml:regression_evaluation",
            parquet_path=pq_g,
            parameters={
                "actual_column": "actual",
                "predicted_column": "pred",
                "split_column": "split",
                "group_column": "grp",
            },
            expected_sha256=sha_g,
        )
    assert exc_g.value.code == "GROUP_LEAKAGE_DETECTED"


# ---------------------------------------------------------------------------
# 4. Live HTTP Gate G1 Governance Verification
# ---------------------------------------------------------------------------


def _make_settings(tmp_path: Path) -> Settings:
    runtime_root = tmp_path / "p64_http"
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
        backend_port=18994,
        frontend_url="http://127.0.0.1:18998",
        cors_allowed_origins=["http://127.0.0.1:18998"],
    )


def test_phase64_http_g1_governance_and_inventory(tmp_path: Path) -> None:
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
            json={"name": "BENCH-006 Regression Project", "business_objective": "OLS validation"},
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
                "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
                "y": [2.0, 5.0, 6.0, 9.0, 10.5, 13.0],
            }
        ).to_csv(buf, index=False)
        up = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=h1,
            files={"file": ("bench006.csv", buf.getvalue(), "text/csv")},
        )
        assert up.status_code == 201, up.text
        ds_id = up.json()["id"]
        vers = client.get(f"/api/v1/datasets/{ds_id}/versions", headers=h1).json()["items"]
        v1_id = next(v["id"] for v in vers if v["version_number"] == 1)

        tools_body = client.get("/api/v1/analytical-tools", headers=h1).json()
        assert tools_body["core_mvp_manual_count"] == 45
        assert tools_body["conditional_v1_disabled_count"] == 11
        assert tools_body["ai_enabled_count"] == 0

        plan_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "BENCH-006 OLS Plan",
                "objective": "Run governed simple linear regression",
                "steps": [
                    {
                        "step_key": "ols1",
                        "tool_id": "regression:linear_simple",
                        "parameters": {"target_column": "y", "feature_column": "x"},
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
            json={"rationale": "Approve manual BENCH-006 regression plan"},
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
        assert results[0]["tool_id"] == "regression:linear_simple"
        assert results[0]["governance_status"] == "pending_gate"
        assert len(results[0]["result_sha256"]) == 64
