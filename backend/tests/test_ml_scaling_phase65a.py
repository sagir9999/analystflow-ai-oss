"""Phase 6.5a tests: 6 manual-only scaling/classification/evaluation tools (BENCH-007 inline).

Covers:
- Exact registry inventory (MANUAL=51, CORE=24, P62=8, P63=10, P64=3, P65A=6, AI_PLAN=24, AUTO=0,
  DISABLED=5, AI_DISABLED=32).
- AI planning/gateway denial for all 6 tools; remaining 5 Phase 6.5b tools blocked.
- Training-only standard & min-max scaling: hand-derived train-only parameters unaffected by
  eval outliers, constant feature skipped safely, pre-exclusion leakage checks, G1+G2 disclosure
  (`material_transformation_persisted=False`, `required_gates=["G1", "G2"]`).
- Logistic regression, decision tree, random forest: independent synthetic BENCH-007 checks,
  deterministic seeding, `threads_limited_to=1`, `serialization_disabled=True`, majority-class
  baseline deterministic tie-break (smallest sorted label), identical `y_ev` comparison, binary
  ROC-AUC strictly from continuous probabilities with explicit `positive_class`, multiclass AUC
  `not_applicable_multiclass`, forbidden column exclusion, `ConvergenceWarning` capture,
  single-class partition blocking, unseen eval class warning.
- `ml:classification_evaluation`: hand-computed accuracy/precision/recall/F1/confusion matrix/
  ROC-AUC, `score_column=None` (`unavailable_no_scores`), `positive_class` selection, strict
  chronological tie rejection, pre-exclusion duplicate `row_id`/group leakage checks,
  `external_predictions_verified_leakage_free=False`.
- Live HTTP Gate G1 flow (`pending_gate`, tool catalog `51/5/0`, 64-char SHA-256).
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
_EXPECTED_PHASE_6_5A = frozenset(
    {
        "preprocessing:standard_scale",
        "preprocessing:minmax_scale",
        "ml:logistic_regression",
        "ml:decision_tree",
        "ml:random_forest",
        "ml:classification_evaluation",
    }
)
_EXPECTED_REMAINING_DISABLED = frozenset(
    {
        "ml:kmeans",
        "ml:clustering_evaluation",
        "ml:forecast_naive",
        "ml:forecast_moving_average",
        "ml:forecast_evaluation",
    }
)


def _write_pq(tmp_path: Path, df: pd.DataFrame, name: str = "ml65a.parquet") -> tuple[Path, str]:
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


def test_phase65a_inventory_and_ai_isolation() -> None:
    assert PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS == _EXPECTED_PHASE_6_5A
    assert len(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 0
    assert len(MANUAL_ENABLED_ANALYTICAL_TOOL_IDS) == 56
    assert len(CORE_MVP_ANALYTICAL_TOOL_IDS) == 24
    assert len(PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS) == 8
    assert len(PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS) == 10
    assert len(PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS) == 3
    assert len(PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS) == 6
    assert len(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 0
    assert len(AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS) == 32

    assert build_default_analytical_registry().list_tools(lifecycle=ToolLifecycle.ENABLED) == ()
    assert build_default_analytical_registry().list_ai_proposable_tools() == ()

    ai_plan_reg = build_ai_planning_registry()
    proposable_ids = {d.tool_id for d in ai_plan_reg.list_ai_proposable_tools()}
    assert proposable_ids == CORE_MVP_ANALYTICAL_TOOL_IDS
    assert proposable_ids.isdisjoint(PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS)

    for tool_id in sorted(PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS):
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


def test_remaining_5_phase65b_tools_still_blocked(tmp_path: Path) -> None:
    pq, sha = _write_pq(tmp_path, pd.DataFrame({"x": [1.0, 2.0, 3.0]}))
    # Phase 6.5b enabled all 56 catalog tools manually; verify unregistered tools fail closed.
    for unregistered_id in ("ml:unregistered_model", "custom:arbitrary_sql"):
        assert is_manual_analytical_tool(unregistered_id) is False
        with pytest.raises(ValidationAppError) as exc_info:
            execute_internal_analytical_tool(
                tool_id=unregistered_id,
                parquet_path=pq,
                parameters={},
                expected_sha256=sha,
            )
        assert exc_info.value.code == "TOOL_NOT_AVAILABLE"


# ---------------------------------------------------------------------------
# 2. Training-Only Scaling (`standard_scale`, `minmax_scale`) & G1+G2 Gate
# ---------------------------------------------------------------------------


def test_training_only_standard_and_minmax_scaling_and_g2_disclosure(tmp_path: Path) -> None:
    # Train: x=[10, 20, 30] -> mean=20, std(ddof=0)=sqrt(200/3), min=10, max=30
    #        const=[5, 5, 5] -> constant_skipped
    # Eval:  x=[1000, -1000] (extreme outliers MUST NOT affect fitted train parameters!)
    df = pd.DataFrame(
        {
            "rid": ["r1", "r2", "r3", "r4", "r5"],
            "grp": ["G1", "G1", "G2", "G3", "G4"],
            "t": [1, 2, 3, 4, 5],
            "split": ["train", "train", "train", "test", "test"],
            "x": [10.0, 20.0, 30.0, 1000.0, -1000.0],
            "const": [5.0, 5.0, 5.0, 99.0, 100.0],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "scale.parquet")

    std_res = execute_internal_analytical_tool(
        tool_id="preprocessing:standard_scale",
        parquet_path=pq,
        parameters={
            "feature_columns": ["x", "const"],
            "split_column": "split",
            "row_id_column": "rid",
            "group_column": "grp",
            "time_column": "t",
        },
        expected_sha256=sha,
    )
    assert std_res.execution_status == ExecutionStatus.SUCCEEDED
    assert std_res.governance_status == "pending_gate"
    assert std_res.values["material_transformation_persisted"] is False
    assert std_res.values["required_gates"] == ["G1", "G2"]
    assert std_res.values["fitted_on"] == "training_partition_only"
    assert std_res.values["constant_features_skipped"] == ["const"]
    assert any(
        w.code == "G2_REQUIRED_FOR_PERSISTENCE" and w.non_dismissible for w in std_res.warnings
    )
    assert any(w.code == "CONSTANT_FEATURE_SKIPPED" for w in std_res.warnings)

    expected_std = math.sqrt(200.0 / 3.0)
    by_feat = {p["feature"]: p for p in std_res.values["parameters"]}
    _assert_close(by_feat["x"]["train_mean"], 20.0)
    _assert_close(by_feat["x"]["train_std_ddof0"], expected_std)
    _assert_close(by_feat["x"]["eval_scaled_min"], (-1000.0 - 20.0) / expected_std)
    _assert_close(by_feat["x"]["eval_scaled_max"], (1000.0 - 20.0) / expected_std)
    assert by_feat["const"]["status"] == "constant_skipped"
    assert by_feat["const"]["eval_scaled_min"] is None

    mm_res = execute_internal_analytical_tool(
        tool_id="preprocessing:minmax_scale",
        parquet_path=pq,
        parameters={
            "feature_columns": ["x", "const"],
            "split_column": "split",
            "feature_range_min": -1.0,
            "feature_range_max": 1.0,
            "row_id_column": "rid",
            "group_column": "grp",
            "time_column": "t",
        },
        expected_sha256=sha,
    )
    assert mm_res.values["material_transformation_persisted"] is False
    assert mm_res.values["required_gates"] == ["G1", "G2"]
    assert any(w.code == "G2_REQUIRED_FOR_PERSISTENCE" for w in mm_res.warnings)
    mm_feat = {p["feature"]: p for p in mm_res.values["parameters"]}
    _assert_close(mm_feat["x"]["train_min"], 10.0)
    _assert_close(mm_feat["x"]["train_max"], 30.0)
    # span=20, range=[-1,1]: (-1000-10)/20*2 - 1 = -102.0, (1000-10)/20*2 - 1 = 98.0
    _assert_close(mm_feat["x"]["eval_scaled_min"], -102.0)
    _assert_close(mm_feat["x"]["eval_scaled_max"], 98.0)
    assert mm_feat["const"]["status"] == "constant_skipped"

    # Invalid range rejected
    with pytest.raises(ValidationAppError) as exc_r:
        execute_internal_analytical_tool(
            tool_id="preprocessing:minmax_scale",
            parquet_path=pq,
            parameters={
                "feature_columns": ["x"],
                "split_column": "split",
                "feature_range_min": 1.0,
                "feature_range_max": 1.0,
            },
            expected_sha256=sha,
        )
    assert exc_r.value.code == "INVALID_TOOL_PARAMETERS"

    # Pre-exclusion duplicate row_id concealed on NaN row MUST still fail!
    df_dup = df.copy()
    df_dup.loc[0, "x"] = np.nan
    df_dup.loc[0, "rid"] = "r2"
    pq_d, sha_d = _write_pq(tmp_path, df_dup, "scale_dup.parquet")
    with pytest.raises(ValidationAppError) as exc_d:
        execute_internal_analytical_tool(
            tool_id="preprocessing:standard_scale",
            parquet_path=pq_d,
            parameters={"feature_columns": ["x"], "split_column": "split", "row_id_column": "rid"},
            expected_sha256=sha_d,
        )
    assert exc_d.value.code == "DUPLICATE_ROW_ID"

    # Forbidden split_column inside feature_columns rejected
    with pytest.raises(ValidationAppError) as exc_f:
        execute_internal_analytical_tool(
            tool_id="preprocessing:standard_scale",
            parquet_path=pq,
            parameters={"feature_columns": ["x", "split"], "split_column": "split"},
            expected_sha256=sha,
        )
    assert exc_f.value.code == "INVALID_TOOL_PARAMETERS"


# ---------------------------------------------------------------------------
# 3. Supervised Classification (Logistic Regression, Decision Tree, RF)
# ---------------------------------------------------------------------------


def _build_separable_binary_df(seed: int = 101) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n_per = 40
    x0 = rng.normal(loc=-2.5, scale=0.6, size=n_per)
    y0 = rng.normal(loc=-1.5, scale=0.6, size=n_per)
    x1 = rng.normal(loc=2.5, scale=0.6, size=n_per)
    y1 = rng.normal(loc=1.5, scale=0.6, size=n_per)
    return pd.DataFrame(
        {
            "rid": [f"id_{i}" for i in range(2 * n_per)],
            "x1": np.concatenate([x0, x1]),
            "x2": np.concatenate([y0, y1]),
            "label": ["neg"] * n_per + ["pos"] * n_per,
        }
    )


def test_classifiers_bench007_reproducibility_threads_and_no_serialization(tmp_path: Path) -> None:
    df = _build_separable_binary_df()
    pq, sha = _write_pq(tmp_path, df, "bench007_bin.parquet")

    for tool_id, extra in (
        ("ml:logistic_regression", {"max_iter": 200, "c_regularization": 1.0}),
        ("ml:decision_tree", {"max_depth": 4, "min_samples_leaf": 2}),
        ("ml:random_forest", {"n_estimators": 25, "max_depth": 4, "min_samples_leaf": 2}),
    ):
        params = {
            "target_column": "label",
            "feature_columns": ["x1", "x2"],
            "seed": 42,
            "test_fraction": 0.25,
            "positive_class": "pos",
            "row_id_column": "rid",
            **extra,
        }
        r1 = execute_internal_analytical_tool(
            tool_id=tool_id, parquet_path=pq, parameters=params, expected_sha256=sha
        )
        r2 = execute_internal_analytical_tool(
            tool_id=tool_id, parquet_path=pq, parameters=params, expected_sha256=sha
        )
        assert r1.execution_status == ExecutionStatus.SUCCEEDED
        assert r1.governance_status == "pending_gate"
        assert r1.values == r2.values  # Deterministic repeatability
        assert r1.values["threads_limited_to"] == 1
        assert r1.values["serialization_disabled"] is True
        assert r1.values["positive_class"] == "pos"
        assert r1.values["model_metrics"]["n"] == r1.values["baseline_metrics"]["n"]
        assert r1.values["model_metrics"]["accuracy"] == 1.0
        assert r1.values["model_metrics"]["roc_auc"] == 1.0
        assert r1.values["model_metrics"]["roc_auc_status"] == "evaluated"
        assert r1.values["beats_baseline_accuracy"] is True
        # Balanced 30/30 train tie-break: smallest sorted label ("neg").
        assert r1.values["baseline_majority_class"] == "neg"
        assert r1.values["baseline_metrics"]["accuracy"] == 0.5
        assert any(w.code == "CORRELATION_NOT_CAUSATION" for w in r1.warnings)


def test_classifier_multiclass_unseen_eval_single_class_and_convergence(tmp_path: Path) -> None:
    # Multiclass dataset -> roc_auc_status == "not_applicable_multiclass"
    rng = np.random.default_rng(7)
    rows = []
    for cls, cx in (("alpha", -5.0), ("beta", 0.0), ("gamma", 5.0)):
        for _ in range(15):
            rows.append(
                {
                    "x1": float(rng.normal(cx, 0.3)),
                    "x2": float(rng.normal(0.0, 0.3)),
                    "label": cls,
                }
            )
    pq_mc, sha_mc = _write_pq(tmp_path, pd.DataFrame(rows), "mc.parquet")
    rmc = execute_internal_analytical_tool(
        tool_id="ml:logistic_regression",
        parquet_path=pq_mc,
        parameters={"target_column": "label", "feature_columns": ["x1", "x2"], "seed": 7},
        expected_sha256=sha_mc,
    )
    assert rmc.values["model_metrics"]["roc_auc"] is None
    assert rmc.values["model_metrics"]["roc_auc_status"] == "not_applicable_multiclass"
    assert rmc.values["model_metrics"]["accuracy"] >= 0.95

    # Single-class training partition -> blocked
    df_sc = pd.DataFrame(
        {
            "t": [1, 2, 3, 4, 5, 6, 7, 8],
            "x1": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "label": ["only", "only", "only", "only", "only", "only", "other", "other"],
        }
    )
    pq_sc, sha_sc = _write_pq(tmp_path, df_sc, "sc.parquet")
    bsc = execute_internal_analytical_tool(
        tool_id="ml:decision_tree",
        parquet_path=pq_sc,
        parameters={
            "target_column": "label",
            "feature_columns": ["x1"],
            "seed": 1,
            "split_mode": "chronological",
            "time_column": "t",
            "test_fraction": 0.25,
        },
        expected_sha256=sha_sc,
    )
    assert bsc.governance_status == "blocked"
    assert bsc.validation.has_critical_failure is True
    assert any(c.check_code == "SINGLE_CLASS_PARTITION" for c in bsc.validation.checks)

    # Unseen class in evaluation partition -> UNSEEN_EVAL_CLASS warning
    df_un = pd.DataFrame(
        {
            "t": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            "x1": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0],
            "label": ["A", "A", "B", "B", "A", "B", "A", "B", "A", "UNSEEN"],
        }
    )
    pq_un, sha_un = _write_pq(tmp_path, df_un, "unseen.parquet")
    run_un = execute_internal_analytical_tool(
        tool_id="ml:decision_tree",
        parquet_path=pq_un,
        parameters={
            "target_column": "label",
            "feature_columns": ["x1"],
            "seed": 3,
            "split_mode": "chronological",
            "time_column": "t",
            "test_fraction": 0.2,
        },
        expected_sha256=sha_un,
    )
    assert run_un.values["unseen_eval_classes"] == ["UNSEEN"]
    assert any(w.code == "UNSEEN_EVAL_CLASS" for w in run_un.warnings)

    # Forbidden target column in feature_columns rejected
    with pytest.raises(ValidationAppError) as exc_tgt:
        execute_internal_analytical_tool(
            tool_id="ml:logistic_regression",
            parquet_path=pq_mc,
            parameters={"target_column": "label", "feature_columns": ["x1", "label"], "seed": 1},
            expected_sha256=sha_mc,
        )
    assert exc_tgt.value.code == "INVALID_TOOL_PARAMETERS"

    # ConvergenceWarning surfaced cleanly on tight max_iter with ill-conditioned features
    rng_c = np.random.default_rng(19)
    n_c = 120
    f1 = rng_c.normal(0.0, 1.0, n_c)
    f2 = f1 * 1.0001 + rng_c.normal(0.0, 1e-4, n_c)
    f3 = rng_c.normal(0.0, 5.0, n_c)
    f4 = rng_c.normal(0.0, 5.0, n_c)
    yc = [
        "pos" if (2.0 * f1 - 2.0 * f2 + 0.3 * f3 - 0.2 * f4) > 0 else "neg"
        for f1, f2, f3, f4 in zip(f1, f2, f3, f4, strict=True)
    ]
    pq_cw, sha_cw = _write_pq(
        tmp_path,
        pd.DataFrame({"f1": f1, "f2": f2, "f3": f3, "f4": f4, "y": yc}),
        "conv_warn.parquet",
    )
    rcw = execute_internal_analytical_tool(
        tool_id="ml:logistic_regression",
        parquet_path=pq_cw,
        parameters={
            "target_column": "y",
            "feature_columns": ["f1", "f2", "f3", "f4"],
            "seed": 19,
            "max_iter": 10,
            "c_regularization": 1e6,
        },
        expected_sha256=sha_cw,
    )
    assert rcw.values["converged"] is False
    assert any(w.code == "CONVERGENCE_WARNING" for w in rcw.warnings)


# ---------------------------------------------------------------------------
# 4. External Classification Evaluation (`ml:classification_evaluation`)
# ---------------------------------------------------------------------------


def test_classification_evaluation_hand_computed_and_leakage_guards(tmp_path: Path) -> None:
    # Train majority: "neg" (2 neg, 2 pos -> tie broken by smallest sorted label "neg")
    # Eval (labels=["neg", "pos"], positive_class="pos"):
    #   actual: [pos, pos, neg, neg]
    #   pred:   [pos, neg, neg, pos] -> TP=1, FN=1, TN=1, FP=1 -> acc=0.5, P=R=F1=0.5
    #   score:  [0.9, 0.4, 0.2, 0.6] -> (pos,neg) pairs: 3 concordant / 4 -> AUC=0.75
    df = pd.DataFrame(
        {
            "rid": ["r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8"],
            "grp": ["G1", "G1", "G2", "G2", "G3", "G3", "G4", "G4"],
            "t": [1, 2, 3, 4, 5, 6, 7, 8],
            "split": ["train", "train", "train", "train", "test", "test", "test", "test"],
            "actual": ["pos", "neg", "pos", "neg", "pos", "pos", "neg", "neg"],
            "pred": ["pos", "neg", "pos", "neg", "pos", "neg", "neg", "pos"],
            "score": [0.9, 0.1, 0.8, 0.2, 0.9, 0.4, 0.2, 0.6],
        }
    )
    pq, sha = _write_pq(tmp_path, df, "ceval.parquet")

    res = execute_internal_analytical_tool(
        tool_id="ml:classification_evaluation",
        parquet_path=pq,
        parameters={
            "actual_column": "actual",
            "predicted_column": "pred",
            "split_column": "split",
            "score_column": "score",
            "positive_class": "pos",
            "row_id_column": "rid",
            "group_column": "grp",
            "time_column": "t",
        },
        expected_sha256=sha,
    )
    assert res.execution_status == ExecutionStatus.SUCCEEDED
    assert res.governance_status == "pending_gate"
    mm = res.values["model_metrics"]
    _assert_close(mm["accuracy"], 0.5)
    _assert_close(mm["precision_macro"], 0.5)
    _assert_close(mm["recall_macro"], 0.5)
    _assert_close(mm["f1_macro"], 0.5)
    _assert_close(mm["roc_auc"], 0.75)
    assert mm["roc_auc_status"] == "evaluated"
    assert mm["labels"] == ["neg", "pos"]
    assert mm["confusion_matrix"] == [[1, 1], [1, 1]]
    assert res.values["baseline_provenance"].startswith("majority_class_train_only")
    assert res.values["baseline_metrics"]["confusion_matrix"] == [[2, 0], [2, 0]]
    assert res.values["leakage_checks"]["external_predictions_verified_leakage_free"] is False
    assert any(w.code == "EXTERNAL_PREDICTION_LINEAGE_UNVERIFIED" for w in res.warnings)

    # Without score_column -> ROC-AUC unavailable (never computed from hard labels)
    no_score = execute_internal_analytical_tool(
        tool_id="ml:classification_evaluation",
        parquet_path=pq,
        parameters={
            "actual_column": "actual",
            "predicted_column": "pred",
            "split_column": "split",
            "positive_class": "pos",
        },
        expected_sha256=sha,
    )
    assert no_score.values["model_metrics"]["roc_auc"] is None
    assert no_score.values["model_metrics"]["roc_auc_status"] == "unavailable_no_scores"

    # Strict timestamp tie (max_train == min_test == 4) rejected
    df_tie = df.copy()
    df_tie.loc[4, "t"] = 4
    pq_t, sha_t = _write_pq(tmp_path, df_tie, "ceval_tie.parquet")
    with pytest.raises(ValidationAppError) as exc_t:
        execute_internal_analytical_tool(
            tool_id="ml:classification_evaluation",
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

    # Pre-exclusion group overlap concealed on NaN actual row MUST fail
    df_gl = df.copy()
    df_gl.loc[4, "actual"] = None
    df_gl.loc[4, "grp"] = "G1"
    pq_g, sha_g = _write_pq(tmp_path, df_gl, "ceval_gl.parquet")
    with pytest.raises(ValidationAppError) as exc_g:
        execute_internal_analytical_tool(
            tool_id="ml:classification_evaluation",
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
# 5. Live HTTP Gate G1 Governance Verification
# ---------------------------------------------------------------------------


def _make_settings(tmp_path: Path) -> Settings:
    runtime_root = tmp_path / "p65a_http"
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
        backend_port=18995,
        frontend_url="http://127.0.0.1:18998",
        cors_allowed_origins=["http://127.0.0.1:18998"],
    )


def test_phase65a_http_g1_governance_and_inventory(tmp_path: Path) -> None:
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
            json={"name": "BENCH-007 Classification Project", "business_objective": "Phase 6.5a"},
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

        df = _build_separable_binary_df()
        buf = io.BytesIO()
        df.to_csv(buf, index=False)
        up = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=h1,
            files={"file": ("bench007.csv", buf.getvalue(), "text/csv")},
        )
        assert up.status_code == 201, up.text
        ds_id = up.json()["id"]
        vers = client.get(f"/api/v1/datasets/{ds_id}/versions", headers=h1).json()["items"]
        v1_id = next(v["id"] for v in vers if v["version_number"] == 1)

        tools_body = client.get("/api/v1/analytical-tools", headers=h1).json()
        assert tools_body["core_mvp_manual_count"] == 56
        assert tools_body["conditional_v1_disabled_count"] == 0
        assert tools_body["ai_enabled_count"] == 0

        schema_resp = client.get("/api/v1/analytical-tools/ml:random_forest/schema", headers=h1)
        assert schema_resp.status_code == 200
        assert schema_resp.json()["available_for_manual_plans"] is True
        assert schema_resp.json()["enabled_for_ai_agents"] is False

        plan_resp = client.post(
            f"/api/v1/projects/{project_id}/analytical-plans",
            headers={**h1, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "workflow_id": workflow_id,
                "dataset_version_id": v1_id,
                "title": "BENCH-007 Random Forest Plan",
                "objective": "Run governed random forest classification",
                "steps": [
                    {
                        "step_key": "rf1",
                        "tool_id": "ml:random_forest",
                        "parameters": {
                            "target_column": "label",
                            "feature_columns": ["x1", "x2"],
                            "seed": 42,
                            "n_estimators": 20,
                            "max_depth": 4,
                            "positive_class": "pos",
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
            json={"rationale": "Approve manual BENCH-007 classification plan"},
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
        assert results[0]["tool_id"] == "ml:random_forest"
        assert results[0]["governance_status"] == "pending_gate"
        assert len(results[0]["result_sha256"]) == 64
