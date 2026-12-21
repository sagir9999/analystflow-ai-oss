"use client";

import { X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { Button } from "@/components/ui/button";

export interface ConfirmDialogProps {
  readonly open: boolean;
  readonly title: string;
  readonly description: string;
  readonly children?: ReactNode;
  readonly onClose: () => void;
  readonly confirmLabel?: string;
  readonly onConfirm?: () => void;
  readonly cancelLabel?: string;
}

/**
 * Accessible lightweight modal dialog supporting Escape close and focus restoration.
 */
export function ConfirmDialog({
  open,
  title,
  description,
  children,
  onClose,
  confirmLabel,
  onConfirm,
  cancelLabel = "Close",
}: ConfirmDialogProps) {
  const titleId = useId();
  const descriptionId = useId();
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;

    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeButtonRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        className="w-full max-w-md rounded-xl border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] p-6 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-4">
          <div className="space-y-1">
            <h2 id={titleId} className="text-lg font-semibold text-[var(--color-text-primary)]">
              {title}
            </h2>
            <p id={descriptionId} className="text-sm text-[var(--color-text-secondary)]">
              {description}
            </p>
          </div>
          <Button
            variant="ghost"
            size="sm"
            aria-label="Close dialog"
            onClick={onClose}
            className="h-8 w-8 shrink-0 p-0"
          >
            <X aria-hidden="true" className="h-4 w-4" />
          </Button>
        </div>

        {children ? <div className="mt-4">{children}</div> : null}

        <div className="mt-6 flex flex-wrap justify-end gap-2.5">
          <button
            ref={closeButtonRef}
            type="button"
            onClick={onClose}
            className="inline-flex h-9 items-center justify-center rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-elevated)] px-3.5 text-sm font-medium text-[var(--color-text-primary)] hover:bg-[var(--color-border-subtle)]/70 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-focus-ring)]"
          >
            {cancelLabel}
          </button>
          {confirmLabel && onConfirm ? (
            <Button variant="primary" size="sm" onClick={onConfirm} className="h-9 px-3.5 text-sm">
              {confirmLabel}
            </Button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
