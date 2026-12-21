"use client";

import { Bot, ShieldAlert, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { StatusLabel } from "@/components/ui/status-label";

export interface AiAnalystPanelProps {
  readonly open: boolean;
  readonly onClose: () => void;
}

const PLANNED_AI_CAPABILITIES = [
  "Interpret business objectives into structured, versioned analytical plans.",
  "Summarize dataset quality signals and propose governed preparation steps.",
  "Link insights directly to verified backend analytical results and caveats.",
] as const;

export function AiAnalystPanel({ open, onClose }: AiAnalystPanelProps) {
  if (!open) return null;

  return (
    <>
      <div
        aria-hidden="true"
        className="fixed inset-0 z-30 bg-black/60 lg:hidden"
        onClick={onClose}
      />
      <aside
        id="ai-analyst-panel"
        aria-label="AI Analyst panel"
        className="fixed inset-y-0 right-0 z-40 flex w-full max-w-[360px] shrink-0 flex-col border-l border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] shadow-2xl lg:static lg:z-auto lg:w-[340px] lg:max-w-none lg:bg-[var(--color-bg-surface)]/95 lg:shadow-none xl:w-[360px]"
      >
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-[var(--color-border-subtle)] px-4">
          <div className="flex items-center gap-2.5">
            <span
              aria-hidden="true"
              className="flex h-8 w-8 items-center justify-center rounded-lg border border-[var(--color-accent-ai)]/40 bg-[var(--color-accent-ai)]/15 text-[var(--color-accent-ai-text)]"
            >
              <Bot className="h-4 w-4" />
            </span>
            <h2 className="text-sm font-semibold text-[var(--color-text-primary)]">AI Analyst</h2>
          </div>

          <Button
            variant="ghost"
            size="sm"
            aria-label="Collapse AI Analyst panel"
            onClick={onClose}
            className="h-8 w-8 p-0"
          >
            <X aria-hidden="true" className="h-4 w-4" />
          </Button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <StatusLabel tone="ai" label="Not connected" />
            <span className="font-mono text-[11px] text-[var(--color-text-muted)]">
              Phase 5 AI Gateway Pending
            </span>
          </div>

          <Card elevated>
            <CardContent className="space-y-3 p-4">
              <h3 className="text-xs font-semibold tracking-wide text-[var(--color-text-primary)] uppercase">
                Planned Assistant Capabilities
              </h3>
              <p className="text-xs text-[var(--color-text-secondary)]">
                The AI Analyst will propose analytical plans, data transformations, and
                evidence-linked interpretations using registered backend tools only.
              </p>
              <ul className="space-y-2 text-xs text-[var(--color-text-secondary)]">
                {PLANNED_AI_CAPABILITIES.map((item) => (
                  <li key={item} className="flex items-start gap-2">
                    <span
                      aria-hidden="true"
                      className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--color-accent-ai)]"
                    />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <div
            role="note"
            className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3.5 text-xs text-[var(--color-text-secondary)]"
          >
            <div className="flex items-center gap-2 font-semibold text-[var(--color-text-primary)]">
              <ShieldAlert
                aria-hidden="true"
                className="h-4 w-4 text-[var(--color-status-warning-text)]"
              />
              <span>Human Governance Rule</span>
            </div>
            <p className="mt-1.5">
              Conversational prompts cannot execute arbitrary code, access raw unauthorized
              datasets, or substitute for formal Gate G1–G4 human approvals.
            </p>
          </div>
        </div>

        <div className="border-t border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)]/90 p-4">
          <p className="text-xs font-medium text-[var(--color-text-secondary)]">
            Assistant Messaging Unavailable
          </p>
          <p className="mt-1 text-xs text-[var(--color-text-muted)]">
            Prompt submission is disabled in this design shell until backend orchestration and the
            privacy/budget gateway are connected.
          </p>
        </div>
      </aside>
    </>
  );
}
