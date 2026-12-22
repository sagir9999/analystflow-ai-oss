import { ShieldCheck } from "lucide-react";
import { LiveReviewCenter } from "@/components/preprocessing/live-review-center";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { StatusLabel } from "@/components/ui/status-label";

const GOVERNANCE_GATES = [
  {
    gate: "Gate G1",
    title: "Analytical Plan Approval",
    scope: "Confirm objective interpretation, selected methods, assumptions, and tool scopes.",
  },
  {
    gate: "Gate G2",
    title: "Material Data Preparation",
    scope: "Authorize material transformations with preview impact metrics before execution.",
  },
  {
    gate: "Gate G3",
    title: "Insights & Validation Review",
    scope: "Inspect computed evidence, methodology, caveats, and non-waivable validation status.",
  },
  {
    gate: "Gate G4",
    title: "Deliverable Publication",
    scope: "Authorize staged publication of final Report versions and Analysis Passports.",
  },
] as const;

export default function ReviewCenterPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={[{ label: "Overview", href: "/overview" }, { label: "Review Center" }]}
        title="Review Center"
        description="Human-in-the-loop approval workspace enforcing backend-authoritative Gate G1–G4 checks."
        status={<StatusLabel tone="info" label="Gate G2 Connected" />}
      />

      <section aria-labelledby="g2-queue-heading" className="space-y-3">
        <h2
          id="g2-queue-heading"
          className="text-lg font-semibold text-[var(--color-text-primary)]"
        >
          Gate G2 Approval Queue
        </h2>
        <LiveReviewCenter />
      </section>

      <section aria-labelledby="gates-overview-heading" className="space-y-4">
        <h2
          id="gates-overview-heading"
          className="text-lg font-semibold text-[var(--color-text-primary)]"
        >
          Mandatory Governance Gates Status
        </h2>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {GOVERNANCE_GATES.map((item) => {
            const isG2 = item.gate === "Gate G2";
            return (
              <Card key={item.gate}>
                <CardHeader className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <ShieldCheck
                      aria-hidden="true"
                      className="h-4 w-4 text-[var(--color-accent-primary)]"
                    />
                    <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
                      {item.gate}: {item.title}
                    </h3>
                  </div>
                  <StatusLabel
                    tone={isG2 ? "success" : "neutral"}
                    label={isG2 ? "Active (Phase 4.9)" : "Backend Pending"}
                  />
                </CardHeader>
                <CardContent>
                  <p className="text-sm text-[var(--color-text-secondary)]">{item.scope}</p>
                </CardContent>
              </Card>
            );
          })}
        </div>
      </section>
    </div>
  );
}
