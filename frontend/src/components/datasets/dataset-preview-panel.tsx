"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ChevronLeft, ChevronRight, RefreshCw, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import {
  PREVIEW_DEFAULT_LIMIT,
  PREVIEW_PAGE_SIZES,
  type PreviewCellValue,
} from "@/types/dataset";

export interface DatasetPreviewPanelProps {
  readonly versionId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
}

function renderCellContent(value: PreviewCellValue) {
  if (value === null) {
    return (
      <span
        aria-label="Missing value"
        className="inline-flex rounded border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-1.5 py-0.5 font-mono text-[10px] italic text-[var(--color-text-muted)]"
      >
        NULL
      </span>
    );
  }
  if (typeof value === "boolean") {
    return (
      <span className="font-mono text-[var(--color-accent-primary)]">
        {value ? "true" : "false"}
      </span>
    );
  }
  if (typeof value === "number") {
    return <span className="font-mono tabular-nums text-[var(--color-text-primary)]">{String(value)}</span>;
  }
  if (value === "") {
    return (
      <span
        aria-label="Empty string"
        className="font-mono text-[10px] italic text-[var(--color-text-muted)]"
      >
        (empty)
      </span>
    );
  }
  return <span className="whitespace-pre-wrap break-words">{value}</span>;
}

/**
 * Bounded, read-only, version-aware row preview explorer backed by
 * `GET /api/bff/v1/dataset-versions/{versionId}/preview` (FR-DAT-006).
 */
export function DatasetPreviewPanel({
  versionId,
  userId,
  workspaceId,
}: DatasetPreviewPanelProps) {
  const [cursor, setCursor] = useState<string | null>(null);
  const [limit, setLimit] = useState<number>(PREVIEW_DEFAULT_LIMIT);

  const previewQuery = useQuery({
    queryKey: queryKeys.datasetVersions.preview(userId, workspaceId, versionId, cursor, limit),
    queryFn: ({ signal }) =>
      analystFlowApi.getDatasetVersionPreview(versionId, { cursor, limit, signal }),
  });

  function handlePageSizeChange(nextLimit: number) {
    setLimit(nextLimit);
    setCursor(null);
  }

  if (previewQuery.isPending) {
    return (
      <LoadingState
        label="Loading dataset preview"
        detail="Reading bounded rows directly from immutable Parquet storage."
      />
    );
  }

  if (previewQuery.isError) {
    const err = previewQuery.error;
    const isIntegrityFailure =
      err instanceof ApiClientError && err.code === "ARTIFACT_INTEGRITY_FAILURE";
    const isOversized =
      err instanceof ApiClientError &&
      (err.code === "PREVIEW_RESPONSE_TOO_LARGE" || err.code === "UPSTREAM_RESPONSE_TOO_LARGE");

    if (isOversized) {
      const reducedSize = limit > 25 ? 25 : null;
      return (
        <Card>
          <CardHeader className="space-y-2">
            <h4 className="text-sm font-semibold text-[var(--color-status-warning-text)]">
              Preview page exceeds size limit
            </h4>
            <p className="text-xs text-[var(--color-text-secondary)]">
              {err.detail} Reduce rows per page and try again.
              {err.requestId ? ` (Request ID: ${err.requestId})` : ""}
            </p>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-2">
            <label
              htmlFor={`preview-oversized-page-size-${versionId}`}
              className="text-xs text-[var(--color-text-secondary)]"
            >
              Rows per page
            </label>
            <select
              id={`preview-oversized-page-size-${versionId}`}
              value={limit}
              onChange={(e) => handlePageSizeChange(Number.parseInt(e.target.value, 10))}
              className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2 py-1 text-xs font-medium text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
            >
              {PREVIEW_PAGE_SIZES.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
            {reducedSize !== null ? (
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => handlePageSizeChange(reducedSize)}
              >
                Try {reducedSize} rows/page
              </Button>
            ) : null}
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => void previewQuery.refetch()}
            >
              Retry
            </Button>
          </CardContent>
        </Card>
      );
    }

    return (
      <ErrorState
        title={isIntegrityFailure ? "Dataset version unavailable" : "Unable to load data preview"}
        message={
          err instanceof ApiClientError
            ? `${err.detail}${err.requestId ? ` (Request ID: ${err.requestId})` : ""}`
            : "Failed to fetch dataset version preview rows."
        }
        onRetry={() => void previewQuery.refetch()}
      />
    );
  }

  const preview = previewQuery.data;
  const startRow = preview.returned_rows > 0 ? preview.offset + 1 : 0;
  const endRow = preview.offset + preview.returned_rows;
  const hasPiiColumn = preview.columns.some((c) => c.potential_pii === true);

  return (
    <Card>
      <CardHeader className="space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="text-sm font-semibold text-[var(--color-text-primary)]">
                Row-Level Data Preview (V{preview.version_number})
              </h4>
              <StatusLabel tone="neutral" label="Read-only" />
              {hasPiiColumn ? <StatusLabel tone="warning" label="Potential PII columns" /> : null}
            </div>
            <p className="text-xs text-[var(--color-text-secondary)]">
              {preview.total_rows === 0
                ? "0 rows in this version."
                : preview.returned_rows === 0
                  ? `No rows at offset ${preview.offset.toLocaleString()} (total: ${preview.total_rows.toLocaleString()} rows).`
                  : `Showing rows ${startRow.toLocaleString()}–${endRow.toLocaleString()} of ${preview.total_rows.toLocaleString()} · ${preview.columns.length} columns.`}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label
              htmlFor={`preview-page-size-${versionId}`}
              className="text-xs text-[var(--color-text-secondary)]"
            >
              Rows per page
            </label>
            <select
              id={`preview-page-size-${versionId}`}
              value={limit}
              onChange={(e) => handlePageSizeChange(Number.parseInt(e.target.value, 10))}
              className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2 py-1 text-xs font-medium text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
            >
              {PREVIEW_PAGE_SIZES.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={previewQuery.isFetching}
              onClick={() => void previewQuery.refetch()}
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${previewQuery.isFetching ? "animate-spin" : ""}`}
              />
              <span>Refresh</span>
            </Button>
          </div>
        </div>

        <p className="flex items-start gap-2 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-[11px] text-[var(--color-text-muted)]">
          <ShieldAlert aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            Owner-scoped read-only preview served from immutable Parquet (never sent to external AI
            providers). {preview.sensitivity_disclaimer}
          </span>
        </p>

        {preview.truncated_cells_count > 0 ? (
          <p className="text-[11px] text-[var(--color-status-warning-text)]">
            {preview.truncated_cells_count} cell value(s) on this page were truncated at 1,024
            characters for bounded preview display.
          </p>
        ) : null}
      </CardHeader>

      <CardContent className="space-y-4">
        {preview.columns.length === 0 || preview.total_rows === 0 ? (
          <EmptyState
            badgeLabel="Empty dataset"
            title="No rows available to preview"
            description="This dataset version contains zero tabular rows."
          />
        ) : preview.items.length === 0 ? (
          <EmptyState
            badgeLabel="End of dataset"
            title="No rows on this page"
            description="Return to the first page to inspect rows from this dataset version."
            action={
              <Button type="button" variant="secondary" size="sm" onClick={() => setCursor(null)}>
                First Page
              </Button>
            }
          />
        ) : (
          <div
            role="region"
            aria-label={`Dataset V${preview.version_number} preview rows`}
            tabIndex={0}
            className="w-full max-w-full overflow-x-auto rounded-lg border border-[var(--color-border-subtle)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
          >
            <table className="w-max min-w-full border-collapse text-left text-xs">
              <caption className="sr-only">
                Read-only preview of dataset version V{preview.version_number}, rows {startRow} to{" "}
                {endRow} of {preview.total_rows}
              </caption>
              <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
                <tr>
                  <th
                    scope="col"
                    className="sticky left-0 z-10 border-b border-r border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 font-mono text-[11px] font-medium text-[var(--color-text-muted)]"
                  >
                    #
                  </th>
                  {preview.columns.map((col) => (
                    <th
                      key={col.name}
                      scope="col"
                      className="min-w-[120px] max-w-[320px] border-b border-[var(--color-border-subtle)] px-3 py-2 align-top font-medium"
                    >
                      <div className="flex flex-col gap-0.5">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono font-semibold text-[var(--color-text-primary)]">
                            {col.name}
                          </span>
                          {col.potential_pii ? (
                            <StatusLabel tone="warning" label="Potential PII" />
                          ) : null}
                        </div>
                        <span className="font-mono text-[10px] font-normal text-[var(--color-text-muted)]">
                          {col.dtype}
                          {col.logical_type ? ` · ${col.logical_type}` : ""}
                        </span>
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--color-border-subtle)]">
                {preview.items.map((row) => (
                  <tr key={row.row_index} className="hover:bg-[var(--color-interactive-hover)]">
                    <td className="sticky left-0 z-10 border-r border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-3 py-2 font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
                      {(row.row_index + 1).toLocaleString()}
                    </td>
                    {preview.columns.map((col, colIdx) => (
                      <td
                        key={col.name}
                        className="max-w-[320px] px-3 py-2 align-top text-[var(--color-text-primary)]"
                      >
                        {renderCellContent(row.values[colIdx] ?? null)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <p className="text-xs text-[var(--color-text-muted)]">
            {previewQuery.isFetching ? "Updating page…" : `Page limit: ${preview.limit} rows (max 200)`}
          </p>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={!preview.previous_cursor || previewQuery.isFetching}
              onClick={() => setCursor(preview.previous_cursor)}
            >
              <ChevronLeft aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Previous</span>
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={!preview.has_more || !preview.cursor || previewQuery.isFetching}
              onClick={() => setCursor(preview.cursor)}
            >
              <span>Next</span>
              <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
