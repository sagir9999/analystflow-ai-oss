"""Phase 6.3 tests: 10 manual-only Conditional V1 statistics:* tools (SciPy 1.18.1).

Uses independent hand-derived / rational exact known-answer values rather than comparing
exclusively against the same SciPy function used in production code. Covers:
- Exact registry inventory (MANUAL=42, CORE=24, P62=8, P63=10, AI_PLAN=24, AUTO=0,
  DISABLED=14, AI_DISABLED=32).
- All 10 tools across two-sided / less / greater alternatives, effect sizes, CI sidedness,
  exact vs asymptotic vs permutation branches, ties, zeros, missing/Inf, degenerate inputs.
- All mandatory statistical corrections (MWU auto threshold, Wilcoxon symmetry H0 &
  rank-biserial reversal, Shapiro-Wilk unavailable bounds, ANOVA non-substitution note,
  Fisher OR status without continuity correction, Chi-square Yates & Cramer's V disclosure).
- BENCH-005 synthetic survey fixture & live HTTP Gate G1 -> pending_gate / blocked + AI blocks.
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
_EXPECTED_PHASE_6_3 = frozenset(
    {
        "statistics:ttest_one_sample",
        "statistics:ttest_independent",
        "statistics:ttest_welch",
        "statistics:ttest_paired",
        "statistics:anova_one_way",
        "statistics:chi_square",
        "statistics:fisher_exact",
        "statistics:mann_whitney",
        "statistics:wilcoxon",
        "statistics:kruskal_wallis",
    }
)


def _write_pq(tmp_path: Path, df: pd.DataFrame, name: str = "stat.parquet") -> tuple[Path, str]:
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
# 1. Exact Registry Inventory & AI Isolation
# ---------------------------------------------------------------------------


def test_phase63_inventory_and_ai_isolation() -> None:
    assert PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS == _EXPECTED_PHASE_6_3
    assert len(MANUAL_ENABLED_ANALYTICAL_TOOL_IDS) == 42
    assert len(CORE_MVP_ANALYTICAL_TOOL_IDS) == 24
    assert len(PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS) == 8
    assert len(PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS) == 10
    assert len(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 14
    assert len(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 32

    assert build_default_analytical_registry().list_tools(lifecycle=ToolLifecycle.ENABLED) == ()
    assert build_default_analytical_registry().list_ai_proposable_tools() == ()

    ai_plan_reg = build_ai_planning_registry()
    proposable_ids = {d.tool_id for d in ai_plan_reg.list_ai_proposable_tools()}
    assert proposable_ids == CORE_MVP_ANALYTICAL_TOOL_IDS
    assert proposable_ids.isdisjoint(PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS)

    for tool_id in sorted(PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS):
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


def test_remaining_14_conditional_v1_tools_still_blocked(tmp_path: Path) -> None:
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
# 2. Parametric Tests (Independent Hand-Derived Known Answers)
# ---------------------------------------------------------------------------


def test_ttest_one_sample_known_answers_and_ci_sidedness(tmp_path: Path) -> None:
    # [10, 12, 14, 16, 18]: mean=14, s=sqrt(10), SE=sqrt(2), df=4, t=2*sqrt(2)
    df = pd.DataFrame({"x": [10.0, 12.0, 14.0, 16.0, 18.0]})
    pq, sha = _write_pq(tmp_path, df, "t1.parquet")

    r_two = execute_internal_analytical_tool(
        tool_id="statistics:ttest_one_sample",
        parquet_path=pq,
        parameters={"column": "x", "population_mean": 10.0, "alpha": 0.05},
        expected_sha256=sha,
    )
    assert r_two.execution_status == ExecutionStatus.SUCCEEDED
    assert r_two.governance_status == "pending_gate"
    _assert_close(r_two.values["sample_mean"], 14.0)
    _assert_close(r_two.values["sample_std"], math.sqrt(10.0))
    _assert_close(r_two.values["statistic"], 2.0 * math.sqrt(2.0))
    _assert_close(r_two.values["df"], 4.0)
    _assert_close(r_two.values["effect_size"]["cohens_d"], 4.0 / math.sqrt(10.0))
    _assert_close(r_two.values["p_value"], 0.0474206556, tol=1e-6)
    assert r_two.values["confidence_interval"]["sidedness"] == "two-sided"
    assert r_two.values["confidence_interval"]["lower"] is not None
    assert r_two.values["confidence_interval"]["upper"] is not None
    assert "does not prove" in r_two.values["interpretation_note"].lower()

    r_gt = execute_internal_analytical_tool(
        tool_id="statistics:ttest_one_sample",
        parquet_path=pq,
        parameters={
            "column": "x",
            "population_mean": 10.0,
            "alternative": "greater",
        },
        expected_sha256=sha,
    )
    assert r_gt.values["confidence_interval"]["sidedness"] == "one-sided-lower"
    assert r_gt.values["confidence_interval"]["upper"] is None
    _assert_close(r_gt.values["p_value"], 0.0474206556 / 2.0, tol=1e-6)

    # Zero variance -> blocked
    pq_z, sha_z = _write_pq(tmp_path, pd.DataFrame({"x": [5.0, 5.0, 5.0]}), "t1_z.parquet")
    bz = execute_internal_analytical_tool(
        tool_id="statistics:ttest_one_sample",
        parquet_path=pq_z,
        parameters={"column": "x", "population_mean": 5.0},
        expected_sha256=sha_z,
    )
    assert bz.governance_status == "blocked"
    assert bz.validation.has_critical_failure is True


def test_ttest_independent_and_welch_known_answers_and_levene(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "grp": ["A"] * 4 + ["B"] * 4,
            "val": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "t2.parquet")

    # Equal variance: pooled var = 5/3, SE = sqrt(5/6), t = -4/sqrt(5/6), df = 6
    ri = execute_internal_analytical_tool(
        tool_id="statistics:ttest_independent",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha,
    )
    _assert_close(ri.values["statistic"], -4.0 / math.sqrt(5.0 / 6.0))
    _assert_close(ri.values["df"], 6.0)
    _assert_close(ri.values["effect_size"]["cohens_d"], -4.0 / math.sqrt(5.0 / 3.0))
    assert ri.values["diagnostics"]["variance_homogeneity"]["equal_variance_at_alpha"] is True

    # Welch on heteroscedastic sample: [1,2,3] vs [10,20,30]
    df_w = pd.DataFrame({"grp": ["A"] * 3 + ["B"] * 3, "val": [1.0, 2.0, 3.0, 10.0, 20.0, 30.0]})
    pq_w, sha_w = _write_pq(tmp_path, df_w, "tw.parquet")
    rw = execute_internal_analytical_tool(
        tool_id="statistics:ttest_welch",
        parquet_path=pq_w,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha_w,
    )
    se2 = 1.0 / 3.0 + 100.0 / 3.0
    expected_df = (se2**2) / (((1.0 / 3.0) ** 2) / 2.0 + ((100.0 / 3.0) ** 2) / 2.0)
    _assert_close(rw.values["statistic"], -18.0 / math.sqrt(se2))
    _assert_close(rw.values["df"], expected_df)
    assert rw.values["equal_var_assumed"] is False

    # Strongly unequal variances trigger Levene warning on equal-variance Student's t-test
    df_het = pd.DataFrame(
        {
            "grp": ["A"] * 6 + ["B"] * 6,
            "val": [10.0, 10.1, 10.0, 9.9, 10.0, 10.0, -50.0, 0.0, 50.0, 100.0, -100.0, 20.0],
        }
    )
    pq_h, sha_h = _write_pq(tmp_path, df_het, "thet.parquet")
    rh = execute_internal_analytical_tool(
        tool_id="statistics:ttest_independent",
        parquet_path=pq_h,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha_h,
    )
    assert any(w.code == "UNEQUAL_VARIANCE_DETECTED" for w in rh.warnings)


def test_ttest_paired_known_answers_and_duplicate_pair_id(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "pid": ["p1", "p2", "p3", "p4", "p5", "p6"],
            "x": [12.0, 15.0, 18.0, 21.0, 24.0, np.nan],
            "y": [10.0, 14.0, 15.0, 19.0, 22.0, 5.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "tp.parquet")
    # Complete diffs: [2, 1, 3, 2, 2], mean=2, s=sqrt(0.5), t=2*sqrt(10), dz=2*sqrt(2)
    rp = execute_internal_analytical_tool(
        tool_id="statistics:ttest_paired",
        parquet_path=pq,
        parameters={"column_x": "x", "column_y": "y", "pair_id_column": "pid"},
        expected_sha256=sha,
    )
    assert rp.values["n_pairs"] == 5
    assert rp.values["dropped_incomplete_pairs"] == 1
    _assert_close(rp.values["statistic"], 2.0 * math.sqrt(10.0))
    _assert_close(rp.values["effect_size"]["cohens_dz"], 2.0 * math.sqrt(2.0))

    # Duplicate pair_id rejected
    df_dup = pd.DataFrame({"pid": ["p1", "p1"], "x": [1.0, 2.0], "y": [0.0, 1.0]})
    pq_d, sha_d = _write_pq(tmp_path, df_dup, "tp_dup.parquet")
    with pytest.raises(ValidationAppError) as exc_dup:
        execute_internal_analytical_tool(
            tool_id="statistics:ttest_paired",
            parquet_path=pq_d,
            parameters={"column_x": "x", "column_y": "y", "pair_id_column": "pid"},
            expected_sha256=sha_d,
        )
    assert exc_dup.value.code == "DUPLICATE_PAIR_ID"


def test_anova_one_way_known_answers_and_no_kruskal_substitution(tmp_path: Path) -> None:
    # A=[1,2,3], B=[4,5,6], C=[7,8,9]: SS_B=54, SS_W=6, F=27, eta2=0.9, omega2=52/61
    df = pd.DataFrame(
        {
            "grp": ["A", "A", "A", "B", "B", "B", "C", "C", "C"],
            "val": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "anova.parquet")
    ra = execute_internal_analytical_tool(
        tool_id="statistics:anova_one_way",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha,
    )
    _assert_close(ra.values["ss_between"], 54.0)
    _assert_close(ra.values["ss_within"], 6.0)
    _assert_close(ra.values["statistic"], 27.0)
    _assert_close(ra.values["effect_size"]["eta_squared"], 0.9)
    _assert_close(ra.values["effect_size"]["omega_squared"], 52.0 / 61.0)

    # Heteroscedastic ANOVA emits warning explicitly clarifying KW != test of means
    df_het = pd.DataFrame(
        {
            "grp": ["A"] * 5 + ["B"] * 5 + ["C"] * 5,
            "val": [
                10.0,
                10.0,
                10.1,
                9.9,
                10.0,
                -40.0,
                0.0,
                40.0,
                80.0,
                -80.0,
                20.0,
                20.1,
                19.9,
                20.0,
                20.0,
            ],
        }
    )
    pq_h, sha_h = _write_pq(tmp_path, df_het, "anova_het.parquet")
    rh = execute_internal_analytical_tool(
        tool_id="statistics:anova_one_way",
        parquet_path=pq_h,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha_h,
    )
    hom_warn = next(w for w in rh.warnings if w.code == "HOMOGENEITY_ASSUMPTION_STRESSED")
    assert "not equality of population means" in hom_warn.message.lower()


# ---------------------------------------------------------------------------
# 3. Categorical Tests (Chi-Square & Fisher Exact)
# ---------------------------------------------------------------------------


def test_chi_square_yates_cramers_v_and_cochran_warning(tmp_path: Path) -> None:
    # [[30, 10], [10, 30]]: N=80, chi2_uncorr=20.0, chi2_yates=18.05, V=0.5
    rows = [("R1", "C1")] * 30 + [("R1", "C2")] * 10 + [("R2", "C1")] * 10 + [("R2", "C2")] * 30
    df = pd.DataFrame(rows, columns=["r", "c"])
    pq, sha = _write_pq(tmp_path, df, "chi2.parquet")

    r_plain = execute_internal_analytical_tool(
        tool_id="statistics:chi_square",
        parquet_path=pq,
        parameters={"row_column": "r", "column_column": "c", "yates_correction": False},
        expected_sha256=sha,
    )
    _assert_close(r_plain.values["statistic"], 20.0)
    _assert_close(r_plain.values["effect_size"]["cramers_v"], 0.5)
    assert r_plain.values["yates_correction_applied"] is False

    r_yates = execute_internal_analytical_tool(
        tool_id="statistics:chi_square",
        parquet_path=pq,
        parameters={"row_column": "r", "column_column": "c", "yates_correction": True},
        expected_sha256=sha,
    )
    _assert_close(r_yates.values["statistic"], 18.05)
    _assert_close(r_yates.values["chi2_uncorrected"], 20.0)
    _assert_close(r_yates.values["effect_size"]["cramers_v"], 0.5)
    assert r_yates.values["yates_correction_applied"] is True

    # Small counts trigger Cochran rule warning
    df_sm = pd.DataFrame(
        [("R1", "C1")] * 1 + [("R1", "C2")] * 4 + [("R2", "C1")] * 4 + [("R2", "C2")] * 1,
        columns=["r", "c"],
    )
    pq_s, sha_s = _write_pq(tmp_path, df_sm, "chi2_sm.parquet")
    rs = execute_internal_analytical_tool(
        tool_id="statistics:chi_square",
        parquet_path=pq_s,
        parameters={"row_column": "r", "column_column": "c"},
        expected_sha256=sha_s,
    )
    assert any(w.code == "EXPECTED_CELL_LT_5" for w in rs.warnings)


def test_fisher_exact_odds_ratio_statuses_and_shape_guard(tmp_path: Path) -> None:
    # [[1, 9], [11, 3]]: OR = 3/99 = 1/33; exact hypergeometric two-sided p from math.comb
    def _hyper_p(a: int, r1: int, r2: int, c1: int) -> float:
        n = r1 + r2
        return (math.comb(r1, a) * math.comb(r2, c1 - a)) / math.comb(n, c1)

    p_obs = _hyper_p(1, 10, 14, 12)
    expected_p = sum(
        _hyper_p(k, 10, 14, 12) for k in range(0, 11) if _hyper_p(k, 10, 14, 12) <= p_obs + 1e-15
    )
    df = pd.DataFrame(
        [("R1", "C1")] * 1 + [("R1", "C2")] * 9 + [("R2", "C1")] * 11 + [("R2", "C2")] * 3,
        columns=["r", "c"],
    )
    pq, sha = _write_pq(tmp_path, df, "fisher.parquet")
    rf = execute_internal_analytical_tool(
        tool_id="statistics:fisher_exact",
        parquet_path=pq,
        parameters={"row_column": "r", "column_column": "c"},
        expected_sha256=sha,
    )
    assert rf.values["odds_ratio_status"] == "finite"
    _assert_close(rf.values["odds_ratio"], 1.0 / 33.0)
    _assert_close(rf.values["p_value"], expected_p)

    # Zero diagonal -> odds_ratio = 0.0, status = "zero" (no silent continuity correction)
    df_zero = pd.DataFrame(
        [("R1", "C2")] * 5 + [("R2", "C1")] * 3 + [("R2", "C2")] * 4,
        columns=["r", "c"],
    )
    pq_z, sha_z = _write_pq(tmp_path, df_zero, "fisher_z.parquet")
    rz = execute_internal_analytical_tool(
        tool_id="statistics:fisher_exact",
        parquet_path=pq_z,
        parameters={"row_column": "r", "column_column": "c"},
        expected_sha256=sha_z,
    )
    assert rz.values["odds_ratio_status"] == "zero"
    assert rz.values["odds_ratio"] == 0.0

    # Zero off-diagonal -> odds_ratio = None, status = "infinite" (never Inf)
    df_inf = pd.DataFrame(
        [("R1", "C1")] * 5 + [("R2", "C1")] * 3 + [("R2", "C2")] * 4,
        columns=["r", "c"],
    )
    pq_i, sha_i = _write_pq(tmp_path, df_inf, "fisher_i.parquet")
    ri = execute_internal_analytical_tool(
        tool_id="statistics:fisher_exact",
        parquet_path=pq_i,
        parameters={"row_column": "r", "column_column": "c"},
        expected_sha256=sha_i,
    )
    assert ri.values["odds_ratio_status"] == "infinite"
    assert ri.values["odds_ratio"] is None

    # 3x2 table rejected strictly
    df_3x2 = pd.DataFrame(
        [("R1", "C1"), ("R2", "C2"), ("R3", "C1"), ("R1", "C2")],
        columns=["r", "c"],
    )
    pq_3, sha_3 = _write_pq(tmp_path, df_3x2, "fisher_3x2.parquet")
    with pytest.raises(ValidationAppError) as exc_s:
        execute_internal_analytical_tool(
            tool_id="statistics:fisher_exact",
            parquet_path=pq_3,
            parameters={"row_column": "r", "column_column": "c"},
            expected_sha256=sha_3,
        )
    assert exc_s.value.code == "CONTINGENCY_DIMENSION_LIMIT_EXCEEDED"


# ---------------------------------------------------------------------------
# 4. Non-Parametric Tests (MWU Threshold, Wilcoxon Symmetry/Ties, Kruskal)
# ---------------------------------------------------------------------------


def test_mann_whitney_exact_auto_threshold_and_reversal_orientation(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {"grp": ["A"] * 4 + ["B"] * 4, "val": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]}
    )
    pq, sha = _write_pq(tmp_path, df, "mwu.parquet")

    # Exact: n1=4, n2=4, no ties -> U1=0, r_rb=-1.0, p=2/C(8,4)=1/35
    r1 = execute_internal_analytical_tool(
        tool_id="statistics:mann_whitney",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "val", "group_1": "A", "group_2": "B"},
        expected_sha256=sha,
    )
    assert r1.values["method_used"] == "exact"
    _assert_close(r1.values["statistic"], 0.0)
    _assert_close(r1.values["effect_size"]["rank_biserial_r"], -1.0)
    _assert_close(r1.values["p_value"], 2.0 / math.comb(8, 4))
    assert any(w.code == "RANK_TEST_NOT_GENERAL_MEDIAN_TEST" for w in r1.warnings)

    # Reversed sample ordering negates rank-biserial r exactly
    r2 = execute_internal_analytical_tool(
        tool_id="statistics:mann_whitney",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "val", "group_1": "B", "group_2": "A"},
        expected_sha256=sha,
    )
    _assert_close(r2.values["statistic"], 16.0)
    _assert_close(r2.values["effect_size"]["rank_biserial_r"], 1.0)

    # Auto threshold check: n1=9, n2=9 (no ties) -> asymptotic; ties with n=4 -> asymptotic
    df_lg = pd.DataFrame({"grp": ["A"] * 9 + ["B"] * 9, "val": [float(i) for i in range(18)]})
    pq_lg, sha_lg = _write_pq(tmp_path, df_lg, "mwu_lg.parquet")
    rlg = execute_internal_analytical_tool(
        tool_id="statistics:mann_whitney",
        parquet_path=pq_lg,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha_lg,
    )
    assert rlg.values["method_used"] == "asymptotic"

    df_tie = pd.DataFrame(
        {"grp": ["A"] * 4 + ["B"] * 4, "val": [1.0, 2.0, 2.0, 3.0, 4.0, 5.0, 5.0, 6.0]}
    )
    pq_t, sha_t = _write_pq(tmp_path, df_tie, "mwu_tie.parquet")
    rt = execute_internal_analytical_tool(
        tool_id="statistics:mann_whitney",
        parquet_path=pq_t,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha_t,
    )
    assert rt.values["method_used"] == "asymptotic"
    assert rt.values["ties_present"] is True


def test_wilcoxon_symmetry_permutation_reversal_and_all_zero_block(tmp_path: Path) -> None:
    # Exact no-tie/no-zero: diffs = [1,2,3,4,5], W+=15, W-=0, p = 2 / 2^5 = 0.0625
    df = pd.DataFrame({"x": [11.0, 12.0, 13.0, 14.0, 15.0], "y": [10.0, 10.0, 10.0, 10.0, 10.0]})
    pq, sha = _write_pq(tmp_path, df, "wilc.parquet")
    r1 = execute_internal_analytical_tool(
        tool_id="statistics:wilcoxon",
        parquet_path=pq,
        parameters={"column_x": "x", "column_y": "y"},
        expected_sha256=sha,
    )
    assert r1.values["method_used"] == "exact"
    assert "symmetric about zero" in r1.values["null_hypothesis"]
    _assert_close(r1.values["effect_size"]["rank_biserial_r"], 1.0)
    _assert_close(r1.values["p_value"], 2.0 / 32.0)

    # Swapping (x, y) negates rank-biserial correlation exactly
    r2 = execute_internal_analytical_tool(
        tool_id="statistics:wilcoxon",
        parquet_path=pq,
        parameters={"column_x": "y", "column_y": "x"},
        expected_sha256=sha,
    )
    _assert_close(r2.values["effect_size"]["rank_biserial_r"], -1.0)

    # n <= 13 with ties/zeros triggers deterministic permutation branch
    df_perm = pd.DataFrame(
        {"x": [10.0, 12.0, 12.0, 14.0, 15.0, 16.0], "y": [10.0, 10.0, 10.0, 11.0, 12.0, 11.0]}
    )
    pq_p, sha_p = _write_pq(tmp_path, df_perm, "wilc_perm.parquet")
    rp = execute_internal_analytical_tool(
        tool_id="statistics:wilcoxon",
        parquet_path=pq_p,
        parameters={"column_x": "x", "column_y": "y"},
        expected_sha256=sha_p,
    )
    assert rp.values["method_used"] == "permutation"
    assert any(w.code == "TIES_OR_ZEROS_PRESENT" for w in rp.warnings)

    # All-zero differences -> blocked
    df_z = pd.DataFrame({"x": [5.0, 5.0, 5.0], "y": [5.0, 5.0, 5.0]})
    pq_z, sha_z = _write_pq(tmp_path, df_z, "wilc_z.parquet")
    bz = execute_internal_analytical_tool(
        tool_id="statistics:wilcoxon",
        parquet_path=pq_z,
        parameters={"column_x": "x", "column_y": "y"},
        expected_sha256=sha_z,
    )
    assert bz.governance_status == "blocked"
    assert bz.validation.has_critical_failure is True


def test_kruskal_wallis_known_answers_and_degenerate_block(tmp_path: Path) -> None:
    # A=[1,2,3], B=[4,5,6], C=[7,8,9]: H=7.2, df=2, eps^2 = (7.2-2)/6
    df = pd.DataFrame(
        {
            "grp": ["A", "A", "A", "B", "B", "B", "C", "C", "C"],
            "val": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "kw.parquet")
    rk = execute_internal_analytical_tool(
        tool_id="statistics:kruskal_wallis",
        parquet_path=pq,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha,
    )
    _assert_close(rk.values["statistic"], 7.2)
    _assert_close(rk.values["effect_size"]["epsilon_squared"], 5.2 / 6.0)
    assert any(w.code == "RANK_TEST_NOT_GENERAL_MEDIAN_TEST" for w in rk.warnings)
    assert any(w.code == "SMALL_GROUP_CHI2_APPROX" for w in rk.warnings)

    # All tied -> blocked
    df_t = pd.DataFrame({"grp": ["A", "A", "B", "B"], "val": [3.0, 3.0, 3.0, 3.0]})
    pq_t, sha_t = _write_pq(tmp_path, df_t, "kw_t.parquet")
    bt = execute_internal_analytical_tool(
        tool_id="statistics:kruskal_wallis",
        parquet_path=pq_t,
        parameters={"group_column": "grp", "value_column": "val"},
        expected_sha256=sha_t,
    )
    assert bt.governance_status == "blocked"


def test_shapiro_unavailable_above_5000_without_false_scipy_claim(tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    df = pd.DataFrame({"x": rng.normal(loc=50.0, scale=10.0, size=5050)})
    pq, sha = _write_pq(tmp_path, df, "shapiro_5050.parquet")
    res = execute_internal_analytical_tool(
        tool_id="statistics:ttest_one_sample",
        parquet_path=pq,
        parameters={"column": "x", "population_mean": 50.0},
        expected_sha256=sha,
    )
    diag = res.values["diagnostics"]["normality"][0]
    assert diag["status"] == "unavailable"
    assert diag["p_value"] is None
    assert "3 <= n <= 5000" in diag["reason"]
    # Non-significant result must not claim H0 is proved
    assert "does not prove" in res.values["interpretation_note"].lower()


# ---------------------------------------------------------------------------
# 5. BENCH-005 Synthetic Survey Fixture & Live HTTP Gate G1 Governance Test
# ---------------------------------------------------------------------------


def _make_settings(tmp_path: Path) -> Settings:
    runtime_root = tmp_path / "p63_http"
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
        backend_port=18993,
        frontend_url="http://127.0.0.1:18998",
        cors_allowed_origins=["http://127.0.0.1:18998"],
    )


def test_bench_005_http_g1_governance_and_inventory(tmp_path: Path) -> None:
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
            json={"name": "BENCH-005 Survey Project", "business_objective": "Hypothesis tests"},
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

        # Synthetic survey dataset (BENCH-005 inline fixture)
        buf = io.BytesIO()
        pd.DataFrame(
            {
                "segment": ["Enterprise"] * 6 + ["SMB"] * 6,
                "score": [8.0, 9.0, 8.5, 9.5, 8.8, 9.2, 5.0, 6.0, 5.5, 6.5, 5.2, 5.8],
                "recommend": (["Yes"] * 5 + ["No"] * 1 + ["Yes"] * 2 + ["No"] * 4),
            }
        ).to_csv(buf, index=False)
        up = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=h1,
            files={"file": ("survey.csv", buf.getvalue(), "text/csv")},
        )
        assert up.status_code == 201, up.text
        ds_id = up.json()["id"]
        vers = client.get(f"/api/v1/datasets/{ds_id}/versions", headers=h1).json()["items"]
        v1_id = next(v["id"] for v in vers if v["version_number"] == 1)

        # Tool discovery reports 42 manual / 14 disabled / 0 AI
        tools_body = client.get("/api/v1/analytical-tools", headers=h1).json()
        assert tools_body["core_mvp_manual_count"] == 42
        assert tools_body["conditional_v1_disabled_count"] == 14
        assert tools_body["ai_enabled_count"] == 0

        schema_resp = client.get(
            "/api/v1/analytical-tools/statistics:ttest_welch/schema", headers=h1
        )
        assert schema_resp.status_code == 200
        assert schema_resp.json()["available_for_manual_plans"] is True
        assert schema_resp.json()["enabled_for_ai_agents"] is False

        # Create manual plan combining Welch t-test & Fisher exact
        plan_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "BENCH-005 Survey Hypothesis Plan",
                "objective": "Compare Enterprise vs SMB satisfaction and recommendation rates",
                "steps": [
                    {
                        "step_key": "welch",
                        "tool_id": "statistics:ttest_welch",
                        "parameters": {"group_column": "segment", "value_column": "score"},
                    },
                    {
                        "step_key": "fisher",
                        "tool_id": "statistics:fisher_exact",
                        "parameters": {"row_column": "segment", "column_column": "recommend"},
                    },
                ],
            },
        )
        assert plan_resp.status_code == 201, plan_resp.text
        pv_id = plan_resp.json()["active_version"]["id"]
        pv_hash = plan_resp.json()["active_version"]["canonical_hash"]

        # Gate G1 review & explicit approval
        g1 = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Approve manual BENCH-005 hypothesis tests"},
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
        by_tool = {r["tool_id"]: r for r in results}
        assert set(by_tool.keys()) == {"statistics:ttest_welch", "statistics:fisher_exact"}
        for r in by_tool.values():
            assert r["governance_status"] == "pending_gate"
            assert len(r["result_sha256"]) == 64
        assert by_tool["statistics:ttest_welch"]["values"]["reject_null"] is True
        assert by_tool["statistics:fisher_exact"]["values"]["odds_ratio_status"] == "finite"
