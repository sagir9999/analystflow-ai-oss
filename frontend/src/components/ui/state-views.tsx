import type { LucideIcon } from "lucide-react";
import { AlertCircle, FolderOpen, Loader2, Unplug } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { StatusLabel } from "@/components/ui/status-label";

export interface SectionHeadingProps {
  readonly id?: string;
  readonly title: string;
  readonly description?: string;
  readonly action?: ReactNode;
}

export function SectionHeading({ id, title, description, action }: SectionHeadingProps) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="space-y-1">
        <h2
          id={id}
          className="text-lg font-semibold tracking-tight text-[var(--color-text-primary)]"
        >
          {title}
        </h2>
        {description ? (
          <p className="text-sm text-[var(--color-text-secondary)]">{description}</p>
        ) : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}

interface StateCardProps {
  readonly icon: LucideIcon;
  readonly badgeLabel: string;
  readonly badgeTone: "neutral" | "info" | "warning" | "critical";
  readonly title: string;
  readonly description: string;
  readonly action?: ReactNode;
  readonly role?: "status" | "alert";
}

function StateCard({
  icon: Icon,
  badgeLabel,
  badgeTone,
  title,
  description,
  action,
  role = "status",
}: StateCardProps) {
  return (
    <Card>
      <CardContent className="flex flex-col items-start gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div role={role} className="flex items-start gap-4">
          <span
            aria-hidden="true"
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]"
          >
            <Icon className="h-5 w-5" />
          </span>
          <div className="space-y-1.5">
            <StatusLabel tone={badgeTone} label={badgeLabel} />
            <h3 className="text-base font-semibold text-[var(--color-text-primary)]">{title}</h3>
            <p className="max-w-2xl text-sm text-[var(--color-text-secondary)]">{description}</p>
          </div>
        </div>
        {action ? <div className="shrink-0">{action}</div> : null}
      </CardContent>
    </Card>
  );
}

export interface EmptyStateProps {
  readonly title: string;
  readonly description: string;
  readonly badgeLabel?: string;
  readonly action?: ReactNode;
}

export function EmptyState({
  title,
  description,
  badgeLabel = "No items",
  action,
}: EmptyStateProps) {
  return (
    <StateCard
      icon={FolderOpen}
      badgeLabel={badgeLabel}
      badgeTone="neutral"
      title={title}
      description={description}
      action={action}
    />
  );
}

export interface LoadingStateProps {
  readonly label?: string;
  readonly detail?: string;
}

export function LoadingState({
  label = "Loading workspace state",
  detail = "Waiting for authoritative backend response. No progress percentage is simulated.",
}: LoadingStateProps) {
  return (
    <Card>
      <CardContent>
        <div role="status" aria-live="polite" className="flex items-center gap-3">
          <Loader2
            aria-hidden="true"
            className="h-5 w-5 animate-spin text-[var(--color-accent-primary)]"
          />
          <div>
            <p className="text-sm font-medium text-[var(--color-text-primary)]">{label}</p>
            <p className="text-xs text-[var(--color-text-muted)]">{detail}</p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export interface ErrorStateProps {
  readonly title?: string;
  readonly message: string;
  readonly onRetry?: () => void;
}

export function ErrorState({
  title = "Unable to load workspace resource",
  message,
  onRetry,
}: ErrorStateProps) {
  return (
    <StateCard
      icon={AlertCircle}
      badgeLabel="Request Error"
      badgeTone="critical"
      title={title}
      description={message}
      role="alert"
      action={
        onRetry ? (
          <Button variant="secondary" size="sm" onClick={onRetry}>
            Retry
          </Button>
        ) : undefined
      }
    />
  );
}

export interface UnavailableStateProps {
  readonly title: string;
  readonly description: string;
  readonly badgeLabel?: string;
  readonly action?: ReactNode;
}

export function UnavailableState({
  title,
  description,
  badgeLabel = "Not connected yet",
  action,
}: UnavailableStateProps) {
  return (
    <StateCard
      icon={Unplug}
      badgeLabel={badgeLabel}
      badgeTone="warning"
      title={title}
      description={description}
      action={action}
    />
  );
}
