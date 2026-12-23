"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldAlert, ShieldCheck } from "lucide-react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type {
  ApprovalDecisionOutcome,
  ApprovalRequestRecord,
} from "@/types/preprocessing";

const DECISION_OPTIONS: readonly {
  readonly value: ApprovalDecisionOutcome;
  readonly label: string;
  readonly description: string;
}[] = [
  { value: "approve", label: "Approve", description: "Authorize execution of this exact hash." },
  { value: "reject", label: "Reject", description: "Block execution of this proposal." },
  {
    value: "revision_required",
    label: "Revision Required",
    description: "Require edits and a new proposal revision before re-review.",
  },
  {
    value: "modify_proposal",
    label: "Modify Proposal",
    description: "Supersede this request so a modified proposal can be created.",
  },
  {
    value: "request_explanation",
    label: "Request Explanation",
    description: "Keep request pending while requesting clarification.",
  },
  { value: "defer", label: "Defer", description: "Leave request pending for later review." },
  { value: "cancel", label: "Cancel", description: "Cancel this approval request." },
] as const;

function requestTone(status: ApprovalRequestRecord["status"]) {
  if (status === "approved") return "success";
  if (status === "pending") return "warning";
  if (status === "rejected" || status === "invalidated") return "critical";
  return "neutral";
}

export interface G2ApprovalPanelProps {
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly approvalRequest: ApprovalRequestRecord;
  readonly onDecisionSubmitted?: () => void;
}

/**
 * Backend-authoritative Gate G2 human approval panel enforcing explicit action,
 * exact canonical hash binding, row-version concurrency, and stable Idempotency-Key.
 */
export function G2ApprovalPanel({
  userId,
  workspaceId,
  approvalRequest,
  onDecisionSubmitted,
}: G2ApprovalPanelProps) {
  const queryClient = useQueryClient();
  const [decision, setDecision] = useState<ApprovalDecisionOutcome>("approve");
  const [g1Confirmed, setG1Confirmed] = useState(false);
  const [comments, setComments] = useState("");
  const [errorInfo, setErrorInfo] = useState<{ code: string; detail: string } | null>(null);
  // Preserve stable idempotency key per logical submission attempt (never rotated on transport retry).
  const idemKeyRef = useRef<{ sig: string; key: string } | null>(null);

  const decisionsQuery = useQuery({
    queryKey: queryKeys.approvalRequests.decisions(userId, workspaceId, approvalRequest.id),
    queryFn: ({ signal }) => analystFlowApi.listApprovalDecisions(approvalRequest.id, signal),
    enabled: Boolean(userId && workspaceId),
  });

  const invalidationsQuery = useQuery({
    queryKey: queryKeys.approvalRequests.invalidations(userId, workspaceId, approvalRequest.id),
    queryFn: ({ signal }) => analystFlowApi.listApprovalInvalidations(approvalRequest.id, signal),
    enabled: Boolean(userId && workspaceId),
  });

  const submitMutation = useMutation({
    mutationFn: async () => {
      const payloadSig = JSON.stringify({
        id: approvalRequest.id,
        decision,
        comments: comments.trim() || null,
        rv: approvalRequest.row_version,
        hash: approvalRequest.canonical_hash,
      });
      if (!idemKeyRef.current || idemKeyRef.current.sig !== payloadSig) {
        idemKeyRef.current = { sig: payloadSig, key: crypto.randomUUID() };
      }
      return analystFlowApi.submitApprovalDecision(
        approvalRequest.id,
        {
          decision,
          proposal_version: approvalRequest.proposal_version,
          canonical_hash: approvalRequest.canonical_hash,
          expected_row_version: approvalRequest.row_version,
          comments: comments.trim() || null,
        },
        idemKeyRef.current.key,
      );
    },
    retry: false,
    onSuccess: async () => {
      setErrorInfo(null);
      setComments("");
      idemKeyRef.current = null;
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.approvalRequests.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.workflows.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.transformations.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.analyticalPlans.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.planVersions.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.toolExecutions.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.analyticalResults.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.validationReports.all,
        }),
      ]);
      onDecisionSubmitted?.();
    },
    onError: (err) => {
      if (err instanceof ApiClientError) {
        setErrorInfo({ code: err.code, detail: err.detail });
      } else {
        setErrorInfo({
          code: "DECISION_FAILED",
          detail: "Failed to record Gate G2 decision.",
        });
      }
    },
  });

  const isPending = approvalRequest.status === "pending";

  return (
    <Card
      aria-label={`Gate ${approvalRequest.gate} approval request ${approvalRequest.id.slice(0, 8)} for project ${approvalRequest.project_id.slice(0, 8)} target ${approvalRequest.target_id.slice(0, 8)}`}
      data-approval-request-id={approvalRequest.id}
      data-project-id={approvalRequest.project_id}
      data-target-id={approvalRequest.target_id}
      data-gate={approvalRequest.gate}
      data-status={approvalRequest.status}
    >
      <CardHeader className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <ShieldCheck
            aria-hidden="true"
            className="h-4 w-4 text-[var(--color-accent-primary)]"
          />
          <div>
            <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
              Gate {approvalRequest.gate} Approval Request — Proposal v
              {approvalRequest.proposal_version}
            </h3>
            <p className="text-xs text-[var(--color-text-muted)]">
              Hash: <code className="font-mono">{approvalRequest.canonical_hash.slice(0, 16)}…</code>{" "}
              · Row version: <code className="font-mono">v{approvalRequest.row_version}</code>
            </p>
          </div>
        </div>
        <StatusLabel tone={requestTone(approvalRequest.status)} label={approvalRequest.status} />
      </CardHeader>

      <CardContent className="space-y-4">
        {approvalRequest.rationale ? (
          <p className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-xs text-[var(--color-text-secondary)]">
            <strong>Submission rationale:</strong> {approvalRequest.rationale}
          </p>
        ) : null}

        {isPending ? (
          <form
            className="space-y-3 rounded-lg border border-[var(--color-border-subtle)] p-3"
            onSubmit={(evt) => {
              evt.preventDefault();
              submitMutation.mutate();
            }}
          >
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="space-y-1 text-xs">
                <span className="font-medium text-[var(--color-text-primary)]">
                  Decision Outcome
                </span>
                <select
                  value={decision}
                  onChange={(e) => setDecision(e.target.value as ApprovalDecisionOutcome)}
                  className="w-full rounded-md border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2.5 py-2 text-xs text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
                >
                  {DECISION_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex items-end text-xs text-[var(--color-text-muted)]">
                {DECISION_OPTIONS.find((opt) => opt.value === decision)?.description}
              </div>
            </div>

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--color-text-primary)]">
                Reviewer Comments / Rationale (optional)
              </span>
              <textarea
                rows={2}
                maxLength={1000}
                value={comments}
                onChange={(e) => setComments(e.target.value)}
                placeholder="Document justification for this immutable decision record."
                className="w-full rounded-md border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2.5 py-2 text-xs text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
              />
            </label>

            {errorInfo ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-bg-inset)] p-2.5 text-xs text-[var(--color-status-critical-text)]"
              >
                <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <p className="font-semibold">{errorInfo.code}</p>
                  <p>{errorInfo.detail}</p>
                </div>
              </div>
            ) : null}

            {approvalRequest.gate === "G1" && decision === "approve" ? (
              <div className="space-y-2 rounded-md border border-[var(--color-status-warning-border)] bg-[var(--color-bg-inset)] p-2.5 text-xs text-[var(--color-status-warning-text)]">
                <p>
                  <strong>Important:</strong> Approving Gate G1 authorizes and atomically queues
                  durable analytical execution. No silent retries, cancellation, or automatic
                  crash-restart recovery are enabled.
                </p>
                <label className="inline-flex items-center gap-2 text-[var(--color-text-primary)]">
                  <input
                    type="checkbox"
                    checked={g1Confirmed}
                    onChange={(e) => setG1Confirmed(e.target.checked)}
                  />
                  <span>I confirm this exact plan version and hash may be queued for execution.</span>
                </label>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-[11px] text-[var(--color-text-muted)]">
                Decisions are append-only, server-verified, and never auto-approved.
              </p>
              <Button
                type="submit"
                size="sm"
                variant={decision === "reject" || decision === "cancel" ? "danger" : "primary"}
                disabled={
                  submitMutation.isPending ||
                  (approvalRequest.gate === "G1" && decision === "approve" && !g1Confirmed)
                }
              >
                {submitMutation.isPending
                  ? "Submitting Decision…"
                  : `Record ${approvalRequest.gate} Decision`}
              </Button>
            </div>
          </form>
        ) : (
          <p className="text-xs text-[var(--color-text-muted)]">
            This approval request is in status <strong>{approvalRequest.status}</strong> and no
            longer accepts decisions.
          </p>
        )}

        {/* Append-only Decision History */}
        <section aria-label="Approval decision history" className="space-y-1.5">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-text-muted)]">
            Decision History (Immutable)
          </h4>
          {decisionsQuery.isPending ? (
            <p className="text-xs text-[var(--color-text-muted)]">Loading decision history…</p>
          ) : (decisionsQuery.data?.items.length ?? 0) === 0 ? (
            <p className="text-xs text-[var(--color-text-muted)]">No decisions recorded yet.</p>
          ) : (
            <ul className="space-y-1.5 text-xs">
              {decisionsQuery.data?.items.map((dec) => (
                <li
                  key={dec.id}
                  className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-[var(--color-text-primary)]">
                      {dec.decision}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--color-text-muted)]">
                      {dec.created_at}
                    </span>
                  </div>
                  {dec.comments ? (
                    <p className="mt-1 text-[var(--color-text-secondary)]">{dec.comments}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Invalidations */}
        {(invalidationsQuery.data?.items.length ?? 0) > 0 ? (
          <section aria-label="Approval invalidations" className="space-y-1.5">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-status-critical-text)]">
              Invalidation Records
            </h4>
            <ul className="space-y-1.5 text-xs">
              {invalidationsQuery.data?.items.map((inv) => (
                <li
                  key={inv.id}
                  className="rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-bg-inset)] px-3 py-2 text-[var(--color-text-secondary)]"
                >
                  <strong className="font-mono text-[var(--color-status-critical-text)]">
                    {inv.reason_code}
                  </strong>
                  : {inv.reason_detail}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </CardContent>
    </Card>
  );
}
