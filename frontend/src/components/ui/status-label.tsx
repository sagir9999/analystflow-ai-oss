import type { LucideIcon } from "lucide-react";
import {
  AlertCircle,
  AlertTriangle,
  Bot,
  CheckCircle2,
  CircleDashed,
  Info,
} from "lucide-react";

export type StatusTone = "neutral" | "info" | "ai" | "success" | "warning" | "critical";

const TONE_STYLES: Record<StatusTone, { classes: string; icon: LucideIcon }> = {
  neutral: {
    classes:
      "border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]",
    icon: CircleDashed,
  },
  info: {
    classes:
      "border-[var(--color-accent-primary)]/40 bg-[var(--color-accent-primary)]/15 text-[#C7D2FE]",
    icon: Info,
  },
  ai: {
    classes:
      "border-[var(--color-accent-ai)]/45 bg-[var(--color-accent-ai)]/15 text-[var(--color-accent-ai-text)]",
    icon: Bot,
  },
  success: {
    classes:
      "border-[var(--color-status-success)]/40 bg-[var(--color-status-success)]/12 text-[var(--color-status-success-text)]",
    icon: CheckCircle2,
  },
  warning: {
    classes:
      "border-[var(--color-status-warning)]/40 bg-[var(--color-status-warning)]/12 text-[var(--color-status-warning-text)]",
    icon: AlertTriangle,
  },
  critical: {
    classes:
      "border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/12 text-[var(--color-status-critical-text)]",
    icon: AlertCircle,
  },
};

export interface StatusLabelProps {
  readonly tone?: StatusTone;
  readonly label: string;
  readonly className?: string;
}

/**
 * Semantic status pill pairing an explicit icon and text label (never color alone).
 */
export function StatusLabel({ tone = "neutral", label, className = "" }: StatusLabelProps) {
  const { classes, icon: Icon } = TONE_STYLES[tone];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${classes} ${className}`.trim()}
    >
      <Icon aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
      <span>{label}</span>
    </span>
  );
}
