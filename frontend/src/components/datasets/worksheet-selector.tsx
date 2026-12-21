"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { WorksheetSelectionResult } from "@/types/dataset";

export interface WorksheetSelectorProps {
  readonly datasetId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly onSelected: (result: WorksheetSelectionResult) => void;
}

/**
 * Inspects immutable V0 XLSX worksheets read-only and submits a worksheet + header-row selection
 * to materialize an immutable V1 Parquet version without altering V0 bytes.
 */
export function WorksheetSelector({
  datasetId,
  userId,
  workspaceId,
  onSelected,
}: WorksheetSelectorProps) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const [headerRowIndex, setHeaderRowIndex] = useState<string>("0");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<{
    code: string;
    detail: string;
    requestId: string | null;
  } | null>(null);
  const [confirmation, setConfirmation] = useState<WorksheetSelectionResult | null>(null);

  const sheetsQuery = useQuery({
    queryKey: queryKeys.datasets.worksheets(userId, workspaceId, datasetId),
    queryFn: ({ signal }) => analystFlowApi.listDatasetWorksheets(datasetId, signal),
  });

  if (sheetsQuery.isPending) {
    return (
      <LoadingState
        label="Inspecting XLSX worksheets"
        detail="Reading workbook metadata safely from immutable V0 bytes without formula evaluation."
      />
    );
  }

  if (sheetsQuery.isError) {
    const err = sheetsQuery.error;
    return (
      <ErrorState
        title="Unable to inspect worksheets"
        message={err instanceof ApiClientError ? err.detail : "Failed to load workbook worksheets."}
        onRetry={() => void sheetsQuery.refetch()}
      />
    );
  }

  const sheets = sheetsQuery.data.items;
  const activeSheetIndex = selectedIndex ?? sheets[0]?.sheet_index ?? 0;
  const parsedHeader = Number.parseInt(headerRowIndex, 10);
  const headerValid = Number.isInteger(parsedHeader) && parsedHeader >= 0 && parsedHeader <= 500;

  async function handleConfirm(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || sheets.length === 0 || !headerValid) return;

    const chosen = sheets.find((s) => s.sheet_index === activeSheetIndex);
    setSubmitting(true);
    setSubmitError(null);
    setConfirmation(null);
    try {
      const result = await analystFlowApi.selectDatasetWorksheet(datasetId, {
        sheet_index: chosen ? chosen.sheet_index : activeSheetIndex,
        sheet_name: chosen?.sheet_name,
        header_row_index: parsedHeader,
      });
      setConfirmation(result);
      onSelected(result);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setSubmitError({ code: err.code, detail: err.detail, requestId: err.requestId });
      } else {
        setSubmitError({
          code: "SELECTION_ERROR",
          detail: "Failed to materialize selected worksheet.",
          requestId: null,
        });
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold text-[var(--color-text-primary)]">
            XLSX Worksheet Selection
          </h4>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Choose a sheet and header row to materialize an immutable V1 Parquet version. Original
            V0 bytes are never modified.
          </p>
        </div>
        <StatusLabel tone="neutral" label={`${sheets.length} sheet(s)`} />
      </CardHeader>
      <CardContent>
        {sheets.length === 0 ? (
          <p className="text-sm text-[var(--color-text-muted)]">
            No readable worksheets were found in this workbook.
          </p>
        ) : (
          <form onSubmit={handleConfirm} className="space-y-4">
            <fieldset className="space-y-2">
              <legend className="text-xs font-medium text-[var(--color-text-secondary)]">
                Available worksheets
              </legend>
              <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
                    <tr>
                      <th className="px-3 py-2 font-medium">Select</th>
                      <th className="px-3 py-2 font-medium">Index</th>
                      <th className="px-3 py-2 font-medium">Sheet Name</th>
                      <th className="px-3 py-2 font-medium">Est. Rows</th>
                      <th className="px-3 py-2 font-medium">Est. Columns</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--color-border-subtle)]">
                    {sheets.map((sheet) => {
                      const checked = activeSheetIndex === sheet.sheet_index;
                      return (
                        <tr
                          key={sheet.sheet_index}
                          className={
                            checked
                              ? "bg-[var(--color-interactive-active)]/50"
                              : "hover:bg-[var(--color-interactive-hover)]"
                          }
                        >
                          <td className="px-3 py-2">
                            <input
                              type="radio"
                              name="worksheet-choice"
                              aria-label={`Select worksheet ${sheet.sheet_name}`}
                              checked={checked}
                              disabled={submitting}
                              onChange={() => setSelectedIndex(sheet.sheet_index)}
                            />
                          </td>
                          <td className="px-3 py-2 font-mono text-[var(--color-text-muted)]">
                            {sheet.sheet_index}
                          </td>
                          <td className="px-3 py-2 font-medium text-[var(--color-text-primary)]">
                            {sheet.sheet_name}
                          </td>
                          <td className="px-3 py-2 font-mono text-[var(--color-text-secondary)]">
                            {sheet.estimated_rows !== null ? sheet.estimated_rows.toLocaleString() : "—"}
                          </td>
                          <td className="px-3 py-2 font-mono text-[var(--color-text-secondary)]">
                            {sheet.estimated_columns !== null
                              ? sheet.estimated_columns.toLocaleString()
                              : "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </fieldset>

            <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="w-full max-w-48 space-y-1">
                <label
                  htmlFor="worksheet-header-row"
                  className="block text-xs font-medium text-[var(--color-text-primary)]"
                >
                  Header row index (0-based)
                </label>
                <input
                  id="worksheet-header-row"
                  type="number"
                  min={0}
                  max={500}
                  value={headerRowIndex}
                  disabled={submitting}
                  onChange={(e) => setHeaderRowIndex(e.target.value)}
                  className="w-full rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-1.5 font-mono text-sm text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
                />
                {!headerValid ? (
                  <p className="text-[11px] text-[var(--color-status-warning-text)]">
                    Enter an integer from 0 to 500.
                  </p>
                ) : null}
              </div>
              <Button type="submit" variant="primary" disabled={submitting || !headerValid}>
                {submitting ? "Materializing V1…" : "Confirm Worksheet & Ingest V1"}
              </Button>
            </div>

            {submitError ? (
              <div
                role="alert"
                className="space-y-1 rounded-lg border border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/10 px-3 py-2 text-xs text-[var(--color-status-critical-text)]"
              >
                <p className="font-semibold">Worksheet ingestion failed ({submitError.code})</p>
                <p>{submitError.detail}</p>
                {submitError.requestId ? (
                  <p className="font-mono text-[11px] opacity-85">
                    Request ID: {submitError.requestId}
                  </p>
                ) : null}
              </div>
            ) : null}

            {confirmation ? (
              <div
                role="status"
                aria-live="polite"
                className="rounded-lg border border-[var(--color-status-success)]/40 bg-[var(--color-status-success)]/10 px-3 py-2 text-xs text-[var(--color-status-success-text)]"
              >
                Materialized immutable <strong>V{confirmation.version.version_number}</strong> from
                sheet <strong>{confirmation.selection.sheet_name}</strong> (header row{" "}
                {confirmation.selection.header_row_index}):{" "}
                <span className="font-mono">
                  {confirmation.version.row_count.toLocaleString()} ×{" "}
                  {confirmation.version.column_count}
                </span>
                . V0 original remains unchanged.
              </div>
            ) : null}
          </form>
        )}
      </CardContent>
    </Card>
  );
}
