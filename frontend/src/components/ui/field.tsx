import type {
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";

interface FieldWrapperProps {
  readonly id: string;
  readonly label: string;
  readonly required?: boolean;
  readonly hint?: string;
  readonly error?: string;
  readonly children: ReactNode;
}

export function FieldGroup({
  id,
  label,
  required = false,
  hint,
  error,
  children,
}: FieldWrapperProps) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <label htmlFor={id} className="text-sm font-medium text-[var(--color-text-primary)]">
          {label}
          {required ? (
            <span aria-hidden="true" className="ml-1 text-[var(--color-status-critical-text)]">
              *
            </span>
          ) : null}
        </label>
        {!required ? (
          <span className="text-xs text-[var(--color-text-muted)]">Optional</span>
        ) : (
          <span className="sr-only">Required</span>
        )}
      </div>

      {children}

      {hint ? (
        <p id={`${id}-hint`} className="text-xs text-[var(--color-text-muted)]">
          {hint}
        </p>
      ) : null}

      {error ? (
        <p
          id={`${id}-error`}
          role="alert"
          className="text-xs font-medium text-[var(--color-status-critical-text)]"
        >
          {error}
        </p>
      ) : null}
    </div>
  );
}

const CONTROL_BASE_CLASSES =
  "w-full rounded-lg border bg-[var(--color-bg-inset)] px-3.5 py-2.5 text-sm " +
  "text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)] " +
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-focus-ring)] " +
  "disabled:cursor-not-allowed disabled:bg-[var(--color-disabled-bg)] disabled:text-[var(--color-disabled-text)]";

function controlBorder(hasError: boolean): string {
  return hasError
    ? "border-[var(--color-status-critical)]"
    : "border-[var(--color-border-subtle)] hover:border-[var(--color-border-strong)]";
}

function buildDescribedBy(id: string, hasHint: boolean, hasError: boolean): string | undefined {
  const parts: string[] = [];
  if (hasHint) parts.push(`${id}-hint`);
  if (hasError) parts.push(`${id}-error`);
  return parts.length > 0 ? parts.join(" ") : undefined;
}

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  readonly id: string;
  readonly label: string;
  readonly hint?: string;
  readonly error?: string;
}

export function TextInput({
  id,
  label,
  required = false,
  hint,
  error,
  className = "",
  ...rest
}: InputProps) {
  const describedBy = buildDescribedBy(id, Boolean(hint), Boolean(error));
  return (
    <FieldGroup id={id} label={label} required={required} hint={hint} error={error}>
      <input
        id={id}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={`${CONTROL_BASE_CLASSES} ${controlBorder(Boolean(error))} ${className}`.trim()}
        {...rest}
      />
    </FieldGroup>
  );
}

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  readonly id: string;
  readonly label: string;
  readonly hint?: string;
  readonly error?: string;
}

export function Textarea({
  id,
  label,
  required = false,
  hint,
  error,
  className = "",
  rows = 4,
  ...rest
}: TextareaProps) {
  const describedBy = buildDescribedBy(id, Boolean(hint), Boolean(error));
  return (
    <FieldGroup id={id} label={label} required={required} hint={hint} error={error}>
      <textarea
        id={id}
        rows={rows}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={`${CONTROL_BASE_CLASSES} resize-y ${controlBorder(Boolean(error))} ${className}`.trim()}
        {...rest}
      />
    </FieldGroup>
  );
}

export interface SelectOption {
  readonly value: string;
  readonly label: string;
}

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  readonly id: string;
  readonly label: string;
  readonly options: readonly SelectOption[];
  readonly hint?: string;
  readonly error?: string;
}

export function SelectField({
  id,
  label,
  options,
  required = false,
  hint,
  error,
  className = "",
  ...rest
}: SelectProps) {
  const describedBy = buildDescribedBy(id, Boolean(hint), Boolean(error));
  return (
    <FieldGroup id={id} label={label} required={required} hint={hint} error={error}>
      <select
        id={id}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={`${CONTROL_BASE_CLASSES} ${controlBorder(Boolean(error))} ${className}`.trim()}
        {...rest}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </FieldGroup>
  );
}
