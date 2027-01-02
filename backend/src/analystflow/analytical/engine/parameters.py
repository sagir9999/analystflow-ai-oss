"""Strictly typed Pydantic input schemas for all 24 Core MVP analytical tools."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_COL_MIN = 1
_COL_MAX = 128


class ColumnParam(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)


class DescriptiveSummaryParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)


class DescriptiveVarianceParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    ddof: Literal[0, 1] = 1


class DescriptiveQuantilesParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    quantiles: tuple[float, ...] = Field(default=(0.0, 0.25, 0.5, 0.75, 1.0), min_length=1)
    interpolation: Literal["linear", "lower", "higher", "midpoint", "nearest"] = "linear"

    @model_validator(mode="after")
    def _validate_quantiles(self) -> DescriptiveQuantilesParams:
        if len(self.quantiles) > 25:
            raise ValueError("At most 25 quantiles may be requested.")
        for q in self.quantiles:
            if not math.isfinite(q) or q < 0.0 or q > 1.0:
                raise ValueError("Each quantile must be a finite number within [0.0, 1.0].")
        return self


class DescriptiveFrequencyParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    top_n: int = Field(default=20, ge=1, le=100)
    include_null: bool = True


class GroupedSummaryParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    group_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    max_groups: int = Field(default=50, ge=1, le=200)


class EdaUnivariateParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    bins: int = Field(default=10, ge=2, le=50)
    top_n: int = Field(default=20, ge=1, le=100)


class PairedColumnsParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    x_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    y_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)


class CrossTabulationParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    column_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    max_categories: int = Field(default=25, ge=2, le=50)


class CorrelationMatrixParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    columns: tuple[str, ...] = Field(min_length=2, max_length=30)
    method: Literal["pearson", "spearman"] = "pearson"

    @model_validator(mode="after")
    def _validate_unique_columns(self) -> CorrelationMatrixParams:
        if len(set(self.columns)) != len(self.columns):
            raise ValueError("Correlation matrix columns must be unique.")
        return self


class DistributionComparisonParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    group_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    max_groups: int = Field(default=25, ge=2, le=100)


class BusinessGroupedKpisParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    group_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    max_groups: int = Field(default=50, ge=1, le=200)


class BusinessGrowthRateParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    period_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    max_periods: int = Field(default=100, ge=2, le=500)


class BusinessTrendParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    period_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    base_period: str | None = Field(default=None, max_length=128)
    max_periods: int = Field(default=100, ge=2, le=500)


class BusinessProfitabilityParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    revenue_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    cost_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)


# ---------------------------------------------------------------------------
# Phase 6.2 — Authorized Conditional V1 Business Analytics (manual-only)
# ---------------------------------------------------------------------------


class BusinessContributionParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    category_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    unit: str = Field(default="unspecified", min_length=1, max_length=32)
    unit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    max_categories: int = Field(default=50, ge=1, le=200)
    allow_negative_values: bool = False


class BusinessParetoParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    category_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    unit: str = Field(default="unspecified", min_length=1, max_length=32)
    unit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    pareto_threshold: float = Field(default=0.8, gt=0.0, lt=1.0)
    max_categories: int = Field(default=50, ge=1, le=200)

    @model_validator(mode="after")
    def _validate_threshold(self) -> BusinessParetoParams:
        if not math.isfinite(self.pareto_threshold):
            raise ValueError("pareto_threshold must be finite.")
        return self


class BusinessHorizontalParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    period_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    line_item_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    base_period: str | None = Field(default=None, max_length=128)
    unit: str = Field(default="unspecified", min_length=1, max_length=32)
    unit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    max_periods: int = Field(default=60, ge=2, le=200)
    max_line_items: int = Field(default=50, ge=1, le=200)


class BusinessCommonSizeParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    line_item_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    base_line_item: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    period_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    unit: str = Field(default="unspecified", min_length=1, max_length=32)
    unit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    max_line_items: int = Field(default=50, ge=1, le=200)
    max_periods: int = Field(default=24, ge=1, le=100)


class BusinessVarianceParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    actual_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    baseline_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    category_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    period_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    favorable_direction: Literal["higher_is_better", "lower_is_better"] = "higher_is_better"
    unit: str = Field(default="unspecified", min_length=1, max_length=32)
    unit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    max_items: int = Field(default=100, ge=1, le=500)


class BusinessLiquidityParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    current_assets_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    current_liabilities_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    inventory_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    cash_and_equivalents_column: str | None = Field(
        default=None, min_length=_COL_MIN, max_length=_COL_MAX
    )
    period_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    unit: str = Field(default="unspecified", min_length=1, max_length=32)
    unit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    max_periods: int = Field(default=60, ge=1, le=200)


class BusinessSolvencyParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    total_liabilities_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    total_equity_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    total_assets_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    ebit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    interest_expense_column: str | None = Field(
        default=None, min_length=_COL_MIN, max_length=_COL_MAX
    )
    period_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    unit: str = Field(default="unspecified", min_length=1, max_length=32)
    unit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    max_periods: int = Field(default=60, ge=1, le=200)


class BusinessEfficiencyParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    revenue_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    total_assets_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    cogs_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    inventory_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    accounts_receivable_column: str | None = Field(
        default=None, min_length=_COL_MIN, max_length=_COL_MAX
    )
    period_days: int = Field(default=365, ge=1, le=366)
    balance_basis: Literal["ending", "average"] = "ending"
    period_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    unit: str = Field(default="unspecified", min_length=1, max_length=32)
    unit_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    max_periods: int = Field(default=60, ge=1, le=200)


TOOL_PARAM_MODELS: dict[str, type[BaseModel]] = {
    "descriptive:summary": DescriptiveSummaryParams,
    "descriptive:mean": ColumnParam,
    "descriptive:median": ColumnParam,
    "descriptive:mode": ColumnParam,
    "descriptive:variance": DescriptiveVarianceParams,
    "descriptive:stddev": DescriptiveVarianceParams,
    "descriptive:range": ColumnParam,
    "descriptive:quantiles": DescriptiveQuantilesParams,
    "descriptive:frequency": DescriptiveFrequencyParams,
    "descriptive:skewness": ColumnParam,
    "descriptive:kurtosis": ColumnParam,
    "descriptive:grouped_summary": GroupedSummaryParams,
    "eda:univariate": EdaUnivariateParams,
    "eda:bivariate": PairedColumnsParams,
    "eda:cross_tabulation": CrossTabulationParams,
    "eda:grouped_comparison": GroupedSummaryParams,
    "eda:correlation_matrix": CorrelationMatrixParams,
    "eda:distribution_comparison": DistributionComparisonParams,
    "correlation:pearson": PairedColumnsParams,
    "correlation:spearman": PairedColumnsParams,
    "business:grouped_kpis": BusinessGroupedKpisParams,
    "business:growth_rate": BusinessGrowthRateParams,
    "business:trend_analysis": BusinessTrendParams,
    "business:profitability": BusinessProfitabilityParams,
}


class StatsOneSampleTTestParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    population_mean: float = 0.0
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    alternative: Literal["two-sided", "less", "greater"] = "two-sided"


class StatsTwoGroupNumericParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    group_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    group_1: str | None = Field(default=None, min_length=1, max_length=120)
    group_2: str | None = Field(default=None, min_length=1, max_length=120)
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    alternative: Literal["two-sided", "less", "greater"] = "two-sided"


class StatsMannWhitneyParams(StatsTwoGroupNumericParams):
    method: Literal["auto", "exact", "asymptotic"] = "auto"
    use_continuity: bool = True


class StatsPairedTTestParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    column_x: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    column_y: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    pair_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    alternative: Literal["two-sided", "less", "greater"] = "two-sided"


class StatsWilcoxonParams(StatsPairedTTestParams):
    zero_method: Literal["wilcox", "pratt", "zsplit"] = "wilcox"
    method: Literal["auto", "exact", "asymptotic", "permutation"] = "auto"
    correction: bool = False


class StatsMultiGroupParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    group_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    max_groups: int = Field(default=20, ge=2, le=50)


class StatsChiSquareParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    column_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    yates_correction: bool = False
    max_rows: int = Field(default=20, ge=2, le=50)
    max_columns: int = Field(default=20, ge=2, le=50)


class StatsFisherExactParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    column_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    alternative: Literal["two-sided", "less", "greater"] = "two-sided"


class RegressionSimpleParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    target_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    feature_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    fit_intercept: bool = True
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    split_mode: Literal["none", "random", "chronological", "group"] = "none"
    test_fraction: float = Field(default=0.2, gt=0.05, lt=0.5)
    seed: int | None = Field(default=None, ge=0, le=2_147_483_647)
    order_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    time_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    group_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)


class RegressionMultipleParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    target_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    feature_columns: tuple[str, ...] = Field(min_length=1, max_length=50)
    fit_intercept: bool = True
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    split_mode: Literal["none", "random", "chronological", "group"] = "none"
    test_fraction: float = Field(default=0.2, gt=0.05, lt=0.5)
    seed: int | None = Field(default=None, ge=0, le=2_147_483_647)
    order_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    time_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    group_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)


class RegressionEvaluationParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    actual_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    predicted_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    split_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    train_label: str = Field(default="train", min_length=1, max_length=64)
    eval_label: str = Field(default="test", min_length=1, max_length=64)
    baseline_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    group_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    time_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    include_mape: bool = False


PHASE_6_2_BUSINESS_PARAM_MODELS: dict[str, type[BaseModel]] = {
    "business:contribution": BusinessContributionParams,
    "business:pareto_analysis": BusinessParetoParams,
    "business:horizontal_analysis": BusinessHorizontalParams,
    "business:common_size": BusinessCommonSizeParams,
    "business:variance_analysis": BusinessVarianceParams,
    "business:liquidity_ratios": BusinessLiquidityParams,
    "business:solvency_ratios": BusinessSolvencyParams,
    "business:efficiency_ratios": BusinessEfficiencyParams,
}

PHASE_6_3_STATISTICS_PARAM_MODELS: dict[str, type[BaseModel]] = {
    "statistics:ttest_one_sample": StatsOneSampleTTestParams,
    "statistics:ttest_independent": StatsTwoGroupNumericParams,
    "statistics:ttest_welch": StatsTwoGroupNumericParams,
    "statistics:ttest_paired": StatsPairedTTestParams,
    "statistics:anova_one_way": StatsMultiGroupParams,
    "statistics:chi_square": StatsChiSquareParams,
    "statistics:fisher_exact": StatsFisherExactParams,
    "statistics:mann_whitney": StatsMannWhitneyParams,
    "statistics:wilcoxon": StatsWilcoxonParams,
    "statistics:kruskal_wallis": StatsMultiGroupParams,
}


class MlScalingParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    feature_columns: tuple[str, ...] = Field(min_length=1, max_length=50)
    split_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    train_label: str = Field(default="train", min_length=1, max_length=64)
    eval_label: str = Field(default="test", min_length=1, max_length=64)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    group_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    time_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    feature_range_min: float = 0.0
    feature_range_max: float = 1.0


class MlStandardScalingParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    feature_columns: tuple[str, ...] = Field(min_length=1, max_length=50)
    split_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    train_label: str = Field(default="train", min_length=1, max_length=64)
    eval_label: str = Field(default="test", min_length=1, max_length=64)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    group_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    time_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)


class _MlClassifierBaseParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    target_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    feature_columns: tuple[str, ...] = Field(min_length=1, max_length=50)
    seed: int = Field(ge=0, le=2_147_483_647)
    split_mode: Literal["random", "chronological", "group"] = "random"
    test_fraction: float = Field(default=0.2, gt=0.05, lt=0.5)
    stratify: bool = True
    positive_class: str | None = Field(default=None, min_length=1, max_length=120)
    time_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    group_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)


class MlLogisticRegressionParams(_MlClassifierBaseParams):
    max_iter: int = Field(default=200, ge=10, le=1000)
    c_regularization: float = Field(default=1.0, gt=0.0, le=1e6)


class MlDecisionTreeParams(_MlClassifierBaseParams):
    max_depth: int = Field(default=6, ge=1, le=20)
    min_samples_leaf: int = Field(default=1, ge=1, le=100)


class MlRandomForestParams(_MlClassifierBaseParams):
    n_estimators: int = Field(default=100, ge=10, le=200)
    max_depth: int = Field(default=8, ge=1, le=20)
    min_samples_leaf: int = Field(default=1, ge=1, le=100)


class MlClassificationEvaluationParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    actual_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    predicted_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    split_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    train_label: str = Field(default="train", min_length=1, max_length=64)
    eval_label: str = Field(default="test", min_length=1, max_length=64)
    score_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    positive_class: str | None = Field(default=None, min_length=1, max_length=120)
    baseline_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    group_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    time_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)


class MlKmeansParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    feature_columns: tuple[str, ...] = Field(min_length=1, max_length=50)
    n_clusters: int = Field(ge=2, le=12)
    seed: int = Field(ge=0, le=2_147_483_647)
    scale_features: Literal["standard", "minmax", "none"] = "standard"
    max_iter: int = Field(default=300, ge=10, le=500)
    n_init: int = Field(default=10, ge=1, le=20)
    exclude_columns: tuple[str, ...] = Field(default=(), max_length=50)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    silhouette_sample_size: int = Field(default=2_000, ge=50, le=5_000)


class MlClusteringEvaluationParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    feature_columns: tuple[str, ...] = Field(min_length=1, max_length=50)
    cluster_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    scale_features: Literal["standard", "minmax", "none"] = "standard"
    exclude_columns: tuple[str, ...] = Field(default=(), max_length=50)
    row_id_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    seed: int = Field(default=0, ge=0, le=2_147_483_647)
    silhouette_sample_size: int = Field(default=2_000, ge=50, le=5_000)


class _MlForecastBaseParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    time_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    value_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    horizon: int = Field(ge=1, le=365)
    forecast_mode: Literal["fixed_origin", "rolling"] = "fixed_origin"
    seasonal_period: int = Field(default=1, ge=1, le=366)
    expected_frequency: str | None = Field(default=None, min_length=1, max_length=16)
    include_mape: bool = True


class MlForecastNaiveParams(_MlForecastBaseParams):
    pass


class MlForecastMovingAverageParams(_MlForecastBaseParams):
    window: int = Field(ge=2, le=365)


class MlForecastEvaluationParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    time_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    actual_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    predicted_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    split_column: str = Field(min_length=_COL_MIN, max_length=_COL_MAX)
    train_label: str = Field(default="train", min_length=1, max_length=64)
    eval_label: str = Field(default="test", min_length=1, max_length=64)
    baseline_column: str | None = Field(default=None, min_length=_COL_MIN, max_length=_COL_MAX)
    seasonal_period: int = Field(default=1, ge=1, le=366)
    expected_frequency: str | None = Field(default=None, min_length=1, max_length=16)
    include_mape: bool = True


PHASE_6_4_REGRESSION_PARAM_MODELS: dict[str, type[BaseModel]] = {
    "regression:linear_simple": RegressionSimpleParams,
    "regression:linear_multiple": RegressionMultipleParams,
    "ml:regression_evaluation": RegressionEvaluationParams,
}

PHASE_6_5A_ML_PARAM_MODELS: dict[str, type[BaseModel]] = {
    "preprocessing:standard_scale": MlStandardScalingParams,
    "preprocessing:minmax_scale": MlScalingParams,
    "ml:logistic_regression": MlLogisticRegressionParams,
    "ml:decision_tree": MlDecisionTreeParams,
    "ml:random_forest": MlRandomForestParams,
    "ml:classification_evaluation": MlClassificationEvaluationParams,
}

PHASE_6_5B_ML_PARAM_MODELS: dict[str, type[BaseModel]] = {
    "ml:kmeans": MlKmeansParams,
    "ml:clustering_evaluation": MlClusteringEvaluationParams,
    "ml:forecast_naive": MlForecastNaiveParams,
    "ml:forecast_moving_average": MlForecastMovingAverageParams,
    "ml:forecast_evaluation": MlForecastEvaluationParams,
}

ALL_MANUAL_TOOL_PARAM_MODELS: dict[str, type[BaseModel]] = {
    **TOOL_PARAM_MODELS,
    **PHASE_6_2_BUSINESS_PARAM_MODELS,
    **PHASE_6_3_STATISTICS_PARAM_MODELS,
    **PHASE_6_4_REGRESSION_PARAM_MODELS,
    **PHASE_6_5A_ML_PARAM_MODELS,
    **PHASE_6_5B_ML_PARAM_MODELS,
}
