import { FileCheck2, FileSpreadsheet } from "lucide-react";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { UnavailableState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";

export default function ReportsPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={[{ label: "Overview", href: "/overview" }, { label: "Reports" }]}
        title="Reports & Analysis Passports"
        description="Evidence-linked analytical deliverables and tamper-evident provenance records anchored to verified runs."
        status={<StatusLabel tone="warning" label="Not connected yet" />}
      />

      <UnavailableState
        badgeLabel="Deliverables Pending"
        title="No report generation or passport backend endpoints exist yet"
        description="Generated reports, export downloads, and Analysis Passport SHA-256 verification records are scheduled for Phase 7 after analytical execution and Gate G3–G4 governance are implemented."
      />

      <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
        <Card>
          <CardHeader className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <FileSpreadsheet
                aria-hidden="true"
                className="h-4 w-4 text-[var(--color-accent-primary)]"
              />
              <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
                Structured Reports (JSON Core MVP)
              </h2>
            </div>
            <StatusLabel tone="neutral" label="Phase 7" />
          </CardHeader>
          <CardContent className="text-sm text-[var(--color-text-secondary)]">
            Executive and technical report views will reference identical backend analytical result
            IDs, versioned edits, and explicit Gate G4 publication approval.
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <FileCheck2
                aria-hidden="true"
                className="h-4 w-4 text-[var(--color-status-success-text)]"
              />
              <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
                Analysis Passports
              </h2>
            </div>
            <StatusLabel tone="neutral" label="Phase 7" />
          </CardHeader>
          <CardContent className="text-sm text-[var(--color-text-secondary)]">
            Every published deliverable will receive a provenance check record linking dataset
            versions, plan versions, tool executions, validation status, approvals, and SHA-256
            hashes.
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
