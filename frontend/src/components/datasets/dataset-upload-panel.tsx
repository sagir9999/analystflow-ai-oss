"use client";

import { useRef, useState } from "react";
import { Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import {
  MAX_DATASET_UPLOAD_BYTES,
  SUPPORTED_DATASET_EXTENSIONS,
  type DatasetRecord,
} from "@/types/dataset";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
}

export interface DatasetUploadPanelProps {
  readonly projectId: string;
  readonly onUploaded: (dataset: DatasetRecord) => void;
}

/**
 * Streaming multipart CSV/XLSX dataset uploader targeting `/api/bff/v1/projects/{id}/datasets`.
 * Reports real XHR upload byte progress without simulating server processing percentages or auto-retrying.
 */
export function DatasetUploadPanel({ projectId, onUploaded }: DatasetUploadPanelProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<{
    code: string;
    detail: string;
    requestId: string | null;
  } | null>(null);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState<{
    loaded: number;
    total: number | null;
    percent: number | null;
  } | null>(null);
  const [lastUploaded, setLastUploaded] = useState<DatasetRecord | null>(null);

  function validateFileHint(file: File): string | null {
    const lower = file.name.toLowerCase();
    const hasValidExt = SUPPORTED_DATASET_EXTENSIONS.some((ext) => lower.endsWith(ext));
    if (!hasValidExt) {
      return "Only .csv and .xlsx tabular files are supported (backend validation remains authoritative).";
    }
    if (file.size === 0) {
      return "Selected file is empty (0 bytes).";
    }
    if (file.size > MAX_DATASET_UPLOAD_BYTES) {
      return `Selected file (${formatBytes(file.size)}) exceeds the 25.00 MiB upload limit.`;
    }
    return null;
  }

  function handleFileChange(event: React.ChangeEvent<HTMLInputElement>) {
    setUploadError(null);
    setLastUploaded(null);
    setProgress(null);
    const file = event.target.files?.[0] ?? null;
    setSelectedFile(file);
    setValidationError(file ? validateFileHint(file) : null);
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedFile || uploading) return;

    const hintError = validateFileHint(selectedFile);
    if (hintError) {
      setValidationError(hintError);
      return;
    }

    setValidationError(null);
    setUploadError(null);
    setLastUploaded(null);
    setUploading(true);
    setProgress({ loaded: 0, total: selectedFile.size, percent: 0 });

    try {
      const created = await analystFlowApi.uploadDataset(projectId, selectedFile, {
        onProgress: (p) => setProgress(p),
      });
      setLastUploaded(created);
      setSelectedFile(null);
      if (inputRef.current) {
        inputRef.current.value = "";
      }
      onUploaded(created);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setUploadError({ code: err.code, detail: err.detail, requestId: err.requestId });
      } else {
        setUploadError({
          code: "UPLOAD_ERROR",
          detail: "Dataset upload failed unexpectedly. Refresh project datasets before retrying.",
          requestId: null,
        });
      }
    } finally {
      setUploading(false);
    }
  }

  const awaitingServer =
    uploading && progress !== null && progress.percent !== null && progress.percent >= 100;

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold text-[var(--color-text-primary)]">
            Upload Dataset (Immutable V0 Original)
          </h3>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Accepts UTF-8 <code>.csv</code> or macro-free <code>.xlsx</code> up to 25 MiB (max
            100,000 × 100). Original uploaded bytes are stored immutably.
          </p>
        </div>
        <StatusLabel tone="info" label="Backend Validated" />
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-4" noValidate>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1 space-y-1.5">
              <label
                htmlFor="dataset-file-input"
                className="block text-sm font-medium text-[var(--color-text-primary)]"
              >
                Dataset file
              </label>
              <input
                ref={inputRef}
                id="dataset-file-input"
                name="file"
                type="file"
                accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                disabled={uploading}
                onChange={handleFileChange}
                className="block w-full rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-sm text-[var(--color-text-primary)] file:mr-3 file:rounded-md file:border-0 file:bg-[var(--color-interactive-active)] file:px-3 file:py-1 file:text-xs file:font-medium file:text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] disabled:opacity-60"
              />
              {selectedFile ? (
                <p className="text-xs text-[var(--color-text-muted)]">
                  Selected: <span className="font-mono text-[var(--color-text-secondary)]">{selectedFile.name}</span>{" "}
                  ({formatBytes(selectedFile.size)})
                </p>
              ) : null}
            </div>
            <Button
              type="submit"
              variant="primary"
              disabled={!selectedFile || uploading || Boolean(validationError)}
            >
              <Upload aria-hidden="true" className="h-4 w-4" />
              <span>{uploading ? "Uploading…" : "Upload Dataset"}</span>
            </Button>
          </div>

          {validationError ? (
            <div
              role="alert"
              className="rounded-lg border border-[var(--color-status-warning)]/40 bg-[var(--color-status-warning)]/10 px-3 py-2 text-xs text-[var(--color-status-warning-text)]"
            >
              {validationError}
            </div>
          ) : null}

          {uploading && progress ? (
            <div className="space-y-1.5" role="status" aria-live="polite">
              <div className="flex items-center justify-between text-xs text-[var(--color-text-secondary)]">
                <span>
                  {awaitingServer
                    ? "Bytes uploaded. Validating and persisting on backend…"
                    : `Uploading bytes (${formatBytes(progress.loaded)}${
                        progress.total ? ` / ${formatBytes(progress.total)}` : ""
                      })`}
                </span>
                {progress.percent !== null ? (
                  <span className="font-mono">{progress.percent}%</span>
                ) : null}
              </div>
              <div
                role="progressbar"
                aria-label="Dataset upload progress"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={progress.percent ?? undefined}
                className="h-2 w-full overflow-hidden rounded-full bg-[var(--color-bg-inset)]"
              >
                <div
                  className="h-full bg-[var(--color-accent-primary)] transition-[width] duration-150"
                  style={{ width: `${progress.percent ?? 100}%` }}
                />
              </div>
            </div>
          ) : null}

          {uploadError ? (
            <div
              role="alert"
              className="space-y-1 rounded-lg border border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/10 px-3 py-2.5 text-xs text-[var(--color-status-critical-text)]"
            >
              <p className="font-semibold">Upload rejected ({uploadError.code})</p>
              <p>{uploadError.detail}</p>
              {uploadError.requestId ? (
                <p className="font-mono text-[11px] opacity-85">
                  Request ID: {uploadError.requestId}
                </p>
              ) : null}
            </div>
          ) : null}

          {lastUploaded ? (
            <div
              role="status"
              aria-live="polite"
              className="rounded-lg border border-[var(--color-status-success)]/40 bg-[var(--color-status-success)]/10 px-3 py-2.5 text-xs text-[var(--color-status-success-text)]"
            >
              Uploaded <strong>{lastUploaded.original_filename}</strong> as immutable V0 original (
              <span className="font-mono">{lastUploaded.source_format.toUpperCase()}</span>, status:{" "}
              <span className="font-mono">{lastUploaded.status}</span>).{" "}
              {lastUploaded.status === "pending"
                ? "Select an XLSX worksheet below to materialize V1 Parquet."
                : "V1 Parquet version is ready for schema inspection and profiling."}
            </div>
          ) : null}
        </form>
      </CardContent>
    </Card>
  );
}
