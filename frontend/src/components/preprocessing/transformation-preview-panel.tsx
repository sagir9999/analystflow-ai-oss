"use client";

import { AlertTriangle, CheckCircle2, Info } from "lucide-react";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { StatusLabel } from "@/components/ui/status-label";
import type { PreviewCellValue } from "@/types/dataset";
import type { TransformationPreview, TransformationProposal } from "@/types/preprocessing";

function formatCell(val: PreviewCellValue): string {
  if (val === null) return "NULL";
  if (typeof val === "boolean") return val ? "true" : "false";
  return String(val);
}

export interface TransformationPreviewPanelProps {
  readonly proposal: TransformationProposal;
  readonly preview: TransformationPreview;
}

/**
 * Displays non-mutating backend transformation preview strictly differentiating
 * exact full-dataset impact counts from sample-only representative rows.
 */
export function TransformationPreviewPanel({
  proposal,
  preview,
}: TransformationPreviewPanelProps) {
  return (
    <Card>
      <CardHeader className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
            Transformation Preview — Proposal v{proposal.proposal_version}
          </h3>
          <p className="mt-0.5 text-xs text-[var(--color-text-secondary)]">
            Source version:{" "}
            <code className="font-mono text-[var(--color-text-primary)]">
              {preview.source_dataset_version_id}
            </code>{" "}
            · Canonical hash:{" "}
            <code className="font-mono text-[var(--color-text-primary)]">
              {proposal.canonical_hash.slice(0, 12)}…
            </code>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusLabel
            tone={preview.requires_g2 ? "warning" : "success"}
            label={`${preview.materiality_tier} · ${preview.requires_g2 ? "G2 Required" : "G2 Optional"}`}
          />
          <StatusLabel tone="neutral" label="Source Modified: No" />
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Exact Full-Dataset Impacts */}
        <section aria-label="Exact full-dataset impact summary" className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-text-muted)]">
              Exact Full-Dataset Impacts
            </h4>
            <StatusLabel tone="info" label="Exact (not sampled)" />
          </div>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
              <dt className="text-[11px] text-[var(--color-text-muted)]">Rows Before → After</dt>
              <dd className="mt-1 font-mono text-sm font-semibold text-[var(--color-text-primary)]">
                {preview.rows_before} → {preview.rows_after}
              </dd>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
              <dt className="text-[11px] text-[var(--color-text-muted)]">Rows Removed</dt>
              <dd className="mt-1 font-mono text-sm font-semibold text-[var(--color-text-primary)]">
                {preview.rows_removed}
              </dd>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
              <dt className="text-[11px] text-[var(--color-text-muted)]">Cells Changed</dt>
              <dd className="mt-1 font-mono text-sm font-semibold text-[var(--color-text-primary)]">
                {preview.total_cells_changed}
              </dd>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
              <dt className="text-[11px] text-[var(--color-text-muted)]">Nulls Before → After</dt>
              <dd className="mt-1 font-mono text-sm font-semibold text-[var(--color-text-primary)]">
                {preview.total_nulls_before} → {preview.total_nulls_after}
              </dd>
            </div>
          </dl>
        </section>

        {/* Governance notice */}
        {preview.requires_g2 ? (
          <div className="flex items-start gap-2 rounded-lg border border-[var(--color-status-warning-border)] bg-[var(--color-bg-inset)] p-3 text-xs text-[var(--color-text-secondary)]">
            <AlertTriangle
              aria-hidden="true"
              className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-status-warning-text)]"
            />
            <p>
              <strong>Backend policy requires Gate G2 approval</strong> (tier{" "}
              <code className="font-mono">{preview.materiality_tier}</code>) before this recipe can
              execute. Previewing does not modify the source dataset.
            </p>
          </div>
        ) : (
          <div className="flex items-start gap-2 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3 text-xs text-[var(--color-text-secondary)]">
            <CheckCircle2
              aria-hidden="true"
              className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-status-success-text)]"
            />
            <p>
              <strong>Allowlisted non-material recipe ({preview.materiality_tier}):</strong>{" "}
              {preview.g2_skip_justification ??
                "Permitted to execute without separate G2 approval; an audit justification will be recorded."}
            </p>
          </div>
        )}

        {/* Warnings & Data Loss */}
        {preview.potential_data_loss || preview.warnings.length > 0 ? (
          <div
            role="status"
            className="space-y-1.5 rounded-lg border border-[var(--color-status-warning-border)] bg-[var(--color-bg-inset)] p-3 text-xs"
          >
            {preview.potential_data_loss ? (
              <p className="font-semibold text-[var(--color-status-warning-text)]">
                Potential data loss detected (row removal, value clipping, truncation, or merge).
              </p>
            ) : null}
            {preview.warnings.length > 0 ? (
              <ul className="list-disc space-y-1 pl-4 text-[var(--color-text-secondary)]">
                {preview.warnings.map((warning, idx) => (
                  <li key={`${idx}-${warning.slice(0, 20)}`}>{warning}</li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        {/* Per-Step Impacts */}
        <section aria-label="Per-step impact breakdown" className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-text-muted)]">
            Step-by-Step Exact Impacts
          </h4>
          <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
            <table className="w-full min-w-[540px] border-collapse text-left text-xs">
              <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-muted)]">
                <tr>
                  <th className="px-3 py-2 font-medium">#</th>
                  <th className="px-3 py-2 font-medium">Tool</th>
                  <th className="px-3 py-2 font-medium">Rows</th>
                  <th className="px-3 py-2 font-medium">Cells Changed</th>
                  <th className="px-3 py-2 font-medium">Nulls</th>
                  <th className="px-3 py-2 font-medium">Tier / G2</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--color-border-subtle)]">
                {preview.step_impacts.map((imp) => (
                  <tr key={imp.step_index}>
                    <td className="px-3 py-2 font-mono">{imp.step_index + 1}</td>
                    <td className="px-3 py-2 font-mono text-[var(--color-text-primary)]">
                      {imp.tool_id}
                    </td>
                    <td className="px-3 py-2 font-mono">
                      {imp.rows_before} → {imp.rows_after}
                    </td>
                    <td className="px-3 py-2 font-mono">{imp.cells_changed}</td>
                    <td className="px-3 py-2 font-mono">
                      {imp.nulls_before} → {imp.nulls_after}
                    </td>
                    <td className="px-3 py-2">
                      <StatusLabel
                        tone={imp.requires_g2 ? "warning" : "success"}
                        label={`${imp.materiality_tier} · ${imp.requires_g2 ? "G2" : "No G2"}`}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {/* Schema Before / After */}
        <section aria-label="Schema comparison" className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div className="rounded-lg border border-[var(--color-border-subtle)] p-3">
            <h4 className="mb-2 text-xs font-semibold text-[var(--color-text-primary)]">
              Schema Before ({preview.schema_before.length} cols)
            </h4>
            <ul className="space-y-1 text-xs">
              {preview.schema_before.map((col) => (
                <li key={col.name} className="flex items-center justify-between gap-2 font-mono">
                  <span className="truncate text-[var(--color-text-primary)]">{col.name}</span>
                  <span className="shrink-0 text-[var(--color-text-muted)]">{col.dtype}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-lg border border-[var(--color-border-subtle)] p-3">
            <h4 className="mb-2 text-xs font-semibold text-[var(--color-text-primary)]">
              Schema After ({preview.schema_after.length} cols)
            </h4>
            <ul className="space-y-1 text-xs">
              {preview.schema_after.map((col) => (
                <li key={col.name} className="flex items-center justify-between gap-2 font-mono">
                  <span className="truncate text-[var(--color-text-primary)]">{col.name}</span>
                  <span className="shrink-0 text-[var(--color-text-muted)]">{col.dtype}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Representative Sample Rows (Sample-Only!) */}
        <section aria-label="Representative sample rows" className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-text-muted)]">
              Representative Sample Rows ({preview.sample_row_count})
            </h4>
            <StatusLabel tone="neutral" label="Sample only (not full dataset)" />
          </div>
          <p className="flex items-center gap-1.5 text-[11px] text-[var(--color-text-muted)]">
            <Info aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
            Sample rows illustrate shape and formatting only; impact counts above are exact over
            the full dataset.
          </p>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <div className="space-y-1">
              <p className="text-[11px] font-medium text-[var(--color-text-secondary)]">Before</p>
              <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
                <table className="w-full min-w-[320px] border-collapse text-left text-xs">
                  <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-muted)]">
                    <tr>
                      {preview.schema_before.map((col) => (
                        <th key={col.name} className="whitespace-nowrap px-2.5 py-1.5 font-mono">
                          {col.name}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--color-border-subtle)]">
                    {preview.representative_before.length === 0 ? (
                      <tr>
                        <td
                          colSpan={Math.max(1, preview.schema_before.length)}
                          className="px-2.5 py-3 text-[var(--color-text-muted)]"
                        >
                          No sample rows available.
                        </td>
                      </tr>
                    ) : (
                      preview.representative_before.map((row, rIdx) => (
                        <tr key={`b-${rIdx}`}>
                          {row.map((cell, cIdx) => (
                            <td
                              key={`b-${rIdx}-${cIdx}`}
                              className={`whitespace-nowrap px-2.5 py-1.5 font-mono ${
                                cell === null
                                  ? "italic text-[var(--color-text-muted)]"
                                  : "text-[var(--color-text-primary)]"
                              }`}
                            >
                              {formatCell(cell)}
                            </td>
                          ))}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="space-y-1">
              <p className="text-[11px] font-medium text-[var(--color-text-secondary)]">After</p>
              <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
                <table className="w-full min-w-[320px] border-collapse text-left text-xs">
                  <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-muted)]">
                    <tr>
                      {preview.schema_after.map((col) => (
                        <th key={col.name} className="whitespace-nowrap px-2.5 py-1.5 font-mono">
                          {col.name}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--color-border-subtle)]">
                    {preview.representative_after.length === 0 ? (
                      <tr>
                        <td
                          colSpan={Math.max(1, preview.schema_after.length)}
                          className="px-2.5 py-3 text-[var(--color-text-muted)]"
                        >
                          No sample rows available after transformation.
                        </td>
                      </tr>
                    ) : (
                      preview.representative_after.map((row, rIdx) => (
                        <tr key={`a-${rIdx}`}>
                          {row.map((cell, cIdx) => (
                            <td
                              key={`a-${rIdx}-${cIdx}`}
                              className={`whitespace-nowrap px-2.5 py-1.5 font-mono ${
                                cell === null
                                  ? "italic text-[var(--color-text-muted)]"
                                  : "text-[var(--color-text-primary)]"
                              }`}
                            >
                              {formatCell(cell)}
                            </td>
                          ))}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </section>
      </CardContent>
    </Card>
  );
}
