"use client";

import { RefreshCw } from "lucide-react";
import { useSessionWorkspace } from "@/components/providers/app-providers";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { ErrorState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";

export default function SettingsPage() {
  const {
    availability,
    healthReady,
    me,
    meLoading,
    meError,
    workspace,
    workspaceLoading,
    workspaceError,
    refreshAll,
  } = useSessionWorkspace();

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={[{ label: "Overview", href: "/overview" }, { label: "Settings" }]}
        title="Settings & Development Context"
        description="Backend-derived local development identity, personal workspace details, and non-secret runtime availability."
        status={
          <StatusLabel
            tone={availability === "foundation_ready" ? "info" : "warning"}
            label={
              availability === "foundation_ready"
                ? "Local Foundation Ready"
                : "Development Mode"
            }
          />
        }
        actions={
          <Button variant="secondary" size="md" onClick={() => void refreshAll()}>
            <RefreshCw aria-hidden="true" className="h-4 w-4" />
            <span>Refresh Context</span>
          </Button>
        }
      />

      {meError ? (
        <ErrorState
          title="Identity resolution failed"
          message={meError.detail}
          onRetry={() => void refreshAll()}
        />
      ) : null}

      {!meError && workspaceError ? (
        <ErrorState
          title="Workspace resolution failed"
          message={workspaceError.detail}
          onRetry={() => void refreshAll()}
        />
      ) : null}

      <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
        <Card>
          <CardHeader className="flex items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
              Current Development Identity & Workspace
            </h2>
            <StatusLabel
              tone={me && workspace ? "info" : "warning"}
              label={me && workspace ? "Backend Verified" : "Unavailable"}
            />
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <dl className="space-y-2.5">
              <div>
                <dt className="text-xs text-[var(--color-text-muted)]">Identity Display Name</dt>
                <dd className="text-sm font-medium text-[var(--color-text-primary)]">
                  {meLoading
                    ? "Loading..."
                    : me
                      ? `${me.display_name} (${me.status})`
                      : "Unavailable"}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-[var(--color-text-muted)]">Authentication Mode</dt>
                <dd className="font-mono text-xs text-[var(--color-text-secondary)]">
                  {me
                    ? `${me.auth_mode} (hosted_auth_implemented=${String(me.hosted_auth_implemented)})`
                    : "Hosted OIDC login is not implemented"}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-[var(--color-text-muted)]">Personal Workspace</dt>
                <dd className="text-xs text-[var(--color-text-secondary)]">
                  {workspaceLoading
                    ? "Loading..."
                    : workspace
                      ? `${workspace.name} — status: ${workspace.status} (v${workspace.row_version})`
                      : "No active personal workspace resolved"}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-[var(--color-text-muted)]">Transport Boundary</dt>
                <dd className="text-xs text-[var(--color-text-muted)]">
                  Same-origin controlled Next.js BFF (/api/bff/*); browser holds no bearer tokens or
                  localStorage session credentials.
                </dd>
              </div>
            </dl>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
              Preferences & AI Usage Budgets
            </h2>
            <StatusLabel tone="neutral" label="Not implemented yet" />
          </CardHeader>
          <CardContent className="space-y-2 text-sm text-[var(--color-text-secondary)]">
            <p>
              User preferences (<code className="text-xs">Conditional V1</code>) and live AI
              expenditure ledgers (Phase 5 privacy/budget gateway) remain unimplemented.
            </p>
            <p className="text-xs text-[var(--color-text-muted)]">
              AI provider status reported by backend readiness:{" "}
              <code>{healthReady?.payload.components.ai_provider ?? "unknown"}</code>.
            </p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
