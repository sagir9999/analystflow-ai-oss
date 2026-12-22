"""Unit tests for all 12 Core MVP preprocessing tools, registry isolation, and materiality."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import duckdb
import pandas as pd
import pytest

from analystflow.analytical import build_default_analytical_registry
from analystflow.analytical.contracts import ToolLifecycle
from analystflow.core.errors import ValidationAppError
from analystflow.domain.preprocessing import (
    CastTypeStep,
    DropDuplicatesStep,
    DropMissingStep,
    EncodeCategoricalStep,
    ImputeMeanStep,
    ImputeMedianStep,
    ImputeModeStep,
    MaterialityTier,
    NormalizeCategoriesStep,
    NormalizeDatesStep,
    OutlierIqrStep,
    OutlierTreatmentStep,
    OutlierZscoreStep,
)
from analystflow.services.preprocessing_engine import (
    PREPROCESSING_REGISTRY,
    evaluate_preprocessing_recipe,
    is_tool_allowed_for_preprocessing,
)

pytestmark = [pytest.mark.unit]

_MAX_ROWS = 100_000
_MAX_COLS = 100


def _write_parquet(tmp_path: Path, df: pd.DataFrame, name: str = "data.parquet") -> Path:
    path = tmp_path / name
    con = duckdb.connect(":memory:")
    try:
        con.register("src_df", df)
        con.execute(f"COPY src_df TO '{path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()
    return path


def test_registry_isolation_and_scaling_tools_remain_disabled() -> None:
    """Default analytical registry stays frozen (0 enabled); scaling tools fail closed."""
    default_reg = build_default_analytical_registry()
    assert default_reg.list_tools(lifecycle=ToolLifecycle.ENABLED) == ()
    assert len(PREPROCESSING_REGISTRY.list_tools()) == 14
    assert is_tool_allowed_for_preprocessing("preprocessing:impute_mean") is True
    assert is_tool_allowed_for_preprocessing("preprocessing:standard_scale") is False
    assert is_tool_allowed_for_preprocessing("preprocessing:minmax_scale") is False
    assert is_tool_allowed_for_preprocessing("business:contribution") is False
    assert is_tool_allowed_for_preprocessing("custom:arbitrary_sql") is False


def test_imputation_tools_mean_median_and_mode_with_tie_warning(tmp_path: Path) -> None:
    """Verify impute_mean, impute_median, and impute_mode numerical accuracy and G2 tier."""
    df = pd.DataFrame(
        {
            "num": [10.0, 20.0, None, 30.0],
            "skew": [1.0, 2.0, None, 100.0],
            "cat": ["a", "b", "a", None],
            "tie": ["x", "y", None, None],
        }
    )
    pq = _write_parquet(tmp_path, df)
    res = evaluate_preprocessing_recipe(
        pq,
        steps=[
            ImputeMeanStep(column="num"),
            ImputeMedianStep(column="skew"),
            ImputeModeStep(column="cat"),
            ImputeModeStep(column="tie"),
        ],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert res.output_df["num"].tolist() == [10.0, 20.0, 20.0, 30.0]
    assert res.output_df["skew"].tolist() == [1.0, 2.0, 2.0, 100.0]
    assert res.output_df["cat"].tolist() == ["a", "b", "a", "a"]
    assert int(cast(Any, res.output_df["tie"].isna().sum())) == 0
    assert any("tied modes" in w.lower() for w in res.warnings)
    assert res.materiality_tier == MaterialityTier.R3
    assert res.requires_g2 is True
    assert res.total_nulls_before == 5
    assert res.total_nulls_after == 0


def test_drop_missing_and_drop_duplicates_and_deterministic_ordering(tmp_path: Path) -> None:
    """Order matters: trimming before drop_duplicates removes more duplicates than reversed."""
    df = pd.DataFrame(
        {
            "label": [" north", "north", "south", None],
            "val": [1, 1, 2, 3],
        }
    )
    pq = _write_parquet(tmp_path, df)

    trim_then_dedup = evaluate_preprocessing_recipe(
        pq,
        steps=[
            NormalizeCategoriesStep(column="label", operation="trim_whitespace"),
            DropDuplicatesStep(subset=["label", "val"], keep="first"),
            DropMissingStep(columns=["label"]),
        ],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    dedup_then_trim = evaluate_preprocessing_recipe(
        pq,
        steps=[
            DropDuplicatesStep(subset=["label", "val"], keep="first"),
            NormalizeCategoriesStep(column="label", operation="trim_whitespace"),
            DropMissingStep(columns=["label"]),
        ],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert trim_then_dedup.rows_after == 2
    assert dedup_then_trim.rows_after == 3
    assert trim_then_dedup.materiality_tier == MaterialityTier.R3
    assert trim_then_dedup.requires_g2 is True


def test_outlier_flag_only_tools_r0_and_treatment_clip_drop(tmp_path: Path) -> None:
    """outlier_iqr and outlier_zscore are flag-only R0; outlier_treatment is material."""
    df = pd.DataFrame(
        {
            "x": [10.0, 11.0, 12.0, 13.0, 100.0, 11.5, 12.5, 10.5, 11.2, 12.1],
            "const": [5.0] * 10,
        }
    )
    pq = _write_parquet(tmp_path, df)

    flagged = evaluate_preprocessing_recipe(
        pq,
        steps=[
            OutlierIqrStep(column="x", multiplier=1.5),
            OutlierZscoreStep(column="x", threshold=2.0),
            OutlierZscoreStep(column="const", threshold=3.0),
        ],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert flagged.rows_after == 10
    assert "x__outlier_iqr" in flagged.output_df.columns
    assert "x__outlier_zscore" in flagged.output_df.columns
    assert flagged.output_df["const__outlier_zscore"].tolist() == [False] * 10
    assert any("zero sample sd" in w.lower() for w in flagged.warnings)
    assert flagged.materiality_tier == MaterialityTier.R0
    assert flagged.requires_g2 is False
    assert flagged.g2_skip_justification is not None

    clipped = evaluate_preprocessing_recipe(
        pq,
        steps=[OutlierTreatmentStep(column="x", method="clip_iqr", multiplier=1.5)],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert clipped.rows_after == 10
    assert float(cast(Any, clipped.output_df["x"].max())) < 100.0
    assert clipped.requires_g2 is True

    dropped = evaluate_preprocessing_recipe(
        pq,
        steps=[OutlierTreatmentStep(column="x", method="drop_iqr", multiplier=1.5)],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert dropped.rows_after == 9
    assert dropped.rows_removed == 1
    assert dropped.materiality_tier == MaterialityTier.R3
    assert dropped.requires_g2 is True


def test_cast_type_normalize_dates_categories_and_encoding(tmp_path: Path) -> None:
    """Verify cast_type, normalize_dates, normalize_categories (R1 vs R3), and encode."""
    df = pd.DataFrame(
        {
            "qty": ["1", "2", "bad", "4"],
            "flag": ["true", "false", "1", "0"],
            "dt": ["2026-01-05", "2026-01-06", "not-a-date", "2026-01-08"],
            "region": [" East ", "east", "West", "East"],
        }
    )
    pq = _write_parquet(tmp_path, df)

    lossless_pq = _write_parquet(
        tmp_path,
        pd.DataFrame({"region": [" East ", "West", "North", "South"]}),
        name="lossless.parquet",
    )
    trim_only = evaluate_preprocessing_recipe(
        lossless_pq,
        steps=[
            NormalizeCategoriesStep(
                column="region", operation="trim_whitespace", is_key_or_analytical_column=False
            )
        ],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert trim_only.materiality_tier == MaterialityTier.R1
    assert trim_only.requires_g2 is False

    # Cardinality collapse on trimming escalates to R3 / requires_g2=True
    trim_collapse = evaluate_preprocessing_recipe(
        pq,
        steps=[
            NormalizeCategoriesStep(
                column="region", operation="trim_whitespace", is_key_or_analytical_column=False
            )
        ],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert trim_collapse.materiality_tier == MaterialityTier.R3
    assert trim_collapse.requires_g2 is True

    trim_key = evaluate_preprocessing_recipe(
        lossless_pq,
        steps=[
            NormalizeCategoriesStep(
                column="region", operation="trim_whitespace", is_key_or_analytical_column=True
            )
        ],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert trim_key.requires_g2 is True

    full = evaluate_preprocessing_recipe(
        pq,
        steps=[
            CastTypeStep(column="qty", target_type="integer"),
            CastTypeStep(column="flag", target_type="boolean"),
            NormalizeDatesStep(column="dt", output_format="iso_date"),
            NormalizeCategoriesStep(column="region", operation="trim_whitespace"),
            NormalizeCategoriesStep(column="region", operation="lowercase"),
            NormalizeCategoriesStep(
                column="region", operation="synonym_map", synonym_map={"east": "east_region"}
            ),
            EncodeCategoricalStep(column="region", method="one_hot"),
        ],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert full.output_df["qty"].tolist()[0] == 1
    assert pd.isna(full.output_df["qty"].iloc[2])
    assert full.output_df["flag"].tolist() == [True, False, True, False]
    assert full.output_df["dt"].iloc[0] == "2026-01-05"
    assert pd.isna(full.output_df["dt"].iloc[2])
    assert "region__east_region" in full.output_df.columns
    assert "region__west" in full.output_df.columns
    assert full.requires_g2 is True
    assert any("unparseable" in w.lower() or "null" in w.lower() for w in full.warnings)


def test_ordinal_encoding_and_invalid_column_or_type_rejected(tmp_path: Path) -> None:
    """Reject missing columns, non-numeric imputation targets, and excessive cardinality."""
    df = pd.DataFrame({"txt": ["a", "b", "c"], "num": [1.0, 2.0, 3.0]})
    pq = _write_parquet(tmp_path, df)

    ord_res = evaluate_preprocessing_recipe(
        pq,
        steps=[EncodeCategoricalStep(column="txt", method="ordinal", max_categories=5)],
        max_rows=_MAX_ROWS,
        max_columns=_MAX_COLS,
    )
    assert ord_res.output_df["txt__encoded"].tolist() == [0, 1, 2]

    with pytest.raises(ValidationAppError, match="does not exist"):
        evaluate_preprocessing_recipe(
            pq,
            steps=[ImputeMeanStep(column="missing_col")],
            max_rows=_MAX_ROWS,
            max_columns=_MAX_COLS,
        )

    with pytest.raises(ValidationAppError, match="numeric"):
        evaluate_preprocessing_recipe(
            pq,
            steps=[ImputeMeanStep(column="txt")],
            max_rows=_MAX_ROWS,
            max_columns=_MAX_COLS,
        )

    with pytest.raises(ValidationAppError, match="max_categories"):
        evaluate_preprocessing_recipe(
            pq,
            steps=[EncodeCategoricalStep(column="txt", method="one_hot", max_categories=2)],
            max_rows=_MAX_ROWS,
            max_columns=_MAX_COLS,
        )
