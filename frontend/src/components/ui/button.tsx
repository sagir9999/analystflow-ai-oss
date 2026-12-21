import type { ButtonHTMLAttributes, ReactNode } from "react";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md";

export function buttonClasses(
  variant: ButtonVariant = "primary",
  size: ButtonSize = "md",
  className = "",
): string {
  const base =
    "inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors " +
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-focus-ring)] " +
    "disabled:cursor-not-allowed disabled:opacity-60";

  const sizeStyles: Record<ButtonSize, string> = {
    sm: "h-8 px-3 text-xs",
    md: "h-10 px-4 text-sm",
  };

  const variantStyles: Record<ButtonVariant, string> = {
    primary:
      "bg-[var(--color-accent-primary-solid)] text-[var(--color-text-on-accent)] " +
      "hover:bg-[var(--color-accent-primary-hover)] border border-[var(--color-accent-primary)]/40",
    secondary:
      "bg-[var(--color-bg-elevated)] text-[var(--color-text-primary)] " +
      "hover:bg-[var(--color-border-subtle)]/70 border border-[var(--color-border-subtle)]",
    ghost:
      "bg-transparent text-[var(--color-text-secondary)] " +
      "hover:bg-[var(--color-interactive-hover)] hover:text-[var(--color-text-primary)] border border-transparent",
    danger:
      "bg-[var(--color-status-critical)]/15 text-[var(--color-status-critical-text)] " +
      "hover:bg-[var(--color-status-critical)]/25 border border-[var(--color-status-critical)]/40",
  };

  return `${base} ${sizeStyles[size]} ${variantStyles[variant]} ${className}`.trim();
}

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  readonly variant?: ButtonVariant;
  readonly size?: ButtonSize;
  readonly children: ReactNode;
}

export function Button({
  variant = "primary",
  size = "md",
  type = "button",
  className = "",
  children,
  ...rest
}: ButtonProps) {
  return (
    <button type={type} className={buttonClasses(variant, size, className)} {...rest}>
      {children}
    </button>
  );
}
