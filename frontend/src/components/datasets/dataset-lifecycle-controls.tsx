"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Edit3, History, RefreshCw, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type {
  DatasetDeleteResponse,
  DatasetRecord,
  DatasetRestorationResponse,
  DatasetVersionRecord,
} from "@/types/dataset";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
}

function validateDisplayFilename(raw: string, sourceFormat: string): string | null {
  const cleaned = raw.trim();
  if (!cleaned) return "Display filename must not be blank.";
  if (cleaned.length > 255) return "Display filename must not exceed 255 characters.";
  if (cleaned.includes("/") || cleaned.includes("\\") || cleaned.includes("..")) {
    return "Display filename must not contain path separators or '..'.";
  }
  const expectedExt = `.${sourceFormat.toLowerCase()}`;
  if (!cleaned.toLowerCase().endsWith(expectedExt)) {
    return `Display filename must keep the '${expectedExt}' extension matching the source format.`;
  }
  return null;
}

export function DatasetEditForm({
  dataset,
  onSaved,
  onCancel,
  onReloadRequested,
}: {
  readonly dataset: DatasetRecord;
  readonly onSaved: (updated: DatasetRecord) => void;
  readonly onCancel: () => void;
  readonly onReloadRequested: () => void;
}) {
  const [filename, setFilename] = useState(dataset.original_filename);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [staleConflict, setStaleConflict] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      analystFlowApi.updateDataset(dataset.id, {
        original_filename: filename.trim(),
        expected_row_version: dataset.row_version,
      }),
    retry: false,
    onSuccess: (updated) => {
      setValidationError(null);
      setStaleConflict(null);
      setApiError(null);
      onSaved(updated);
    },
    onError: (err) => {
      if (err instanceof ApiClientError && err.status === 409) {
        setStaleConflict(`${err.code}: ${err.detail}`);
        setApiError(null);
        return;
      }
      setApiError(
        err instanceof ApiClientError
          ? `${err.code}: ${err.detail}`
          : "Unable to update dataset metadata.",
      );
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const msg = validateDisplayFilename(filename, dataset.source_format);
    if (msg) {
      setValidationError(msg);
      return;
    }
    setValidationError(null);
    setStaleConflict(null);
    setApiError(null);
    mutation.mutate();
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="space-y-3 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3 text-xs"
      aria-label="Edit dataset metadata"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--color-text-primary)]">
          <Edit3 aria-hidden="true" className="h-3.5 w-3.5 text-[var(--color-accent-primary)]" />
          Edit Dataset Display Metadata (rev {dataset.row_version})
        </span>
        <span className="text-[11px] text-[var(--color-text-muted)]">
          Source bytes, SHA-256 hashes, storage keys, and lineage are immutable.
        </span>
      </div>

      <label className="block space-y-1">
        <span className="font-medium text-[var(--color-text-secondary)]">
          Display Filename (.{dataset.source_format})
        </span>
        <input
          type="text"
          maxLength={255}
          value={filename}
          onChange={(e) => setFilename(e.target.value)}
          className="w-full rounded-md border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2.5 py-1.5 text-xs text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
        />
      </label>

      {validationError ? (
        <p role="alert" className="text-[11px] text-[var(--color-status-critical-text)]">
          {validationError}
        </p>
      ) : null}

      {staleConflict ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-2.5 py-2 text-[11px] text-[var(--color-status-critical-text)]"
        >
          <span>
            <strong>Stale Version Conflict:</strong> {staleConflict}
          </span>
          <Button type="button" variant="secondary" size="sm" onClick={onReloadRequested}>
            <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Reload Latest Dataset</span>
          </Button>
        </div>
      ) : null}

      {apiError ? (
        <p
          role="alert"
          className="rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-2.5 py-2 text-[11px] text-[var(--color-status-critical-text)]"
        >
          {apiError}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button type="button" variant="secondary" size="sm" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" size="sm" disabled={mutation.isPending}>
          {mutation.isPending ? "Saving…" : "Save Dataset Metadata"}
        </Button>
      </div>
    </form>
  );
}

export function DatasetRestoreDialog({
  dataset,
  targetVersion,
  activeVersion,
  userId,
  workspaceId,
  onRestored,
  onCancel,
  onReloadRequested,
}: {
  readonly dataset: DatasetRecord;
  readonly targetVersion: DatasetVersionRecord;
  readonly activeVersion: DatasetVersionRecord | null;
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly onRestored: (result: DatasetRestorationResponse) => void;
  readonly onCancel: () => void;
  readonly onReloadRequested: () => void;
}) {
  const queryClient = useQueryClient();
  const [rationale, setRationale] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [staleConflict, setStaleConflict] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const idemRef = useRef<{ sig: string; key: string } | null>(null);

  const mutation = useMutation({
    mutationFn: async () => {
      const cleanRationale = rationale.trim() || null;
      const sig = JSON.stringify({
        datasetId: dataset.id,
        targetVersionId: targetVersion.id,
        rv: dataset.row_version,
        rationale: cleanRationale,
      });
      if (!idemRef.current || idemRef.current.sig !== sig) {
        idemRef.current = { sig, key: crypto.randomUUID() };
      }
      return analystFlowApi.restoreDatasetVersion(
        dataset.id,
        {
          target_version_id: targetVersion.id,
          expected_row_version: dataset.row_version,
          rationale: cleanRationale,
        },
        idemRef.current.key,
      );
    },
    retry: false,
    onSuccess: async (result) => {
      idemRef.current = null;
      setStaleConflict(null);
      setApiError(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.datasets.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.datasetVersions.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.approvalRequests.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.analyticalPlans.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.planVersions.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.transformations.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.workflows.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.jobs.all }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.datasets.versions(userId, workspaceId, dataset.id),
        }),
      ]);
      onRestored(result);
    },
    onError: (err) => {
      if (err instanceof ApiClientError && err.status === 409) {
        if (err.code === "STALE_VERSION_CONFLICT") {
          setStaleConflict(`${err.code}: ${err.detail}`);
          setApiError(null);
          return;
        }
      }
      setApiError(
        err instanceof ApiClientError
          ? `${err.code}: ${err.detail}`
          : "Unable to restore historical dataset version.",
      );
    },
  });

  return (
    <section
      aria-label="Confirm dataset version restoration"
      className="space-y-3 rounded-lg border border-[var(--color-status-warning-border)] bg-[var(--color-bg-inset)] p-3 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--color-status-warning-text)]">
          <History aria-hidden="true" className="h-4 w-4" />
          Restore Historical Version V{targetVersion.version_number}
        </span>
        <StatusLabel tone="warning" label="Invalidates Downstream Approvals" />
      </div>

      <dl className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <div className="rounded border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] p-2">
          <dt className="text-[11px] text-[var(--color-text-muted)]">Selected Historical Version</dt>
          <dd className="font-mono font-medium text-[var(--color-text-primary)]">
            V{targetVersion.version_number} ({targetVersion.row_count.toLocaleString()} ×{" "}
            {targetVersion.column_count})
          </dd>
        </div>
        <div className="rounded border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] p-2">
          <dt className="text-[11px] text-[var(--color-text-muted)]">Current Active Version</dt>
          <dd className="font-mono font-medium text-[var(--color-text-primary)]">
            {activeVersion
              ? `V${activeVersion.version_number} (${activeVersion.row_count.toLocaleString()} × ${activeVersion.column_count})`
              : "None"}
          </dd>
        </div>
      </dl>

      <div className="space-y-1 text-[11px] text-[var(--color-text-secondary)]">
        <p>
          <strong>Immutable successor creation:</strong> Restoring creates a{" "}
          <strong>new immutable dataset version</strong> referencing V{targetVersion.version_number}
          &apos;s verified Parquet artifact (<code>is_restoration: true</code>). Original{" "}
          <code>V0</code> bytes and all historical versions remain untouched.
        </p>
        <p className="text-[var(--color-status-warning-text)]">
          <strong>Downstream impact:</strong> Pending or active transformation proposals, analytical
          plans, and Gate G1/G2 approvals bound to this dataset will be{" "}
          <strong>superseded or invalidated</strong>. Historical analytical results and execution
          evidence are retained for auditability.
        </p>
      </div>

      <label className="block space-y-1">
        <span className="font-medium text-[var(--color-text-secondary)]">
          Restoration Rationale (optional)
        </span>
        <textarea
          rows={2}
          maxLength={1000}
          value={rationale}
          onChange={(e) => setRationale(e.target.value)}
          placeholder="Explain why this historical dataset state should become active."
          className="w-full rounded-md border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2.5 py-1.5 text-xs text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
        />
      </label>

      <label className="flex items-start gap-2 text-[11px] text-[var(--color-text-primary)]">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
          className="mt-0.5"
        />
        <span>
          I understand that restoring creates a new immutable successor version and supersedes or
          invalidates affected downstream proposals and Gate G1/G2 approvals.
        </span>
      </label>

      {staleConflict ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-2.5 py-2 text-[11px] text-[var(--color-status-critical-text)]"
        >
          <span>
            <strong>Stale Version Conflict:</strong> {staleConflict}
          </span>
          <Button type="button" variant="secondary" size="sm" onClick={onReloadRequested}>
            <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Reload Latest Dataset</span>
          </Button>
        </div>
      ) : null}

      {apiError ? (
        <p
          role="alert"
          className="rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-2.5 py-2 text-[11px] text-[var(--color-status-critical-text)]"
        >
          {apiError}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button type="button" variant="secondary" size="sm" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={!confirmed || mutation.isPending}
          onClick={() => mutation.mutate()}
        >
          <History aria-hidden="true" className="h-3.5 w-3.5" />
          <span>{mutation.isPending ? "Restoring…" : `Confirm Restore V${targetVersion.version_number}`}</span>
        </Button>
      </div>
    </section>
  );
}

export function DatasetDeleteOutcomeBanner({
  outcome,
  onDismiss,
}: {
  readonly outcome: DatasetDeleteResponse;
  readonly onDismiss: () => void;
}) {
  const isPendingReconcile = outcome.cleanup_status !== "complete" || outcome.pending_cleanup_count > 0;
  return (
    <div
      role="status"
      className={`space-y-1.5 rounded-lg border px-3 py-2.5 text-xs ${
        isPendingReconcile
          ? "border-[var(--color-status-warning-border)] bg-[var(--color-bg-inset)] text-[var(--color-status-warning-text)]"
          : "border-[var(--color-border-subtle)] bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">
          {isPendingReconcile
            ? "Logical deletion recorded — physical storage cleanup pending reconciliation"
            : outcome.already_deleted
              ? "Dataset was already logically deleted (no additional quota released)"
              : "Dataset deleted and unshared artifacts removed"}
        </span>
        <div className="flex items-center gap-2">
          <StatusLabel
            tone={isPendingReconcile ? "warning" : "success"}
            label={outcome.cleanup_status}
          />
          <Button type="button" variant="ghost" size="sm" onClick={onDismiss}>
            Dismiss
          </Button>
        </div>
      </div>
      <p className="font-mono text-[11px] text-[var(--color-text-secondary)]">
        Dataset {outcome.dataset_id.slice(0, 8)}… · Logical DB quota released:{" "}
        {formatBytes(outcome.released_quota_bytes)} · Unshared artifacts marked deleted:{" "}
        {outcome.deleted_artifacts_count} · Shared preserved:{" "}
        {outcome.preserved_shared_artifacts_count} · Pending physical unlink:{" "}
        {outcome.pending_cleanup_count}
      </p>
      {isPendingReconcile ? (
        <p className="text-[11px]">
          <strong>Important:</strong> Physical disk reclamation is{" "}
          <strong>not yet complete</strong>. A durable reconciliation audit event has been recorded
          for operator inspection.
        </p>
      ) : null}
    </div>
  );
}

export function DatasetDeletePanel({
  dataset,
  onDeleted,
  onReloadRequested,
}: {
  readonly dataset: DatasetRecord;
  readonly onDeleted: (outcome: DatasetDeleteResponse) => void;
  readonly onReloadRequested: () => void;
}) {
  const [confirmed, setConfirmed] = useState(false);
  const [errorState, setErrorState] = useState<{
    code: string;
    detail: string;
    isStale: boolean;
  } | null>(null);
  const idemRef = useRef<{ sig: string; key: string } | null>(null);

  const mutation = useMutation({
    mutationFn: async () => {
      const sig = `${dataset.id}:${dataset.row_version}`;
      if (!idemRef.current || idemRef.current.sig !== sig) {
        idemRef.current = { sig, key: crypto.randomUUID() };
      }
      return analystFlowApi.deleteDataset(dataset.id, {
        expectedRowVersion: dataset.row_version,
        idempotencyKey: idemRef.current.key,
      });
    },
    retry: false,
    onSuccess: (outcome) => {
      setConfirmed(false);
      setErrorState(null);
      idemRef.current = null;
      onDeleted(outcome);
    },
    onError: (err) => {
      if (err instanceof ApiClientError) {
        setErrorState({
          code: err.code,
          detail: err.detail,
          isStale: err.code === "STALE_VERSION_CONFLICT",
        });
      } else {
        setErrorState({
          code: "DELETE_FAILED",
          detail: "Unable to delete dataset.",
          isStale: false,
        });
      }
    },
  });

  return (
    <section
      aria-label="Danger Zone: controlled dataset deletion"
      className="space-y-3 rounded-lg border border-[var(--color-status-critical-border)] bg-[var(--color-bg-inset)] p-3 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--color-status-critical-text)]">
          <AlertTriangle aria-hidden="true" className="h-4 w-4" />
          Danger Zone — Controlled Dataset Deletion
        </span>
        <span className="font-mono text-[11px] text-[var(--color-text-muted)]">
          rev {dataset.row_version}
        </span>
      </div>

      <p className="text-[11px] text-[var(--color-text-secondary)]">
        Deletion is blocked server-side whenever transformation proposals, executions, analytical
        plans, results, active jobs, or external artifact references remain. Logical deletion marks
        the dataset unavailable and releases DB quota only for unshared artifacts; physical file
        removal reports <code>pending_reconciliation</code> if an OS unlink fails.
      </p>

      <label className="flex items-start gap-2 text-[11px] text-[var(--color-text-primary)]">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
          className="mt-0.5"
        />
        <span>
          I understand this will logically delete <strong>{dataset.original_filename}</strong> (
          <code className="font-mono">{dataset.id.slice(0, 8)}…</code>) if no backend references
          block deletion.
        </span>
      </label>

      {errorState ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-2.5 py-2 text-[11px] text-[var(--color-status-critical-text)]"
        >
          <span>
            <strong>{errorState.code}:</strong> {errorState.detail}
          </span>
          {errorState.isStale ? (
            <Button type="button" variant="secondary" size="sm" onClick={onReloadRequested}>
              <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Reload Latest Dataset</span>
            </Button>
          ) : null}
        </div>
      ) : null}

      <div className="flex flex-wrap justify-end">
        <Button
          type="button"
          variant="secondary"
          size="sm"
          disabled={!confirmed || mutation.isPending}
          onClick={() => mutation.mutate()}
          className="border-[var(--color-status-critical-border)] text-[var(--color-status-critical-text)] hover:bg-[var(--color-status-critical-bg)]"
        >
          <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
          <span>{mutation.isPending ? "Deleting…" : "Delete Dataset"}</span>
        </Button>
      </div>
    </section>
  );
}
