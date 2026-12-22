"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { ProjectDeleteResponse } from "@/types/api";
import type { ProjectRecord } from "@/types/project";

export interface ProjectDeletePanelProps {
  readonly project: ProjectRecord;
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly onReloadLatest?: () => Promise<unknown>;
  readonly onDeleted?: (outcome: ProjectDeleteResponse) => void;
  readonly onDelete?: (options: {
    readonly expectedRowVersion: number;
    readonly idempotencyKey: string;
  }) => Promise<ProjectDeleteResponse>;
}

/**
 * Accessible, fail-closed Danger Zone panel for controlled project soft deletion (FR-PRJ-009).
 *
 * Enforces explicit confirmation, stable Idempotency-Key per row version, zero auto-retries,
 * clear reference/stale recovery, and honest pending_reconciliation reporting before navigation.
 */
export function ProjectDeletePanel({
  project,
  userId,
  workspaceId,
  onReloadLatest,
  onDeleted,
  onDelete,
}: ProjectDeletePanelProps) {
  const queryClient = useQueryClient();
  const [confirmed, setConfirmed] = useState(false);
  const [errorState, setErrorState] = useState<{
    code: string;
    detail: string;
    isStale: boolean;
    isReferenced: boolean;
  } | null>(null);
  const [pendingOutcome, setPendingOutcome] = useState<ProjectDeleteResponse | null>(null);

  const idemRef = useRef<{ sig: string; key: string } | null>(null);
  const scopeKey = `${userId ?? ""}:${workspaceId ?? ""}`;
  const latestScopeRef = useRef(scopeKey);
  useEffect(() => {
    latestScopeRef.current = scopeKey;
  }, [scopeKey]);

  const mutation = useMutation({
    mutationFn: async () => {
      const sig = `${project.id}:${project.row_version}`;
      if (!idemRef.current || idemRef.current.sig !== sig) {
        idemRef.current = { sig, key: crypto.randomUUID() };
      }
      const opts = {
        expectedRowVersion: project.row_version,
        idempotencyKey: idemRef.current.key,
      };
      return onDelete ? onDelete(opts) : analystFlowApi.deleteProject(project.id, opts);
    },
    retry: false,
  });

  async function handleDelete() {
    if (!confirmed || mutation.isPending) return;
    setErrorState(null);
    const submitScope = latestScopeRef.current;

    try {
      const outcome = await mutation.mutateAsync();
      if (latestScopeRef.current !== submitScope) {
        return;
      }
      setConfirmed(false);
      idemRef.current = null;

      // Cancel and clear all project/workspace-scoped caches after authoritative deletion.
      const prefixes = [
        queryKeys.projects.all,
        queryKeys.datasets.all,
        queryKeys.datasetVersions.all,
        queryKeys.workflows.all,
        queryKeys.analyticalPlans.all,
        queryKeys.planVersions.all,
        queryKeys.toolExecutions.all,
        queryKeys.analyticalResults.all,
        queryKeys.validationReports.all,
        queryKeys.transformations.all,
        queryKeys.approvalRequests.all,
        queryKeys.jobs.all,
      ];
      await Promise.all(
        prefixes.map((queryKey) => queryClient.cancelQueries({ queryKey })),
      );
      queryClient.removeQueries({
        queryKey: queryKeys.projects.detail(userId, workspaceId, project.id),
      });
      await queryClient.invalidateQueries({ queryKey: queryKeys.projects.all });

      if (outcome.cleanup_status === "pending_reconciliation") {
        setPendingOutcome(outcome);
      }
      onDeleted?.(outcome);
    } catch (err) {
      if (latestScopeRef.current !== submitScope) {
        return;
      }
      if (err instanceof ApiClientError) {
        setErrorState({
          code: err.code,
          detail: err.detail,
          isStale: err.code === "STALE_VERSION_CONFLICT",
          isReferenced: err.code === "PROJECT_REFERENCED",
        });
      } else {
        setErrorState({
          code: "DELETE_FAILED",
          detail: "Unable to delete project. Do not assume deletion succeeded without refreshing.",
          isStale: false,
          isReferenced: false,
        });
      }
    }
  }

  return (
    <Card
      elevated
      className="border-[var(--color-status-critical-border)]"
      aria-label="Danger Zone: controlled project deletion"
    >
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <AlertTriangle
            aria-hidden="true"
            className="h-4 w-4 shrink-0 text-[var(--color-status-critical-text)]"
          />
          <h2 className="text-base font-semibold text-[var(--color-status-critical-text)]">
            Danger Zone — Controlled Project Deletion
          </h2>
        </div>
        <StatusLabel tone="neutral" label={`rev ${project.row_version}`} />
      </CardHeader>

      <CardContent className="space-y-4 text-xs text-[var(--color-text-secondary)]">
        <p>
          Deletion is strictly fail-closed and non-cascading (<code>FR-PRJ-009</code>,{" "}
          <code>NFR-PRV-002</code>). The backend rejects deletion whenever live datasets, workflows,
          transformation proposals, analytical plans, approvals, jobs, results, live artifacts, or
          artifact references remain. Durable <code>audit_events</code> history is preserved.
        </p>

        <p className="text-[11px] text-[var(--color-text-muted)]">
          There is no bulk deletion or force-delete bypass. Project archival and restoration remain
          disabled (Conditional V1).
        </p>

        {pendingOutcome ? (
          <div
            role="status"
            className="space-y-1.5 rounded-md border border-[var(--color-status-warning)]/60 bg-[var(--color-status-warning)]/10 px-3 py-2.5 text-[11px] text-[var(--color-text-primary)]"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">
                Logical deletion recorded — prior physical storage cleanup pending reconciliation
              </span>
              <StatusLabel tone="warning" label="pending_reconciliation" />
            </div>
            <p>
              {pendingOutcome.pending_cleanup_count} prior unshared artifact unlink(s) remain
              unresolved. Physical disk reclamation is <strong>not complete</strong>. Durable audit
              records retained: {pendingOutcome.retained_audit_events_count}.
            </p>
          </div>
        ) : null}

        <label className="flex items-start gap-2 text-xs text-[var(--color-text-primary)]">
          <input
            type="checkbox"
            checked={confirmed}
            disabled={mutation.isPending}
            onChange={(event) => setConfirmed(event.target.checked)}
            className="mt-0.5"
          />
          <span>
            I understand this will logically delete <strong>{project.name}</strong> (
            <code className="font-mono">{project.id.slice(0, 8)}…</code>) if no backend references
            block deletion.
          </span>
        </label>

        {errorState ? (
          <div
            role="alert"
            className="flex flex-col gap-2.5 rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-3 py-2.5 text-[11px] text-[var(--color-status-critical-text)] sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="space-y-1">
              <p>
                <strong>{errorState.code}:</strong> {errorState.detail}
              </p>
              {errorState.isReferenced ? (
                <p className="text-[var(--color-text-secondary)]">
                  Remove or resolve blocking unreferenced resources manually before retrying. No
                  historical evidence or shared artifacts were modified.
                </p>
              ) : null}
            </div>
            {errorState.isStale && onReloadLatest ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => {
                  setErrorState(null);
                  setConfirmed(false);
                  void onReloadLatest();
                }}
              >
                <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Reload Latest Project</span>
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
            onClick={() => void handleDelete()}
            className="border-[var(--color-status-critical-border)] text-[var(--color-status-critical-text)] hover:bg-[var(--color-status-critical-bg)]"
          >
            <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
            <span>{mutation.isPending ? "Deleting…" : "Delete Project"}</span>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
