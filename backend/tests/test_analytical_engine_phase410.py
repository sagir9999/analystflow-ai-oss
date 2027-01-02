"""Phase 4.10 tests: 24 Core MVP analytical tools, BENCH-001 parity, edge cases, and guards."""

from __future__ import annotations

import hashlib
import json
import math
import time
import tracemalloc
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pytest

from analystflow.analytical import build_default_analytical_registry
from analystflow.analytical.contracts import ExecutionStatus, ToolLifecycle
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
from analystflow.core.config import get_repo_root
from analystflow.core.errors import (
    ArtifactIntegrityError,
    DatasetValidationError,
    ValidationAppError,
)

pytestmark = [pytest.mark.unit, pytest.mark.regression]

_TOL = 1e-12


def _write_pq(tmp_path: Path, df: pd.DataFrame, name: str = "data.parquet") -> tuple[Path, str]:
    path = tmp_path / name
    con = duckdb.connect(":memory:")
    try:
        con.register("src", df)
        con.execute(f"COPY src TO '{path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    return path, sha


def test_registry_scope_exact_24_core_mvp_and_32_conditional_v1_disabled() -> None:
    """Confirm 24 + 8 + 10 + 3 + 6 + 5 = 56 manual tools, 0 disabled, 32 AI-blocked, 0 enabled."""
    default_reg = build_default_analytical_registry()
    assert default_reg.list_tools(lifecycle=ToolLifecycle.ENABLED) == ()
    assert len(CORE_MVP_ANALYTICAL_TOOL_IDS) == 24
    assert len(PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS) == 8
    assert len(PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS) == 10
    assert len(PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS) == 3
    assert len(PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS) == 6
    assert len(PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS) == 5
    assert len(MANUAL_ENABLED_ANALYTICAL_TOOL_IDS) == 56
    assert len(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 0
    assert len(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 32
    assert CORE_MVP_ANALYTICAL_TOOL_IDS.isdisjoint(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS)
    assert MANUAL_ENABLED_ANALYTICAL_TOOL_IDS.isdisjoint(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS)
    for disabled_id in AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS:
        assert is_core_mvp_analytical_tool(disabled_id) is False
    for manual_only_id in (
        PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS
        | PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS
        | PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS
        | PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS
        | PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS
    ):
        assert is_manual_analytical_tool(manual_only_id) is True
        assert is_core_mvp_analytical_tool(manual_only_id) is False


def test_bench_001_clean_numerical_exact_reference_parity(tmp_path: Path) -> None:
    """Verify exact BENCH-001 parity against independent reference JSON fixture."""
    root = get_repo_root()
    csv_path = root / "benchmarks" / "fixtures" / "bench_001_clean_numerical.csv"
    ref_path = root / "benchmarks" / "reference_results" / "bench_001_reference.json"
    ref: dict[str, Any] = json.loads(ref_path.read_text(encoding="utf-8"))

    df = pd.read_csv(csv_path)
    pq, sha = _write_pq(tmp_path, df, "bench_001.parquet")

    summary = execute_internal_analytical_tool(
        tool_id="descriptive:summary",
        parquet_path=pq,
        parameters={"column": "metric_x"},
        expected_sha256=sha,
        uv_lock_path=root / "backend" / "uv.lock",
    )
    assert summary.execution_status == ExecutionStatus.SUCCEEDED
    assert summary.governance_status == "pending_gate"
    assert summary.reproducibility.dataset_sha256 == sha
    assert summary.values["count"] == ref["metric_x"]["count"]
    for key in (
        "sum",
        "mean",
        "median",
        "min",
        "max",
        "range",
        "population_variance",
        "sample_variance",
        "population_std_dev",
        "sample_std_dev",
    ):
        assert math.isclose(summary.values[key], ref["metric_x"][key], abs_tol=_TOL), key

    pearson = execute_internal_analytical_tool(
        tool_id="correlation:pearson",
        parquet_path=pq,
        parameters={"x_column": "metric_x", "y_column": "metric_y"},
        expected_sha256=sha,
    )
    assert math.isclose(pearson.values["pearson_r"], ref["pearson_r_xy"], abs_tol=_TOL)
    assert any(w.code == "CORRELATION_NOT_CAUSATION" for w in pearson.warnings)

    spearman = execute_internal_analytical_tool(
        tool_id="correlation:spearman",
        parquet_path=pq,
        parameters={"x_column": "metric_x", "y_column": "metric_y"},
        expected_sha256=sha,
    )
    assert math.isclose(spearman.values["spearman_rho"], ref["spearman_rho_xy"], abs_tol=_TOL)
    assert any(w.code == "CORRELATION_NOT_CAUSATION" for w in spearman.warnings)


def test_all_24_core_mvp_tools_and_business_kpis(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exercise every single one of the 24 approved Core MVP analytical tools."""
    sentinel = "PRIVATE_CELL_TOKEN_410"
    df = pd.DataFrame(
        {
            "period": ["2026-01", "2026-02", "2026-03", "2026-04"],
            "grp": ["A", "A", "B", "B"],
            "cat": ["x", "y", "x", "z"],
            "note": [sentinel, "b", "c", "d"],
            "val": [10.0, 20.0, 20.0, 50.0],
            "val2": [2.0, 4.0, 4.0, 10.0],
            "rev": [100.0, 200.0, 0.0, 50.0],
            "cost": [60.0, 120.0, 0.0, 25.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df)

    assert execute_internal_analytical_tool(
        tool_id="descriptive:mean", parquet_path=pq, parameters={"column": "val"}
    ).values["mean"] == pytest.approx(25.0, abs=_TOL)
    assert execute_internal_analytical_tool(
        tool_id="descriptive:median", parquet_path=pq, parameters={"column": "val"}
    ).values["median"] == pytest.approx(20.0, abs=_TOL)
    mode_res = execute_internal_analytical_tool(
        tool_id="descriptive:mode", parquet_path=pq, parameters={"column": "val"}
    )
    assert mode_res.values["modes"] == [20.0]
    assert execute_internal_analytical_tool(
        tool_id="descriptive:variance",
        parquet_path=pq,
        parameters={"column": "val", "ddof": 0},
    ).values["variance"] == pytest.approx(225.0, abs=_TOL)
    assert execute_internal_analytical_tool(
        tool_id="descriptive:variance",
        parquet_path=pq,
        parameters={"column": "val", "ddof": 1},
    ).values["variance"] == pytest.approx(300.0, abs=_TOL)
    assert execute_internal_analytical_tool(
        tool_id="descriptive:stddev",
        parquet_path=pq,
        parameters={"column": "val", "ddof": 0},
    ).values["stddev"] == pytest.approx(15.0, abs=_TOL)
    assert execute_internal_analytical_tool(
        tool_id="descriptive:stddev",
        parquet_path=pq,
        parameters={"column": "val", "ddof": 1},
    ).values["stddev"] == pytest.approx(math.sqrt(300.0), abs=_TOL)
    range_res = execute_internal_analytical_tool(
        tool_id="descriptive:range", parquet_path=pq, parameters={"column": "val"}
    )
    assert range_res.values["min"] == pytest.approx(10.0, abs=_TOL)
    assert range_res.values["max"] == pytest.approx(50.0, abs=_TOL)
    assert range_res.values["range"] == pytest.approx(40.0, abs=_TOL)
    q_res = execute_internal_analytical_tool(
        tool_id="descriptive:quantiles",
        parquet_path=pq,
        parameters={"column": "val", "quantiles": [0.0, 0.25, 0.5, 0.75, 1.0]},
    )
    assert q_res.values["quantiles"] == {
        "0": 10.0,
        "0.25": 17.5,
        "0.5": 20.0,
        "0.75": 27.5,
        "1": 50.0,
    }
    freq_res = execute_internal_analytical_tool(
        tool_id="descriptive:frequency", parquet_path=pq, parameters={"column": "grp"}
    )
    assert freq_res.values["total_rows"] == 4
    assert freq_res.values["items"] == [
        {"value": "A", "count": 2, "proportion": 0.5},
        {"value": "B", "count": 2, "proportion": 0.5},
    ]
    # Closed-form adjusted Fisher-Pearson G1 and excess kurtosis G2 on [10,20,20,50]:
    # n=4, mean=25, m2=225, m3=3000, m4=110625 -> G1=sqrt(3)*(8/9), G2=26/9.
    skew_res = execute_internal_analytical_tool(
        tool_id="descriptive:skewness", parquet_path=pq, parameters={"column": "val"}
    )
    assert math.isclose(skew_res.values["skewness"], math.sqrt(3.0) * (8.0 / 9.0), abs_tol=_TOL)
    kurt_res = execute_internal_analytical_tool(
        tool_id="descriptive:kurtosis", parquet_path=pq, parameters={"column": "val"}
    )
    assert math.isclose(kurt_res.values["excess_kurtosis"], 26.0 / 9.0, abs_tol=_TOL)

    grp_res = execute_internal_analytical_tool(
        tool_id="descriptive:grouped_summary",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "val"},
    )
    assert grp_res.values["total_groups"] == 2
    assert grp_res.values["groups"][0]["group"] == "A"
    assert grp_res.values["groups"][0]["mean"] == pytest.approx(15.0, abs=_TOL)
    assert grp_res.values["groups"][0]["sum"] == pytest.approx(30.0, abs=_TOL)
    assert grp_res.values["groups"][1]["group"] == "B"
    assert grp_res.values["groups"][1]["mean"] == pytest.approx(35.0, abs=_TOL)
    assert grp_res.values["groups"][1]["sum"] == pytest.approx(70.0, abs=_TOL)

    uni_num = execute_internal_analytical_tool(
        tool_id="eda:univariate", parquet_path=pq, parameters={"column": "val", "bins": 4}
    )
    assert uni_num.values["kind"] == "numeric"
    assert uni_num.values["summary"]["mean"] == pytest.approx(25.0, abs=_TOL)
    assert uni_num.values["histogram_counts"] == [1, 2, 0, 1]
    assert uni_num.values["histogram_edges"] == [10.0, 20.0, 30.0, 40.0, 50.0]
    uni_cat = execute_internal_analytical_tool(
        tool_id="eda:univariate", parquet_path=pq, parameters={"column": "cat"}
    )
    assert uni_cat.values["kind"] == "categorical"
    assert uni_cat.values["cardinality"] == 3
    assert uni_cat.values["truncated"] is False
    assert uni_cat.values["top_values"][0] == {"value": "x", "count": 2}

    biv = execute_internal_analytical_tool(
        tool_id="eda:bivariate",
        parquet_path=pq,
        parameters={"x_column": "val", "y_column": "val2"},
    )
    assert math.isclose(biv.values["pearson_r"], 1.0, abs_tol=_TOL)
    assert math.isclose(biv.values["spearman_rho"], 1.0, abs_tol=_TOL)
    assert any(w.code == "CORRELATION_NOT_CAUSATION" for w in biv.warnings)

    ct = execute_internal_analytical_tool(
        tool_id="eda:cross_tabulation",
        parquet_path=pq,
        parameters={"row_column": "grp", "column_column": "cat"},
    )
    assert ct.values["total_count"] == 4
    assert ct.values["table"] == [
        {"row_label": "A", "counts": {"x": 1, "y": 1, "z": 0}},
        {"row_label": "B", "counts": {"x": 1, "y": 0, "z": 1}},
    ]

    gc = execute_internal_analytical_tool(
        tool_id="eda:grouped_comparison",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "val"},
    )
    assert gc.values["total_groups"] == 2
    assert gc.values["groups"][0]["mean"] == pytest.approx(15.0, abs=_TOL)
    assert gc.values["groups"][1]["mean"] == pytest.approx(35.0, abs=_TOL)

    cm = execute_internal_analytical_tool(
        tool_id="eda:correlation_matrix",
        parquet_path=pq,
        parameters={"columns": ["val", "val2"], "method": "spearman"},
    )
    assert math.isclose(cm.values["matrix"]["val"]["val"], 1.0, abs_tol=_TOL)
    assert math.isclose(cm.values["matrix"]["val2"]["val2"], 1.0, abs_tol=_TOL)
    assert math.isclose(cm.values["matrix"]["val"]["val2"], 1.0, abs_tol=_TOL)
    assert math.isclose(cm.values["matrix"]["val2"]["val"], 1.0, abs_tol=_TOL)
    assert any(w.code == "CORRELATION_NOT_CAUSATION" for w in cm.warnings)

    dc = execute_internal_analytical_tool(
        tool_id="eda:distribution_comparison",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "val"},
    )
    assert dc.values["total_groups"] == 2
    assert dc.values["truncated"] is False
    assert dc.values["groups"][0]["min"] == pytest.approx(10.0, abs=_TOL)
    assert dc.values["groups"][0]["max"] == pytest.approx(20.0, abs=_TOL)
    assert dc.values["groups"][1]["min"] == pytest.approx(20.0, abs=_TOL)
    assert dc.values["groups"][1]["max"] == pytest.approx(50.0, abs=_TOL)

    gk = execute_internal_analytical_tool(
        tool_id="business:grouped_kpis",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "rev"},
    )
    assert gk.values["groups"][0]["sum"] == pytest.approx(300.0, abs=_TOL)
    assert gk.values["groups"][0]["count"] == 2
    assert gk.values["groups"][1]["sum"] == pytest.approx(50.0, abs=_TOL)
    assert gk.values["groups"][1]["count"] == 2

    gr = execute_internal_analytical_tool(
        tool_id="business:growth_rate",
        parquet_path=pq,
        parameters={"period_column": "period", "value_column": "rev"},
    )
    assert gr.values["items"][0]["growth_rate"] is None
    assert gr.values["items"][1]["growth_rate"] == pytest.approx(1.0, abs=_TOL)
    assert gr.values["items"][2]["growth_rate"] == pytest.approx(-1.0, abs=_TOL)
    # Zero prior period (2026-03 rev = 0) yields None + explanation
    assert gr.values["items"][3]["growth_rate"] is None
    assert any(u.metric_name == "growth_rate:2026-04" for u in gr.undefined_explanations)

    tr = execute_internal_analytical_tool(
        tool_id="business:trend_analysis",
        parquet_path=pq,
        parameters={"period_column": "period", "value_column": "rev", "base_period": "2026-01"},
    )
    assert tr.values["items"][0]["index"] == pytest.approx(100.0, abs=_TOL)
    assert tr.values["items"][1]["index"] == pytest.approx(200.0, abs=_TOL)
    assert tr.values["items"][2]["index"] == pytest.approx(0.0, abs=_TOL)
    assert tr.values["items"][3]["index"] == pytest.approx(50.0, abs=_TOL)

    prof = execute_internal_analytical_tool(
        tool_id="business:profitability",
        parquet_path=pq,
        parameters={"revenue_column": "rev", "cost_column": "cost"},
        expected_sha256=sha,
    )
    assert prof.values["total_revenue"] == pytest.approx(350.0, abs=_TOL)
    assert prof.values["total_cost"] == pytest.approx(205.0, abs=_TOL)
    assert prof.values["gross_profit"] == pytest.approx(145.0, abs=_TOL)
    assert prof.values["profit_margin"] == pytest.approx(145.0 / 350.0, abs=_TOL)

    captured = capsys.readouterr()
    assert sentinel not in captured.out and sentinel not in captured.err


def test_edge_cases_null_constant_nonfinite_and_zero_denominators(tmp_path: Path) -> None:
    """Undefined metrics return None + explanation; never fabricate zero or emit NaN/Inf."""
    df = pd.DataFrame(
        {
            "all_null": pd.Series([None, None, None], dtype="float64"),
            "const": [5.0, 5.0, 5.0],
            "single": [42.0, None, None],
            "with_inf": [1.0, float("inf"), 3.0],
            "zero_rev": [0.0, 0.0, 0.0],
            "cost": [10.0, 20.0, 30.0],
            "period": ["p1", "p2", "p3"],
        }
    )
    pq, _sha = _write_pq(tmp_path, df, "edges.parquet")

    null_sum = execute_internal_analytical_tool(
        tool_id="descriptive:summary", parquet_path=pq, parameters={"column": "all_null"}
    )
    assert null_sum.values["mean"] is None and null_sum.valid_sample_count == 0
    assert len(null_sum.undefined_explanations) > 0

    single_var = execute_internal_analytical_tool(
        tool_id="descriptive:variance",
        parquet_path=pq,
        parameters={"column": "single", "ddof": 1},
    )
    assert single_var.values["variance"] is None

    const_skew = execute_internal_analytical_tool(
        tool_id="descriptive:skewness", parquet_path=pq, parameters={"column": "const"}
    )
    assert const_skew.values["skewness"] is None

    const_r = execute_internal_analytical_tool(
        tool_id="correlation:pearson",
        parquet_path=pq,
        parameters={"x_column": "const", "y_column": "with_inf"},
    )
    assert const_r.values["pearson_r"] is None

    inf_mean = execute_internal_analytical_tool(
        tool_id="descriptive:mean", parquet_path=pq, parameters={"column": "with_inf"}
    )
    assert inf_mean.values["mean"] == pytest.approx(2.0, abs=_TOL)

    zero_prof = execute_internal_analytical_tool(
        tool_id="business:profitability",
        parquet_path=pq,
        parameters={"revenue_column": "zero_rev", "cost_column": "cost"},
    )
    assert zero_prof.values["profit_margin"] is None

    zero_trend = execute_internal_analytical_tool(
        tool_id="business:trend_analysis",
        parquet_path=pq,
        parameters={"period_column": "period", "value_column": "zero_rev"},
    )
    assert zero_trend.values["items"][0]["index"] is None

    # Non-finite paired row excluded from profitability without contaminating totals.
    inf_prof_df = pd.DataFrame(
        {"rev": [100.0, float("inf"), 50.0], "cost": [40.0, 10.0, float("nan")]}
    )
    pq_inf_prof, _ = _write_pq(tmp_path, inf_prof_df, "inf_prof.parquet")
    inf_prof = execute_internal_analytical_tool(
        tool_id="business:profitability",
        parquet_path=pq_inf_prof,
        parameters={"revenue_column": "rev", "cost_column": "cost"},
    )
    assert inf_prof.valid_sample_count == 1
    assert inf_prof.values["total_revenue"] == pytest.approx(100.0, abs=_TOL)
    assert inf_prof.values["total_cost"] == pytest.approx(40.0, abs=_TOL)
    assert inf_prof.values["profit_margin"] == pytest.approx(0.6, abs=_TOL)

    # Spearman correlation with average-rank ties:
    # x=[1,2,2,4] -> ranks [1, 2.5, 2.5, 4] (dev: [-1.5, 0, 0, 1.5])
    # y=[10,20,30,40] -> ranks [1, 2, 3, 4] (dev: [-1.5, -0.5, 0.5, 1.5])
    # sum(dx*dy) = 4.5, sum(dx^2) = 4.5, sum(dy^2) = 5.0 -> rho = 4.5 / sqrt(22.5) = sqrt(0.9)
    tie_df = pd.DataFrame({"x": [1.0, 2.0, 2.0, 4.0], "y": [10.0, 20.0, 30.0, 40.0]})
    pq_tie, _ = _write_pq(tmp_path, tie_df, "ties.parquet")
    tie_sp = execute_internal_analytical_tool(
        tool_id="correlation:spearman",
        parquet_path=pq_tie,
        parameters={"x_column": "x", "y_column": "y"},
    )
    assert math.isclose(tie_sp.values["spearman_rho"], 4.5 / math.sqrt(22.5), abs_tol=_TOL)
    assert any(w.code == "CORRELATION_NOT_CAUSATION" for w in tie_sp.warnings)


def test_high_cardinality_truncation_and_strict_bounds(tmp_path: Path) -> None:
    """Verify mode, frequency, group, period, and crosstab limits plus NaN quantile refusal."""
    n = 150
    df = pd.DataFrame(
        {
            "uniq": [f"k_{i:03d}" for i in range(n)],
            "period": [f"2026-{i:03d}" for i in range(n)],
            "val": [float(i) for i in range(n)],
            "label": ["a" if i % 2 == 0 else "b" for i in range(n)],
        }
    )
    pq, _ = _write_pq(tmp_path, df, "high_card.parquet")

    # Mode on 150 tied unique values caps output at 100 and warns non-dismissibly.
    mode_hc = execute_internal_analytical_tool(
        tool_id="descriptive:mode", parquet_path=pq, parameters={"column": "uniq"}
    )
    assert mode_hc.values["total_modes"] == 150
    assert mode_hc.values["modes_truncated"] is True
    assert len(mode_hc.values["modes"]) == 100
    assert any(w.code == "MODES_TRUNCATED" and w.non_dismissible for w in mode_hc.warnings)
    assert any(w.code == "MULTIMODAL_TIE" and w.non_dismissible for w in mode_hc.warnings)

    # Distribution comparison truncates groups and emits GROUPS_TRUNCATED.
    dc_hc = execute_internal_analytical_tool(
        tool_id="eda:distribution_comparison",
        parquet_path=pq,
        parameters={"group_column": "uniq", "value_column": "val", "max_groups": 5},
    )
    assert dc_hc.values["total_groups"] == 150
    assert dc_hc.values["truncated"] is True
    assert len(dc_hc.values["groups"]) == 5
    assert any(w.code == "GROUPS_TRUNCATED" for w in dc_hc.warnings)

    # Categorical univariate truncates top values and warns.
    uni_hc = execute_internal_analytical_tool(
        tool_id="eda:univariate",
        parquet_path=pq,
        parameters={"column": "uniq", "top_n": 10},
    )
    assert uni_hc.values["truncated"] is True
    assert len(uni_hc.values["top_values"]) == 10
    assert any(w.code == "TOP_VALUES_TRUNCATED" for w in uni_hc.warnings)

    # Trend analysis truncates periods and emits PERIODS_TRUNCATED.
    tr_hc = execute_internal_analytical_tool(
        tool_id="business:trend_analysis",
        parquet_path=pq,
        parameters={"period_column": "period", "value_column": "val", "max_periods": 4},
    )
    assert tr_hc.values["total_periods"] == 150
    assert tr_hc.values["truncated"] is True
    assert len(tr_hc.values["items"]) == 4
    assert any(w.code == "PERIODS_TRUNCATED" for w in tr_hc.warnings)

    # Cross-tabulation rejects cardinality above max_categories.
    with pytest.raises(ValidationAppError, match="exceeds max_categories"):
        execute_internal_analytical_tool(
            tool_id="eda:cross_tabulation",
            parquet_path=pq,
            parameters={"row_column": "uniq", "column_column": "label", "max_categories": 5},
        )

    # Non-numeric value column rejected by growth_rate instead of silent coercion.
    with pytest.raises(ValidationAppError, match="must be numeric"):
        execute_internal_analytical_tool(
            tool_id="business:growth_rate",
            parquet_path=pq,
            parameters={"period_column": "period", "value_column": "label"},
        )

    # NaN quantile cannot bypass [0.0, 1.0] validation.
    with pytest.raises(ValidationAppError, match="Invalid parameters"):
        execute_internal_analytical_tool(
            tool_id="descriptive:quantiles",
            parquet_path=pq,
            parameters={"column": "val", "quantiles": [float("nan")]},
        )

    # Frequency with include_null=False excludes nulls from proportion denominator.
    f_df = pd.DataFrame({"c": ["x", "x", "y", None]})
    pq_f, _ = _write_pq(tmp_path, f_df, "freq_null.parquet")
    f_res = execute_internal_analytical_tool(
        tool_id="descriptive:frequency",
        parquet_path=pq_f,
        parameters={"column": "c", "include_null": False},
    )
    assert f_res.valid_sample_count == 3
    assert f_res.values["items"] == [
        {"value": "x", "count": 2, "proportion": pytest.approx(2.0 / 3.0, abs=_TOL)},
        {"value": "y", "count": 1, "proportion": pytest.approx(1.0 / 3.0, abs=_TOL)},
    ]


def test_security_conditional_v1_blocked_integrity_and_bounds(tmp_path: Path) -> None:
    """Conditional V1 tools, SHA mismatch, bad params, and oversized bounds fail closed."""
    df = pd.DataFrame({"x": [1.0, 2.0, 3.0], "y": [4.0, 5.0, 6.0]})
    pq, _sha = _write_pq(tmp_path, df, "sec.parquet")

    for blocked in (
        "ml:unregistered_model",
        "custom:arbitrary_sql",
    ):
        with pytest.raises(ValidationAppError, match="disabled or outside"):
            execute_internal_analytical_tool(tool_id=blocked, parquet_path=pq, parameters={})

    for manual_only in (
        "business:contribution",
        "business:variance_analysis",
        "business:pareto_analysis",
        "statistics:ttest_independent",
        "statistics:chi_square",
        "regression:linear_simple",
        "regression:linear_multiple",
        "preprocessing:standard_scale",
        "ml:random_forest",
        "ml:kmeans",
        "ml:forecast_naive",
    ):
        assert is_core_mvp_analytical_tool(manual_only) is False
        assert is_manual_analytical_tool(manual_only) is True

    with pytest.raises(ArtifactIntegrityError):
        execute_internal_analytical_tool(
            tool_id="descriptive:mean",
            parquet_path=pq,
            parameters={"column": "x"},
            expected_sha256="f" * 64,
        )

    with pytest.raises(ValidationAppError, match="Invalid parameters"):
        execute_internal_analytical_tool(
            tool_id="descriptive:mean",
            parquet_path=pq,
            parameters={"column": "x", "extra_field": 123},
        )

    with pytest.raises(DatasetValidationError, match="exceeds analytical limit"):
        execute_internal_analytical_tool(
            tool_id="descriptive:mean",
            parquet_path=pq,
            parameters={"column": "x"},
            max_input_bytes=8,
        )

    with pytest.raises(ValidationAppError, match="exceeds maximum output size"):
        execute_internal_analytical_tool(
            tool_id="descriptive:summary",
            parquet_path=pq,
            parameters={"column": "x"},
            max_output_bytes=16,
        )


def test_large_dataset_100k_100_analytical_benchmark(tmp_path: Path) -> None:
    """Measure deterministic 100,000 x 100 Parquet analytical summary and correlation latency."""
    rng = np.random.default_rng(7)
    rows, cols = 100_000, 100
    data = {f"n{i:02d}": rng.normal(100.0, 15.0, size=rows) for i in range(cols - 1)}
    data["grp"] = rng.choice(["north", "south", "east", "west"], size=rows)
    pq, sha = _write_pq(tmp_path, pd.DataFrame(data), "bench_100k.parquet")

    tracemalloc.start()
    t0 = time.perf_counter()
    res = execute_internal_analytical_tool(
        tool_id="descriptive:summary",
        parquet_path=pq,
        parameters={"column": "n00"},
        expected_sha256=sha,
    )
    corr = execute_internal_analytical_tool(
        tool_id="correlation:pearson",
        parquet_path=pq,
        parameters={"x_column": "n00", "y_column": "n01"},
        expected_sha256=sha,
    )
    elapsed = time.perf_counter() - t0
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert res.valid_sample_count == rows
    assert corr.values["pearson_r"] is not None
    assert elapsed < 30.0
    assert peak < 1024 * 1024 * 1024
