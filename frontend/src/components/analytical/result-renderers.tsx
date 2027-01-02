"use client";

import type { AnalyticalResultRead } from "@/types/analytical";

export function formatValue(val: unknown): string {
  if (val === null || val === undefined) return "NULL (undefined)";
  if (typeof val === "boolean") return val ? "true" : "false";
  if (typeof val === "number") {
    if (!Number.isFinite(val)) return "non-finite";
    return Number.isInteger(val) ? String(val) : val.toPrecision(12).replace(/\.?0+$/, "");
  }
  if (typeof val === "string") return val;
  try {
    const raw = JSON.stringify(val);
    return raw.length > 240 ? `${raw.slice(0, 240)}… [truncated]` : raw;
  } catch {
    return "[unserializable]";
  }
}

function asRecord(val: unknown): Record<string, unknown> | null {
  return typeof val === "object" && val !== null && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : null;
}

function asRecords(val: unknown): Array<Record<string, unknown>> {
  if (!Array.isArray(val)) return [];
  return val.filter((item): item is Record<string, unknown> => asRecord(item) !== null);
}

function BarSeries({
  title,
  items,
}: {
  readonly title: string;
  readonly items: readonly { readonly label: string; readonly value: number }[];
}) {
  const maxVal = Math.max(...items.map((i) => Math.abs(i.value)), 0);
  if (items.length === 0 || maxVal <= 0) return null;
  return (
    <figure className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
      <figcaption className="mb-2 text-xs font-medium text-[var(--color-text-secondary)]">
        {title}
      </figcaption>
      <div className="space-y-1.5" role="list" aria-label={title}>
        {items.slice(0, 20).map((item, idx) => {
          const pct = Math.min(100, Math.round((Math.abs(item.value) / maxVal) * 100));
          return (
            <div
              key={`${item.label}-${idx}`}
              role="listitem"
              className="grid grid-cols-[minmax(72px,140px)_1fr_auto] items-center gap-2 text-xs"
            >
              <span
                className="truncate font-mono text-[var(--color-text-secondary)]"
                title={item.label}
              >
                {item.label}
              </span>
              <div className="h-3 w-full overflow-hidden rounded bg-[var(--color-bg-surface)]">
                <div
                  className="h-full rounded bg-[var(--color-accent-primary)]"
                  style={{ width: `${Math.max(pct, item.value !== 0 ? 2 : 0)}%` }}
                  aria-hidden="true"
                />
              </div>
              <span className="font-mono text-[var(--color-text-primary)]">
                {formatValue(item.value)}
              </span>
            </div>
          );
        })}
      </div>
    </figure>
  );
}

function DynamicTable({
  caption,
  columns,
  rows,
  maxRows = 50,
}: {
  readonly caption: string;
  readonly columns: readonly { readonly key: string; readonly label: string }[];
  readonly rows: readonly Record<string, unknown>[];
  readonly maxRows?: number;
}) {
  if (rows.length === 0) return null;
  const shown = rows.slice(0, maxRows);
  return (
    <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
      <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className="whitespace-nowrap px-3 py-2 font-medium">
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-[var(--color-border-subtle)] font-mono">
          {shown.map((row, idx) => (
            <tr key={idx}>
              {columns.map((c) => (
                <td key={c.key} className="whitespace-nowrap px-3 py-1.5 text-[var(--color-text-primary)]">
                  {formatValue(row[c.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > maxRows ? (
        <p className="border-t border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-1 text-[11px] text-[var(--color-text-muted)]">
          Showing first {maxRows} of {rows.length} rows. Download JSON export for complete output.
        </p>
      ) : null}
    </div>
  );
}

export function SafeKeyValueTable({
  caption,
  data,
  units = {},
  maxKeys = 60,
}: {
  readonly caption: string;
  readonly data: Record<string, unknown>;
  readonly units?: Readonly<Record<string, string>>;
  readonly maxKeys?: number;
}) {
  const entries = Object.entries(data);
  const shown = entries.slice(0, maxKeys);
  return (
    <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
      <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
          <tr>
            <th scope="col" className="px-3 py-2 font-medium">Metric / Field</th>
            <th scope="col" className="px-3 py-2 font-medium">Value</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[var(--color-border-subtle)]">
          {shown.map(([k, val]) => (
            <tr key={k}>
              <th scope="row" className="px-3 py-1.5 font-medium text-[var(--color-text-secondary)]">
                {k}
              </th>
              <td className="break-words px-3 py-1.5 font-mono text-[var(--color-text-primary)]">
                {formatValue(val)}
                {units[k] ? (
                  <span className="ml-1 text-[var(--color-text-muted)]">({units[k]})</span>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {entries.length > maxKeys ? (
        <p className="border-t border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-1 text-[11px] text-[var(--color-text-muted)]">
          Showing first {maxKeys} of {entries.length} fields. Use JSON Export for full payload.
        </p>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 1. Business & Financial Analytics Family (`business:*` Phase 6.2)
// ---------------------------------------------------------------------------
function BusinessResultRenderer({ result }: { readonly result: AnalyticalResultRead }) {
  const v = result.values;
  const tid = result.tool_id;
  const items = asRecords(v.items);

  if (tid === "business:contribution" && items.length > 0) {
    return (
      <div className="space-y-3">
        <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
          Total: {formatValue(v.total_value)} {typeof v.unit === "string" ? v.unit : ""}
        </p>
        <BarSeries
          title="Contribution share (%)"
          items={items
            .filter((i) => typeof i.contribution_pct === "number")
            .map((i) => ({ label: String(i.category), value: Number(i.contribution_pct) }))}
        />
        <DynamicTable
          caption="Contribution breakdown"
          columns={[
            { key: "category", label: "Category" },
            { key: "value", label: "Value" },
            { key: "contribution_share", label: "Share" },
            { key: "contribution_pct", label: "Share (%)" },
          ]}
          rows={items}
        />
      </div>
    );
  }

  if (tid === "business:pareto_analysis" && items.length > 0) {
    return (
      <div className="space-y-3">
        <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
          Total: {formatValue(v.total_value)} · Vital-few threshold:{" "}
          {formatValue(v.pareto_threshold)} · Categories in vital few:{" "}
          {formatValue(v.threshold_category_count)}
        </p>
        <DynamicTable
          caption="Pareto ranking"
          columns={[
            { key: "category", label: "Category" },
            { key: "value", label: "Value" },
            { key: "share", label: "Share" },
            { key: "cumulative_share", label: "Cumulative" },
            { key: "in_vital_few", label: "Vital Few" },
          ]}
          rows={items}
        />
      </div>
    );
  }

  if (tid === "business:horizontal_analysis" && Array.isArray(v.series)) {
    const series = asRecords(v.series);
    return (
      <div className="space-y-3">
        {series.map((s, idx) => (
          <div key={idx} className="space-y-1">
            <p className="text-xs font-medium text-[var(--color-text-primary)]">
              Line Item: {formatValue(s.line_item)}
            </p>
            <DynamicTable
              caption={`Horizontal analysis ${formatValue(s.line_item)}`}
              columns={[
                { key: "period", label: "Period" },
                { key: "value", label: "Value" },
                { key: "change_vs_prior", label: "Δ vs Prior" },
                { key: "pct_change_vs_prior", label: "% vs Prior" },
                { key: "pct_change_vs_base", label: "% vs Base" },
              ]}
              rows={asRecords(s.periods)}
            />
          </div>
        ))}
      </div>
    );
  }

  if (tid === "business:common_size" && Array.isArray(v.periods)) {
    const periods = asRecords(v.periods);
    return (
      <div className="space-y-3">
        <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
          Base line item: {formatValue(v.base_line_item)}
        </p>
        {periods.map((per, idx) => (
          <div key={idx} className="space-y-1">
            <p className="text-xs font-medium text-[var(--color-text-primary)]">
              Period: {formatValue(per.period)} (base: {formatValue(per.base_value)})
            </p>
            <DynamicTable
              caption={`Common-size ${formatValue(per.period)}`}
              columns={[
                { key: "line_item", label: "Line Item" },
                { key: "value", label: "Value" },
                { key: "common_size_pct", label: "Common Size (%)" },
              ]}
              rows={asRecords(per.items)}
            />
          </div>
        ))}
      </div>
    );
  }

  if (tid === "business:variance_analysis" && items.length > 0) {
    return (
      <div className="space-y-3">
        <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
          Actual: {formatValue(v.total_actual)} · Baseline: {formatValue(v.total_baseline)} ·
          Direction: {formatValue(v.favorable_direction)}
        </p>
        <DynamicTable
          caption="Variance analysis"
          columns={[
            { key: "category", label: "Category" },
            { key: "actual", label: "Actual" },
            { key: "baseline", label: "Baseline" },
            { key: "variance", label: "Variance" },
            { key: "variance_pct", label: "Variance (%)" },
            { key: "favorability", label: "Favorability" },
          ]}
          rows={items}
        />
      </div>
    );
  }

  if (
    (tid === "business:liquidity_ratios" ||
      tid === "business:solvency_ratios" ||
      tid === "business:efficiency_ratios") &&
    items.length > 0
  ) {
    const keys = Array.from(new Set(items.flatMap((row) => Object.keys(row))));
    return (
      <div className="space-y-2">
        <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
          Unit: {formatValue(v.unit ?? "ratio")}
          {v.balance_basis !== undefined ? ` · Balance basis: ${formatValue(v.balance_basis)}` : ""}
          {v.period_days !== undefined ? ` · Period days: ${formatValue(v.period_days)}` : ""}
          {v.annualized !== undefined ? ` · Annualized: ${formatValue(v.annualized)}` : ""}
        </p>
        <DynamicTable
          caption={`${tid} ratios`}
          columns={keys.map((k) => ({ key: k, label: k }))}
          rows={items}
        />
      </div>
    );
  }

  return <SafeKeyValueTable caption={tid} data={v} units={result.units} />;
}

// ---------------------------------------------------------------------------
// 2. Statistical Hypothesis Testing Family (`statistics:*`)
// ---------------------------------------------------------------------------
function StatisticsResultRenderer({ result }: { readonly result: AnalyticalResultRead }) {
  const v = result.values;
  const ci = asRecord(v.confidence_interval);
  const effect = asRecord(v.effect_size);
  const diag = asRecord(v.diagnostics);

  const summaryRows: Array<Record<string, unknown>> = [
    { metric: "statistic", value: v.statistic },
    { metric: "p_value", value: v.p_value },
    { metric: "alpha", value: v.alpha },
    { metric: "alternative", value: v.alternative },
    { metric: "df", value: v.df },
    { metric: "method_used", value: v.method_used },
    { metric: "odds_ratio", value: v.odds_ratio },
    { metric: "odds_ratio_status", value: v.odds_ratio_status },
  ].filter((r) => r.value !== undefined);

  return (
    <div className="space-y-3">
      {typeof v.null_hypothesis === "string" ? (
        <p className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-xs text-[var(--color-text-secondary)]">
          <strong>H₀:</strong> {v.null_hypothesis}
        </p>
      ) : null}
      <DynamicTable
        caption="Hypothesis test summary"
        columns={[
          { key: "metric", label: "Statistic" },
          { key: "value", label: "Value" },
        ]}
        rows={summaryRows}
      />
      {ci ? <SafeKeyValueTable caption="Confidence interval" data={ci} /> : null}
      {effect ? <SafeKeyValueTable caption="Effect size" data={effect} /> : null}
      {diag ? <SafeKeyValueTable caption="Assumption diagnostics" data={diag} /> : null}
      {typeof v.interpretation_note === "string" ? (
        <p className="text-[11px] text-[var(--color-text-muted)]">{v.interpretation_note}</p>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 3. Linear Regression & Evaluation Family (`regression:*`, `ml:regression_evaluation`)
// ---------------------------------------------------------------------------
function RegressionResultRenderer({ result }: { readonly result: AnalyticalResultRead }) {
  const v = result.values;
  const coefs = asRecords(v.coefficients);
  const fit = asRecord(v.fit_metrics);
  const diag = asRecord(v.diagnostics);
  const oos = asRecord(v.out_of_sample);
  const modelM = asRecord(v.model_metrics);
  const baseM = asRecord(v.baseline_metrics);

  return (
    <div className="space-y-3">
      {typeof v.evaluation_scope === "string" || typeof v.inference_convention === "string" ? (
        <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
          Scope: {formatValue(v.evaluation_scope)} · Inference:{" "}
          {formatValue(v.inference_convention)}
        </p>
      ) : null}
      {coefs.length > 0 ? (
        <DynamicTable
          caption="OLS coefficients"
          columns={[
            { key: "term", label: "Term" },
            { key: "estimate", label: "Estimate" },
            { key: "std_error", label: "Std Error" },
            { key: "t_statistic", label: "t" },
            { key: "p_value", label: "p-value" },
            { key: "ci_lower", label: "CI Lower" },
            { key: "ci_upper", label: "CI Upper" },
          ]}
          rows={coefs}
        />
      ) : null}
      {fit ? <SafeKeyValueTable caption="Fit metrics" data={fit} /> : null}
      {oos ? <SafeKeyValueTable caption="Out-of-sample evaluation" data={oos} /> : null}
      {modelM && baseM ? (
        <ModelBaselineTable
          caption="Regression model vs baseline"
          modelMetrics={modelM}
          baselineMetrics={baseM}
          keys={["n", "mae", "mse", "rmse", "r2_centered", "mape", "bias"]}
        />
      ) : null}
      {diag ? <SafeKeyValueTable caption="Regression diagnostics" data={diag} /> : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 4. Training-Only Scaling Family (`preprocessing:{standard,minmax}_scale`)
// ---------------------------------------------------------------------------
function ScalingResultRenderer({ result }: { readonly result: AnalyticalResultRead }) {
  const v = result.values;
  const params = asRecords(v.parameters);
  const keys = Array.from(new Set(params.flatMap((row) => Object.keys(row))));
  return (
    <div className="space-y-3">
      <p className="rounded-md border border-[var(--color-status-warning-border)] bg-[var(--color-status-warning-bg)] px-3 py-2 text-[11px] text-[var(--color-status-warning-text)]">
        <strong>Material persistence:</strong>{" "}
        {formatValue(v.material_transformation_persisted)}
        {Array.isArray(v.required_gates)
          ? ` · Backend required gates: ${v.required_gates.map(String).join(", ")}`
          : ""}
        {typeof v.fitted_on === "string" ? ` · Fitted on: ${v.fitted_on}` : ""}
      </p>
      <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
        n_train={formatValue(v.n_train)} · n_eval={formatValue(v.n_eval)}
        {Array.isArray(v.constant_features_skipped) && v.constant_features_skipped.length > 0
          ? ` · Skipped constant: ${v.constant_features_skipped.join(", ")}`
          : ""}
      </p>
      {params.length > 0 ? (
        <DynamicTable
          caption="Training-only scaler parameters"
          columns={keys.map((k) => ({ key: k, label: k }))}
          rows={params}
        />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Shared Model vs Baseline Side-by-Side Table
// ---------------------------------------------------------------------------
function ModelBaselineTable({
  caption,
  modelMetrics,
  baselineMetrics,
  keys,
}: {
  readonly caption: string;
  readonly modelMetrics: Record<string, unknown>;
  readonly baselineMetrics: Record<string, unknown>;
  readonly keys: readonly string[];
}) {
  const rows = keys
    .filter((k) => k in modelMetrics || k in baselineMetrics)
    .map((k) => ({
      metric: k,
      model: modelMetrics[k],
      baseline: baselineMetrics[k],
    }));
  return (
    <DynamicTable
      caption={caption}
      columns={[
        { key: "metric", label: "Metric" },
        { key: "model", label: "Model / Forecast" },
        { key: "baseline", label: "Baseline (same rows)" },
      ]}
      rows={rows}
    />
  );
}

// ---------------------------------------------------------------------------
// 5. Classification Family (`ml:{logistic_regression,decision_tree,random_forest,classification_evaluation}`)
// ---------------------------------------------------------------------------
function ClassificationResultRenderer({ result }: { readonly result: AnalyticalResultRead }) {
  const v = result.values;
  const modelM = asRecord(v.model_metrics);
  const baseM = asRecord(v.baseline_metrics);
  const interp = asRecord(v.interpretability);
  const labels = Array.isArray(modelM?.labels) ? modelM.labels.map(String) : [];
  const cm = Array.isArray(modelM?.confusion_matrix) ? modelM.confusion_matrix : [];

  return (
    <div className="space-y-3">
      <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
        n_train={formatValue(v.n_train)} · n_eval={formatValue(v.n_eval)} · positive_class=
        {formatValue(v.positive_class)} · baseline={formatValue(v.baseline_method ?? v.baseline_provenance)}
      </p>
      {modelM && baseM ? (
        <ModelBaselineTable
          caption="Classification model vs baseline"
          modelMetrics={modelM}
          baselineMetrics={baseM}
          keys={[
            "n",
            "accuracy",
            "precision_macro",
            "recall_macro",
            "f1_macro",
            "precision_weighted",
            "recall_weighted",
            "f1_weighted",
            "roc_auc",
            "roc_auc_status",
          ]}
        />
      ) : null}
      {labels.length > 0 && cm.length === labels.length ? (
        <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
          <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs font-mono">
            <caption className="sr-only">Confusion matrix (rows: actual, columns: predicted)</caption>
            <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
              <tr>
                <th scope="col" className="px-3 py-2 font-sans font-medium">Actual \ Pred</th>
                {labels.map((lbl) => (
                  <th key={lbl} scope="col" className="px-3 py-2">{lbl}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--color-border-subtle)]">
              {labels.map((actualLbl, rIdx) => {
                const rowVals = Array.isArray(cm[rIdx]) ? (cm[rIdx] as unknown[]) : [];
                return (
                  <tr key={actualLbl}>
                    <th scope="row" className="px-3 py-1.5 text-[var(--color-text-secondary)]">
                      {actualLbl}
                    </th>
                    {labels.map((predLbl, cIdx) => (
                      <td key={predLbl} className="px-3 py-1.5 text-[var(--color-text-primary)]">
                        {formatValue(rowVals[cIdx])}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
      {interp && Array.isArray(interp.importances) ? (
        <DynamicTable
          caption="Feature importances"
          columns={[
            { key: "feature", label: "Feature" },
            { key: "importance", label: "Importance" },
          ]}
          rows={asRecords(interp.importances)}
        />
      ) : interp ? (
        <SafeKeyValueTable caption="Model interpretability" data={interp} />
      ) : null}
      <p className="font-mono text-[11px] text-[var(--color-text-muted)]">
        seed={formatValue(v.seed)} · threads_limited_to={formatValue(v.threads_limited_to)} ·
        serialization_disabled={formatValue(v.serialization_disabled)}
        {v.converged !== undefined ? ` · converged=${formatValue(v.converged)}` : ""}
      </p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 6. Clustering Family (`ml:{kmeans,clustering_evaluation}`)
// ---------------------------------------------------------------------------
function ClusteringResultRenderer({ result }: { readonly result: AnalyticalResultRead }) {
  const v = result.values;
  const dist = asRecords(v.cluster_distribution);
  const centers = asRecords(v.cluster_centers_in_clustering_space);
  const centerRows = centers.map((c) => ({
    cluster_label: c.cluster_label,
    ...(asRecord(c.center) ?? {}),
  }));
  const centerKeys = Array.from(new Set(centerRows.flatMap((r) => Object.keys(r))));

  return (
    <div className="space-y-3">
      <SafeKeyValueTable
        caption="Clustering validity indices"
        data={{
          n_samples: v.n_samples,
          n_clusters_observed: v.n_clusters_observed,
          inertia: v.inertia,
          silhouette_score: v.silhouette_score,
          silhouette_subsampled: v.silhouette_subsampled,
          silhouette_sample_size_used: v.silhouette_sample_size_used,
          davies_bouldin_score: v.davies_bouldin_score,
          calinski_harabasz_score: v.calinski_harabasz_score,
          scale_features: v.scale_features,
          labels_are_arbitrary_nominal: v.labels_are_arbitrary_nominal,
        }}
      />
      {dist.length > 0 ? (
        <div className="space-y-2">
          <BarSeries
            title="Cluster observation counts (nominal labels — not rankings)"
            items={dist.map((d) => ({
              label: `Cluster ${formatValue(d.cluster_label)}`,
              value: Number(d.count ?? 0),
            }))}
          />
          <DynamicTable
            caption="Cluster distribution"
            columns={[
              { key: "cluster_label", label: "Nominal Label" },
              { key: "count", label: "Count" },
              { key: "proportion", label: "Proportion" },
            ]}
            rows={dist}
          />
        </div>
      ) : null}
      {centerRows.length > 0 ? (
        <DynamicTable
          caption="Cluster centers (clustering space)"
          columns={centerKeys.map((k) => ({ key: k, label: k }))}
          rows={centerRows}
        />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 7. Forecasting Family (`ml:{forecast_naive,forecast_moving_average,forecast_evaluation}`)
// ---------------------------------------------------------------------------
function ForecastingResultRenderer({ result }: { readonly result: AnalyticalResultRead }) {
  const v = result.values;
  const modelM = asRecord(v.model_metrics);
  const baseM = asRecord(v.baseline_metrics);
  const forecasts = asRecords(v.forecasts);
  const forecastKeys = Array.from(new Set(forecasts.flatMap((r) => Object.keys(r))));

  return (
    <div className="space-y-3">
      <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
        n_train={formatValue(v.n_train)} ·{" "}
        {v.horizon !== undefined ? `horizon=${formatValue(v.horizon)}` : `n_eval=${formatValue(v.n_eval)}`}
        {v.forecast_mode !== undefined ? ` · mode=${formatValue(v.forecast_mode)}` : ""}
        {v.seasonal_period !== undefined ? ` · seasonal_period=${formatValue(v.seasonal_period)}` : ""}
        {v.expected_frequency !== undefined ? ` · freq=${formatValue(v.expected_frequency)}` : ""}
      </p>
      {modelM && baseM ? (
        <ModelBaselineTable
          caption="Forecast vs baseline accuracy metrics"
          modelMetrics={modelM}
          baselineMetrics={baseM}
          keys={[
            "n",
            "mae",
            "mse",
            "rmse",
            "bias",
            "mape",
            "mape_zero_actual_excluded_count",
            "smape",
            "mase",
            "mase_denominator_train_only",
          ]}
        />
      ) : null}
      {forecasts.length > 0 ? (
        <DynamicTable
          caption="Forecast horizon table"
          columns={forecastKeys.map((k) => ({ key: k, label: k }))}
          rows={forecasts}
        />
      ) : null}
    </div>
  );
}

export function renderSpecializedResult(result: AnalyticalResultRead): React.ReactNode | null {
  const tid = result.tool_id;
  if (
    tid === "business:contribution" ||
    tid === "business:pareto_analysis" ||
    tid === "business:horizontal_analysis" ||
    tid === "business:common_size" ||
    tid === "business:variance_analysis" ||
    tid === "business:liquidity_ratios" ||
    tid === "business:solvency_ratios" ||
    tid === "business:efficiency_ratios"
  ) {
    return <BusinessResultRenderer result={result} />;
  }
  if (tid.startsWith("statistics:")) {
    return <StatisticsResultRenderer result={result} />;
  }
  if (tid.startsWith("regression:") || tid === "ml:regression_evaluation") {
    return <RegressionResultRenderer result={result} />;
  }
  if (tid === "preprocessing:standard_scale" || tid === "preprocessing:minmax_scale") {
    return <ScalingResultRenderer result={result} />;
  }
  if (
    tid === "ml:logistic_regression" ||
    tid === "ml:decision_tree" ||
    tid === "ml:random_forest" ||
    tid === "ml:classification_evaluation"
  ) {
    return <ClassificationResultRenderer result={result} />;
  }
  if (tid === "ml:kmeans" || tid === "ml:clustering_evaluation") {
    return <ClusteringResultRenderer result={result} />;
  }
  if (
    tid === "ml:forecast_naive" ||
    tid === "ml:forecast_moving_average" ||
    tid === "ml:forecast_evaluation"
  ) {
    return <ForecastingResultRenderer result={result} />;
  }
  return null;
}
