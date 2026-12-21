import type { HTMLAttributes, ReactNode } from "react";

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  readonly children: ReactNode;
  readonly elevated?: boolean;
}

export function Card({ children, elevated = false, className = "", ...rest }: CardProps) {
  const surface = elevated ? "bg-[var(--color-bg-elevated)]/85" : "bg-[var(--color-bg-surface)]";
  return (
    <div
      className={`rounded-xl border border-[var(--color-border-subtle)] ${surface} ${className}`.trim()}
      {...rest}
    >
      {children}
    </div>
  );
}

export interface CardSectionProps {
  readonly children: ReactNode;
  readonly className?: string;
}

export function CardHeader({ children, className = "" }: CardSectionProps) {
  return (
    <div className={`border-b border-[var(--color-border-subtle)] px-5 py-4 ${className}`.trim()}>
      {children}
    </div>
  );
}

export function CardContent({ children, className = "" }: CardSectionProps) {
  return <div className={`p-5 ${className}`.trim()}>{children}</div>;
}

export function CardFooter({ children, className = "" }: CardSectionProps) {
  return (
    <div
      className={`border-t border-[var(--color-border-subtle)] px-5 py-3.5 text-xs ${className}`.trim()}
    >
      {children}
    </div>
  );
}
