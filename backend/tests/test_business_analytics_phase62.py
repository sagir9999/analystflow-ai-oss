"""Phase 6.2 tests: 8 zero-dependency Conditional V1 business:* tools (manual-only).

Covers:
- Registry inventory: 32 manual (24 Core MVP + 8 Phase 6.2), 24 AI-proposable, 0 default AI
  enabled, 24 remaining disabled Conditional V1 tools, 32 AI-blocked Conditional V1 tools.
- Independent textbook known-answer parity (<= 1e-10) for all 8 tools.
- BENCH-003 (multi-segment sales/variance) & BENCH-004 (multi-period financial statements).
- Edge cases: zero/negative denominators, mixed signs, negative contribution/pareto blocks,
  missing/non-finite values, duplicate periods/line items, missing base line/period,
  inconsistent units, average vs ending balance basis, favorability direction, truncation,
  invalid types, and extra/invalid parameters.
- Governance & HTTP end-to-end: manual G1 approval required before execution, pending_gate vs
  blocked persistence, AI planning & gateway strictly block all 8 Phase 6.2 tools, cross-tenant
  isolation (404), and SHA-256 artifact integrity.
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

_TOL = 1e-10
_EXPECTED_PHASE_6_2 = frozenset(
    {
        "business:contribution",
        "business:pareto_analysis",
        "business:horizontal_analysis",
        "business:common_size",
        "business:variance_analysis",
        "business:liquidity_ratios",
        "business:solvency_ratios",
        "business:efficiency_ratios",
    }
)


def _write_pq(tmp_path: Path, df: pd.DataFrame, name: str = "biz.parquet") -> tuple[Path, str]:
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
# 1. Registry, Eligibility & AI Isolation
# ---------------------------------------------------------------------------


def test_phase62_inventory_and_ai_isolation() -> None:
    assert PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS == _EXPECTED_PHASE_6_2
    assert len(CORE_MVP_ANALYTICAL_TOOL_IDS) == 24
    assert len(MANUAL_ENABLED_ANALYTICAL_TOOL_IDS) == 45
    assert len(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 11
    assert len(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 32

    assert build_default_analytical_registry().list_tools(lifecycle=ToolLifecycle.ENABLED) == ()
    assert build_default_analytical_registry().list_ai_proposable_tools() == ()

    ai_plan_reg = build_ai_planning_registry()
    proposable_ids = {d.tool_id for d in ai_plan_reg.list_ai_proposable_tools()}
    assert proposable_ids == CORE_MVP_ANALYTICAL_TOOL_IDS
    assert proposable_ids.isdisjoint(PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS)

    # All 8 Phase 6.2 tools allowed manually, strictly denied for AI planning & gateway.
    for tool_id in sorted(PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS):
        assert is_manual_analytical_tool(tool_id) is True
        assert is_core_mvp_analytical_tool(tool_id) is False
        assert tool_id in AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS

        draft = StructuredPlanDraft(
            summary=f"Attempt unauthorized AI proposal for {tool_id}",
            steps=(
                StructuredToolProposal(
                    step_id="s1",
                    tool_id=tool_id,
                    tool_version="1.0.0",
                    parameters={},
                    depends_on=(),
                    rationale="Should be rejected by AI governance.",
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
                    columns=({"name": "amount", "dtype": "DOUBLE"},),
                    column_types={"amount": "DOUBLE"},
                    row_count=10,
                    column_count=1,
                    profile_summary=None,
                ),
            )
        assert exc_info.value.code == "TOOL_NOT_AVAILABLE"


def test_remaining_24_conditional_v1_tools_still_blocked(tmp_path: Path) -> None:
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
# 2. Exact Textbook Known-Answer Parity for All 8 Tools
# ---------------------------------------------------------------------------


def test_business_contribution_known_answers_and_edge_cases(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "segment": ["North", "South", "East", "North"],
            "revenue": [300.0, 200.0, 300.0, 200.0],
            "currency": ["USD", "USD", "USD", "USD"],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "contrib.parquet")

    res = execute_internal_analytical_tool(
        tool_id="business:contribution",
        parquet_path=pq,
        parameters={
            "category_column": "segment",
            "value_column": "revenue",
            "unit": "USD",
            "unit_column": "currency",
        },
        expected_sha256=sha,
    )
    assert res.execution_status == ExecutionStatus.SUCCEEDED
    assert res.governance_status == "pending_gate"
    assert res.values["unit"] == "USD"
    _assert_close(res.values["total_value"], 1000.0)
    by_cat = {item["category"]: item for item in res.values["items"]}
    _assert_close(by_cat["North"]["value"], 500.0)
    _assert_close(by_cat["North"]["contribution_share"], 0.5)
    _assert_close(by_cat["North"]["contribution_pct"], 50.0)
    _assert_close(by_cat["East"]["contribution_share"], 0.3)
    _assert_close(by_cat["South"]["contribution_share"], 0.2)

    # Negative values blocked when allow_negative_values=False (default)
    df_neg = pd.DataFrame({"segment": ["A", "B"], "revenue": [120.0, -20.0]})
    pq_neg, sha_neg = _write_pq(tmp_path, df_neg, "contrib_neg.parquet")
    blocked = execute_internal_analytical_tool(
        tool_id="business:contribution",
        parquet_path=pq_neg,
        parameters={"category_column": "segment", "value_column": "revenue"},
        expected_sha256=sha_neg,
    )
    assert blocked.governance_status == "blocked"
    assert blocked.validation.has_critical_failure is True
    assert any(w.code == "NEGATIVE_VALUES_DISALLOWED" for w in blocked.warnings)
    assert all(item["contribution_share"] is None for item in blocked.values["items"])

    # Mixed signs allowed explicitly -> emits non-dismissible warning, shares sum to 1.0
    allowed = execute_internal_analytical_tool(
        tool_id="business:contribution",
        parquet_path=pq_neg,
        parameters={
            "category_column": "segment",
            "value_column": "revenue",
            "allow_negative_values": True,
        },
        expected_sha256=sha_neg,
    )
    assert allowed.governance_status == "pending_gate"
    assert any(w.code == "MIXED_SIGN_CONTRIBUTION" for w in allowed.warnings)
    by_cat_neg = {item["category"]: item for item in allowed.values["items"]}
    _assert_close(by_cat_neg["A"]["contribution_share"], 1.2)
    _assert_close(by_cat_neg["B"]["contribution_share"], -0.2)

    # Zero total -> undefined explanation, never NaN/Inf
    df_zero = pd.DataFrame({"segment": ["A", "B"], "revenue": [50.0, -50.0]})
    pq_zero, sha_zero = _write_pq(tmp_path, df_zero, "contrib_zero.parquet")
    zres = execute_internal_analytical_tool(
        tool_id="business:contribution",
        parquet_path=pq_zero,
        parameters={
            "category_column": "segment",
            "value_column": "revenue",
            "allow_negative_values": True,
        },
        expected_sha256=sha_zero,
    )
    assert zres.values["total_value"] == 0.0
    assert any(u.metric_name == "contribution_share" for u in zres.undefined_explanations)
    assert all(item["contribution_share"] is None for item in zres.values["items"])

    # Truncation warning
    df_many = pd.DataFrame({"segment": [f"S{i}" for i in range(6)], "revenue": [10.0] * 6})
    pq_many, sha_many = _write_pq(tmp_path, df_many, "contrib_many.parquet")
    tres = execute_internal_analytical_tool(
        tool_id="business:contribution",
        parquet_path=pq_many,
        parameters={"category_column": "segment", "value_column": "revenue", "max_categories": 3},
        expected_sha256=sha_many,
    )
    assert tres.values["truncated"] is True
    assert len(tres.values["items"]) == 3
    assert any(w.code == "CATEGORIES_TRUNCATED" for w in tres.warnings)


def test_business_pareto_known_answers_tie_break_and_block(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "sku": ["B", "A", "C", "D"],
            "sales": [400.0, 400.0, 150.0, 50.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "pareto.parquet")

    res = execute_internal_analytical_tool(
        tool_id="business:pareto_analysis",
        parquet_path=pq,
        parameters={"category_column": "sku", "value_column": "sales", "pareto_threshold": 0.8},
        expected_sha256=sha,
    )
    assert res.governance_status == "pending_gate"
    items = res.values["items"]
    # Deterministic tie-break: A precedes B when both equal 400.0
    assert [i["category"] for i in items] == ["A", "B", "C", "D"]
    assert res.values["threshold_category_count"] == 2
    _assert_close(items[0]["share"], 0.4)
    _assert_close(items[0]["cumulative_share"], 0.4)
    assert items[0]["in_vital_few"] is True
    _assert_close(items[1]["cumulative_share"], 0.8)
    assert items[1]["in_vital_few"] is True
    _assert_close(items[2]["cumulative_share"], 0.95)
    assert items[2]["in_vital_few"] is False
    _assert_close(items[3]["cumulative_share"], 1.0)

    # Negative value blocks Pareto ranking critically
    df_neg = pd.DataFrame({"sku": ["A", "B"], "sales": [100.0, -10.0]})
    pq_neg, sha_neg = _write_pq(tmp_path, df_neg, "pareto_neg.parquet")
    bres = execute_internal_analytical_tool(
        tool_id="business:pareto_analysis",
        parquet_path=pq_neg,
        parameters={"category_column": "sku", "value_column": "sales"},
        expected_sha256=sha_neg,
    )
    assert bres.governance_status == "blocked"
    assert bres.validation.has_critical_failure is True
    assert any(w.code == "NEGATIVE_PARETO_VALUE" for w in bres.warnings)


def test_business_horizontal_analysis_ordering_and_guards(tmp_path: Path) -> None:
    # Deliberately shuffled period order + zero prior period
    df = pd.DataFrame(
        {
            "period": ["2025-Q1", "2024-Q1", "2024-Q2", "2024-Q3"],
            "line_item": ["Revenue", "Revenue", "Revenue", "Revenue"],
            "amount": [200.0, 100.0, 0.0, 150.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "horiz.parquet")
    res = execute_internal_analytical_tool(
        tool_id="business:horizontal_analysis",
        parquet_path=pq,
        parameters={
            "period_column": "period",
            "value_column": "amount",
            "line_item_column": "line_item",
            "base_period": "2024-Q1",
            "unit": "USD",
        },
        expected_sha256=sha,
    )
    assert res.governance_status == "pending_gate"
    rows = res.values["series"][0]["periods"]
    assert [r["period"] for r in rows] == ["2024-Q1", "2024-Q2", "2024-Q3", "2025-Q1"]
    _assert_close(rows[1]["change_vs_prior"], -100.0)
    _assert_close(rows[1]["pct_change_vs_prior"], -100.0)
    # Prior is zero for 2024-Q3 -> null pct_change_vs_prior + warning
    assert rows[2]["pct_change_vs_prior"] is None
    _assert_close(rows[2]["pct_change_vs_base"], 50.0)
    _assert_close(rows[3]["pct_change_vs_base"], 100.0)
    assert any(w.code == "ZERO_DENOMINATOR" for w in res.warnings)

    # Duplicate period rejected strictly
    df_dup = pd.DataFrame(
        {"period": ["2024-Q1", "2024-Q1"], "line_item": ["Revenue", "Revenue"], "amount": [10, 20]}
    )
    pq_dup, sha_dup = _write_pq(tmp_path, df_dup, "horiz_dup.parquet")
    with pytest.raises(ValidationAppError) as exc_dup:
        execute_internal_analytical_tool(
            tool_id="business:horizontal_analysis",
            parquet_path=pq_dup,
            parameters={
                "period_column": "period",
                "value_column": "amount",
                "line_item_column": "line_item",
            },
            expected_sha256=sha_dup,
        )
    assert exc_dup.value.code == "DUPLICATE_PERIODS"

    # Missing base_period rejected
    with pytest.raises(ValidationAppError) as exc_bp:
        execute_internal_analytical_tool(
            tool_id="business:horizontal_analysis",
            parquet_path=pq,
            parameters={
                "period_column": "period",
                "value_column": "amount",
                "base_period": "2020-Q1",
                "line_item_column": "line_item",
            },
            expected_sha256=sha,
        )
    assert exc_bp.value.code == "BASE_PERIOD_NOT_FOUND"

    # Negative prior/base denominator emits explicit abs(denominator) warning; zero base explained
    df_neg_h = pd.DataFrame(
        {
            "period": ["2024-Q1", "2024-Q2"],
            "amount": [-100.0, -50.0],
        }
    )
    pq_neg_h, sha_neg_h = _write_pq(tmp_path, df_neg_h, "horiz_neg.parquet")
    res_neg_h = execute_internal_analytical_tool(
        tool_id="business:horizontal_analysis",
        parquet_path=pq_neg_h,
        parameters={"period_column": "period", "value_column": "amount", "base_period": "2024-Q1"},
        expected_sha256=sha_neg_h,
    )
    _assert_close(res_neg_h.values["series"][0]["periods"][1]["pct_change_vs_prior"], 50.0)
    assert any(w.code == "NEGATIVE_BASELINE_DENOMINATOR" for w in res_neg_h.warnings)

    df_zbase = pd.DataFrame({"period": ["2024-Q1", "2024-Q2"], "amount": [0.0, 40.0]})
    pq_zb, sha_zb = _write_pq(tmp_path, df_zbase, "horiz_zbase.parquet")
    res_zb = execute_internal_analytical_tool(
        tool_id="business:horizontal_analysis",
        parquet_path=pq_zb,
        parameters={"period_column": "period", "value_column": "amount", "base_period": "2024-Q1"},
        expected_sha256=sha_zb,
    )
    assert any(u.metric_name == "pct_change_vs_base" for u in res_zb.undefined_explanations)


def test_business_common_size_known_answers_and_guards(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "period": ["FY2024", "FY2024", "FY2024", "FY2025", "FY2025", "FY2025"],
            "line_item": ["Revenue", "COGS", "Net Income", "Revenue", "COGS", "Net Income"],
            "amount": [1000.0, 600.0, 150.0, 0.0, 100.0, -100.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "common.parquet")
    res = execute_internal_analytical_tool(
        tool_id="business:common_size",
        parquet_path=pq,
        parameters={
            "line_item_column": "line_item",
            "value_column": "amount",
            "base_line_item": "Revenue",
            "period_column": "period",
            "unit": "USD",
        },
        expected_sha256=sha,
    )
    assert res.governance_status == "pending_gate"
    fy24 = {i["line_item"]: i["common_size_pct"] for i in res.values["periods"][0]["items"]}
    _assert_close(fy24["Revenue"], 100.0)
    _assert_close(fy24["COGS"], 60.0)
    _assert_close(fy24["Net Income"], 15.0)
    # FY2025 has zero Revenue base -> null percentages + INVALID_BASE_VALUE warning
    fy25 = {i["line_item"]: i["common_size_pct"] for i in res.values["periods"][1]["items"]}
    assert all(v is None for v in fy25.values())
    assert any(w.code == "INVALID_BASE_VALUE" for w in res.warnings)

    # Missing base_line_item rejected
    with pytest.raises(ValidationAppError) as exc_bl:
        execute_internal_analytical_tool(
            tool_id="business:common_size",
            parquet_path=pq,
            parameters={
                "line_item_column": "line_item",
                "value_column": "amount",
                "base_line_item": "Total Assets",
                "period_column": "period",
            },
            expected_sha256=sha,
        )
    assert exc_bl.value.code == "BASE_LINE_NOT_FOUND"

    # Duplicate line item rejected
    df_dup = pd.DataFrame({"line_item": ["Revenue", "Revenue"], "amount": [100.0, 200.0]})
    pq_dup, sha_dup = _write_pq(tmp_path, df_dup, "common_dup.parquet")
    with pytest.raises(ValidationAppError) as exc_dup:
        execute_internal_analytical_tool(
            tool_id="business:common_size",
            parquet_path=pq_dup,
            parameters={
                "line_item_column": "line_item",
                "value_column": "amount",
                "base_line_item": "Revenue",
            },
            expected_sha256=sha_dup,
        )
    assert exc_dup.value.code == "DUPLICATE_LINE_ITEM"


def test_business_variance_favorability_and_negative_baseline(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "category": ["A", "B", "C", "D"],
            "actual": [120.0, 80.0, 50.0, -50.0],
            "baseline": [100.0, 100.0, 0.0, -100.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "var.parquet")

    # Revenue mode: higher_is_better
    rev = execute_internal_analytical_tool(
        tool_id="business:variance_analysis",
        parquet_path=pq,
        parameters={
            "actual_column": "actual",
            "baseline_column": "baseline",
            "category_column": "category",
            "favorable_direction": "higher_is_better",
            "unit": "USD",
        },
        expected_sha256=sha,
    )
    by_cat = {i["category"]: i for i in rev.values["items"]}
    assert by_cat["A"]["favorability"] == "favorable"
    _assert_close(by_cat["A"]["variance_pct"], 20.0)
    assert by_cat["B"]["favorability"] == "unfavorable"
    _assert_close(by_cat["B"]["variance_pct"], -20.0)
    assert by_cat["C"]["variance_pct"] is None
    # Negative baseline uses abs(baseline): (-50 - (-100)) / 100 * 100 = +50%
    _assert_close(by_cat["D"]["variance"], 50.0)
    _assert_close(by_cat["D"]["variance_pct"], 50.0)
    assert by_cat["D"]["favorability"] == "favorable"
    assert any(w.code == "NEGATIVE_BASELINE_DENOMINATOR" for w in rev.warnings)
    assert any(u.metric_name == "variance_pct" for u in rev.undefined_explanations)

    # Cost mode: lower_is_better flips favorability
    cost = execute_internal_analytical_tool(
        tool_id="business:variance_analysis",
        parquet_path=pq,
        parameters={
            "actual_column": "actual",
            "baseline_column": "baseline",
            "category_column": "category",
            "favorable_direction": "lower_is_better",
        },
        expected_sha256=sha,
    )
    c_by_cat = {i["category"]: i for i in cost.values["items"]}
    assert c_by_cat["A"]["favorability"] == "unfavorable"
    assert c_by_cat["B"]["favorability"] == "favorable"


def test_business_liquidity_solvency_and_efficiency_ratios(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "period": ["FY2025", "FY2024"],  # Intentionally reversed
            "current_assets": [300.0, 200.0],
            "current_liabilities": [150.0, 100.0],
            "inventory": [60.0, 40.0],
            "cash": [90.0, 50.0],
            "total_liabilities": [400.0, 300.0],
            "total_equity": [600.0, 500.0],
            "total_assets": [1000.0, 800.0],
            "ebit": [180.0, 120.0],
            "interest_expense": [30.0, 20.0],
            "revenue": [1800.0, 1200.0],
            "cogs": [1000.0, 700.0],
            "ar": [180.0, 120.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "bench004.parquet")

    # Liquidity
    liq = execute_internal_analytical_tool(
        tool_id="business:liquidity_ratios",
        parquet_path=pq,
        parameters={
            "current_assets_column": "current_assets",
            "current_liabilities_column": "current_liabilities",
            "inventory_column": "inventory",
            "cash_and_equivalents_column": "cash",
            "period_column": "period",
            "unit": "USD",
        },
        expected_sha256=sha,
    )
    assert [i["period"] for i in liq.values["items"]] == ["FY2024", "FY2025"]
    fy24_liq = liq.values["items"][0]
    _assert_close(fy24_liq["current_ratio"], 2.0)
    _assert_close(fy24_liq["quick_ratio"], 1.6)
    _assert_close(fy24_liq["cash_ratio"], 0.5)

    # Solvency
    sol = execute_internal_analytical_tool(
        tool_id="business:solvency_ratios",
        parquet_path=pq,
        parameters={
            "total_liabilities_column": "total_liabilities",
            "total_equity_column": "total_equity",
            "total_assets_column": "total_assets",
            "ebit_column": "ebit",
            "interest_expense_column": "interest_expense",
            "period_column": "period",
            "unit": "USD",
        },
        expected_sha256=sha,
    )
    fy25_sol = sol.values["items"][1]
    _assert_close(fy25_sol["debt_to_equity"], 400.0 / 600.0)
    _assert_close(fy25_sol["debt_to_assets"], 0.4)
    _assert_close(fy25_sol["equity_multiplier"], 1000.0 / 600.0)
    _assert_close(fy25_sol["interest_coverage"], 6.0)

    # Efficiency — ending basis (365 days)
    eff_end = execute_internal_analytical_tool(
        tool_id="business:efficiency_ratios",
        parquet_path=pq,
        parameters={
            "revenue_column": "revenue",
            "total_assets_column": "total_assets",
            "cogs_column": "cogs",
            "inventory_column": "inventory",
            "accounts_receivable_column": "ar",
            "period_days": 365,
            "balance_basis": "ending",
            "period_column": "period",
            "unit": "USD",
        },
        expected_sha256=sha,
    )
    fy25_eff = eff_end.values["items"][1]
    _assert_close(fy25_eff["asset_turnover"], 1.8)
    _assert_close(fy25_eff["inventory_turnover"], 1000.0 / 60.0)
    _assert_close(fy25_eff["dio"], 365.0 / (1000.0 / 60.0))
    _assert_close(fy25_eff["receivables_turnover"], 10.0)
    _assert_close(fy25_eff["dso"], 36.5)

    # Efficiency — average basis (360 days): first period null, second uses (prior + cur) / 2
    eff_avg = execute_internal_analytical_tool(
        tool_id="business:efficiency_ratios",
        parquet_path=pq,
        parameters={
            "revenue_column": "revenue",
            "total_assets_column": "total_assets",
            "cogs_column": "cogs",
            "inventory_column": "inventory",
            "accounts_receivable_column": "ar",
            "period_days": 360,
            "balance_basis": "average",
            "period_column": "period",
        },
        expected_sha256=sha,
    )
    assert eff_avg.values["annualized"] is False
    assert any(w.code == "UNANNUALIZED_SUBYEAR_TURNOVER" for w in eff_avg.warnings)
    assert eff_avg.values["items"][0]["asset_turnover"] is None
    assert any(w.code == "FIRST_PERIOD_AVERAGE_UNDEFINED" for w in eff_avg.warnings)
    fy25_avg = eff_avg.values["items"][1]
    _assert_close(fy25_avg["asset_turnover"], 1800.0 / 900.0)
    _assert_close(fy25_avg["inventory_turnover"], 1000.0 / 50.0)
    _assert_close(fy25_avg["dio"], 18.0)
    _assert_close(fy25_avg["receivables_turnover"], 1800.0 / 150.0)
    _assert_close(fy25_avg["dso"], 30.0)

    # Efficiency — average basis without period_column fails cleanly
    with pytest.raises(ValidationAppError) as exc_per:
        execute_internal_analytical_tool(
            tool_id="business:efficiency_ratios",
            parquet_path=pq,
            parameters={
                "revenue_column": "revenue",
                "total_assets_column": "total_assets",
                "balance_basis": "average",
            },
            expected_sha256=sha,
        )
    assert exc_per.value.code == "PERIOD_COLUMN_REQUIRED"


# ---------------------------------------------------------------------------
# 3. Cross-Cutting Data Quality & Edge Cases
# ---------------------------------------------------------------------------


def test_ratio_edge_cases_and_unit_consistency(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "period": ["FY2024"],
            "ca": [100.0],
            "cl": [0.0],
            "tl": [500.0],
            "eq": [-100.0],
            "ta": [400.0],
            "ebit": [50.0],
            "interest": [0.0],
            "unit": ["USD"],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "edge.parquet")

    liq = execute_internal_analytical_tool(
        tool_id="business:liquidity_ratios",
        parquet_path=pq,
        parameters={"current_assets_column": "ca", "current_liabilities_column": "cl"},
        expected_sha256=sha,
    )
    assert liq.values["items"][0]["current_ratio"] is None
    assert any(w.code == "INVALID_CURRENT_LIABILITIES" for w in liq.warnings)
    assert any(u.metric_name == "quick_ratio" for u in liq.undefined_explanations)
    assert any(u.metric_name == "cash_ratio" for u in liq.undefined_explanations)

    sol = execute_internal_analytical_tool(
        tool_id="business:solvency_ratios",
        parquet_path=pq,
        parameters={
            "total_liabilities_column": "tl",
            "total_equity_column": "eq",
            "total_assets_column": "ta",
            "ebit_column": "ebit",
            "interest_expense_column": "interest",
        },
        expected_sha256=sha,
    )
    assert sol.values["items"][0]["debt_to_equity"] is None
    assert sol.values["items"][0]["equity_multiplier"] is None
    assert sol.values["items"][0]["interest_coverage"] is None
    _assert_close(sol.values["items"][0]["debt_to_assets"], 1.25)
    assert any(w.code == "NON_POSITIVE_EQUITY" for w in sol.warnings)
    assert any(w.code == "ZERO_DENOMINATOR" for w in sol.warnings)

    # Declared unit mismatch rejected
    with pytest.raises(ValidationAppError) as exc_u:
        execute_internal_analytical_tool(
            tool_id="business:liquidity_ratios",
            parquet_path=pq,
            parameters={
                "current_assets_column": "ca",
                "current_liabilities_column": "cl",
                "unit": "EUR",
                "unit_column": "unit",
            },
            expected_sha256=sha,
        )
    assert exc_u.value.code == "INCONSISTENT_UNITS"

    # Mixed units in column rejected
    df_mix = pd.DataFrame({"seg": ["A", "B"], "val": [10.0, 20.0], "unit": ["USD", "EUR"]})
    pq_mix, sha_mix = _write_pq(tmp_path, df_mix, "mix_units.parquet")
    with pytest.raises(ValidationAppError) as exc_m:
        execute_internal_analytical_tool(
            tool_id="business:contribution",
            parquet_path=pq_mix,
            parameters={"category_column": "seg", "value_column": "val", "unit_column": "unit"},
            expected_sha256=sha_mix,
        )
    assert exc_m.value.code == "INCONSISTENT_UNITS"


def test_missing_inf_empty_and_invalid_parameters(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "seg": ["A", "B", "A", None],
            "val": [100.0, np.inf, np.nan, 50.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "dirty.parquet")
    res = execute_internal_analytical_tool(
        tool_id="business:contribution",
        parquet_path=pq,
        parameters={"category_column": "seg", "value_column": "val"},
        expected_sha256=sha,
    )
    assert res.valid_sample_count == 1
    _assert_close(res.values["total_value"], 100.0)
    assert any(c.check_code == "MISSING_OR_NONFINITE_EXCLUDED" for c in res.validation.checks)

    # Extra unknown parameter rejected
    with pytest.raises(ValidationAppError) as exc_p:
        execute_internal_analytical_tool(
            tool_id="business:contribution",
            parquet_path=pq,
            parameters={
                "category_column": "seg",
                "value_column": "val",
                "unexpected_param": True,
            },
            expected_sha256=sha,
        )
    assert exc_p.value.code == "INVALID_TOOL_PARAMETERS"

    # Empty valid observations return clean null result (no crash)
    df_empty = pd.DataFrame({"seg": ["A", "B"], "val": [np.nan, np.nan]})
    pq_e, sha_e = _write_pq(tmp_path, df_empty, "empty.parquet")
    eres = execute_internal_analytical_tool(
        tool_id="business:pareto_analysis",
        parquet_path=pq_e,
        parameters={"category_column": "seg", "value_column": "val"},
        expected_sha256=sha_e,
    )
    assert eres.valid_sample_count == 0
    assert eres.values["total_value"] is None
    assert any(u.metric_name == "pareto_analysis" for u in eres.undefined_explanations)


# ---------------------------------------------------------------------------
# 4. BENCH-003 Synthetic Workload Reproducibility & Performance Smoke
# ---------------------------------------------------------------------------


def test_bench_003_synthetic_segment_reproducibility(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    n = 5_000
    segs = rng.choice([f"Seg-{i:02d}" for i in range(12)], size=n)
    revs = rng.uniform(50.0, 500.0, size=n)
    budgets = rng.uniform(40.0, 480.0, size=n)
    df = pd.DataFrame({"segment": segs, "actual": revs, "budget": budgets})
    pq, sha = _write_pq(tmp_path, df, "bench003.parquet")

    r1 = execute_internal_analytical_tool(
        tool_id="business:contribution",
        parquet_path=pq,
        parameters={"category_column": "segment", "value_column": "actual"},
        expected_sha256=sha,
    )
    r2 = execute_internal_analytical_tool(
        tool_id="business:contribution",
        parquet_path=pq,
        parameters={"category_column": "segment", "value_column": "actual"},
        expected_sha256=sha,
    )
    assert r1.values == r2.values
    assert math.isclose(
        sum(item["contribution_share"] for item in r1.values["items"]), 1.0, abs_tol=_TOL
    )

    var_res = execute_internal_analytical_tool(
        tool_id="business:variance_analysis",
        parquet_path=pq,
        parameters={
            "actual_column": "actual",
            "baseline_column": "budget",
            "category_column": "segment",
            "favorable_direction": "higher_is_better",
        },
        expected_sha256=sha,
    )
    _assert_close(var_res.values["total_actual"], float(revs.sum()), tol=1e-8)
    _assert_close(var_res.values["total_baseline"], float(budgets.sum()), tol=1e-8)


# ---------------------------------------------------------------------------
# 5. End-to-End HTTP Manual Plan -> Gate G1 -> Execution -> Tenant Isolation
# ---------------------------------------------------------------------------


def _make_settings(tmp_path: Path) -> Settings:
    runtime_root = tmp_path / "p62_http"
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
        backend_port=18992,
        frontend_url="http://127.0.0.1:18998",
        cors_allowed_origins=["http://127.0.0.1:18998"],
    )


def test_phase62_http_plan_g1_execution_and_tenant_isolation(tmp_path: Path) -> None:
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

        proj_resp = client.post(
            "/api/v1/projects",
            headers=h1,
            json={"name": "P62 Biz Project", "business_objective": "Phase 6.2 governance test"},
        )
        assert proj_resp.status_code == 201, proj_resp.text
        project_id = proj_resp.json()["id"]

        wf_resp = client.post(
            f"/api/v1/projects/{project_id}/workflows",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={},
        )
        assert wf_resp.status_code == 201, wf_resp.text
        workflow_id = wf_resp.json()["id"]

        buf = io.BytesIO()
        pd.DataFrame(
            {
                "segment": ["North", "South", "NegativeSeg"],
                "revenue": [500.0, 300.0, -50.0],
                "budget": [450.0, 320.0, 10.0],
            }
        ).to_csv(buf, index=False)
        up_resp = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=h1,
            files={"file": ("financials.csv", buf.getvalue(), "text/csv")},
        )
        assert up_resp.status_code == 201, up_resp.text
        dataset_id = up_resp.json()["id"]
        vers = client.get(f"/api/v1/datasets/{dataset_id}/versions", headers=h1).json()["items"]
        v1_id = next(v["id"] for v in vers if v["version_number"] == 1)

        # Tool discovery reflects 45 manual / 11 disabled / 0 AI
        tools_body = client.get("/api/v1/analytical-tools", headers=h1).json()
        assert tools_body["core_mvp_manual_count"] == 45
        assert tools_body["conditional_v1_disabled_count"] == 11
        assert tools_body["ai_enabled_count"] == 0

        schema_resp = client.get(
            "/api/v1/analytical-tools/business:contribution/schema", headers=h1
        )
        assert schema_resp.status_code == 200
        assert schema_resp.json()["available_for_manual_plans"] is True
        assert schema_resp.json()["enabled_for_ai_agents"] is False
        assert schema_resp.json()["parameters_schema"] is not None

        # Non-existent / cross-tenant project access fails closed with 404
        fake_pid = str(uuid.uuid4())
        cross = client.post(
            f"/api/v1/projects/{fake_pid}/analytical-plans",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Unauthorized plan",
                "objective": "Verify tenant boundary",
                "steps": [
                    {
                        "step_key": "s1",
                        "tool_id": "business:contribution",
                        "parameters": {
                            "category_column": "segment",
                            "value_column": "revenue",
                            "allow_negative_values": True,
                        },
                    }
                ],
            },
        )
        assert cross.status_code == 404

        # Create manual plan: step 1 allowed mixed-sign contribution, step 2 blocked pareto
        plan_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "Phase 6.2 Business Analytics",
                "objective": "Validate contribution and Pareto governance behavior",
                "assumptions": ["Negative segment tests blocking behavior."],
                "expected_outputs": ["Segment shares", "Blocked Pareto validation"],
                "steps": [
                    {
                        "step_key": "contrib",
                        "tool_id": "business:contribution",
                        "parameters": {
                            "category_column": "segment",
                            "value_column": "revenue",
                            "allow_negative_values": True,
                            "unit": "USD",
                        },
                    },
                    {
                        "step_key": "pareto",
                        "tool_id": "business:pareto_analysis",
                        "parameters": {
                            "category_column": "segment",
                            "value_column": "revenue",
                            "unit": "USD",
                        },
                    },
                ],
            },
        )
        assert plan_resp.status_code == 201, plan_resp.text
        plan_data = plan_resp.json()
        pv_id = plan_data["active_version"]["id"]
        pv_hash = plan_data["active_version"]["canonical_hash"]

        # No results exist prior to Gate G1 approval
        pre_res = client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1)
        assert pre_res.status_code == 200
        assert pre_res.json()["items"] == []

        # Request Gate G1 review
        g1_req = client.post(
            f"/api/v1/plan-versions/{pv_id}/review-requests",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={"rationale": "Ready for Phase 6.2 G1 review"},
        )
        assert g1_req.status_code == 201, g1_req.text
        req_id = g1_req.json()["id"]
        assert g1_req.json()["gate"] == "G1"
        assert g1_req.json()["target_type"] == "plan_version"

        # Explicit Gate G1 approval triggers governed execution
        decision_resp = client.post(
            f"/api/v1/approval-requests/{req_id}/decisions",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "decision": "approve",
                "proposal_version": 1,
                "canonical_hash": pv_hash,
                "expected_row_version": 1,
                "comments": "Approve manual Phase 6.2 business analytics plan.",
            },
        )
        assert decision_resp.status_code == 201, decision_resp.text

        results_resp = client.get(f"/api/v1/workflows/{workflow_id}/results", headers=h1)
        assert results_resp.status_code == 200, results_resp.text
        items = {r["tool_id"]: r for r in results_resp.json()["items"]}
        assert set(items.keys()) == {"business:contribution", "business:pareto_analysis"}

        # Never auto-approved: mixed-sign contribution is pending_gate; negative pareto is blocked
        assert items["business:contribution"]["governance_status"] == "pending_gate"
        assert len(items["business:contribution"]["result_sha256"]) == 64
        assert items["business:pareto_analysis"]["governance_status"] == "blocked"
        assert any(
            w["code"] == "MIXED_SIGN_CONTRIBUTION"
            for w in items["business:contribution"]["warnings"]
        )
        assert any(
            w["code"] == "NEGATIVE_PARETO_VALUE"
            for w in items["business:pareto_analysis"]["warnings"]
        )
