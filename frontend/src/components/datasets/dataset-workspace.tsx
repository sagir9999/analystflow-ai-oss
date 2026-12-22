"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Database, Edit3, History, RefreshCw } from "lucide-react";
import {
  DatasetDeleteOutcomeBanner,
  DatasetDeletePanel,
  DatasetEditForm,
  DatasetRestoreDialog,
} from "@/components/datasets/dataset-lifecycle-controls";
import { DatasetPreviewPanel } from "@/components/datasets/dataset-preview-panel";
import { DatasetProfilePanel } from "@/components/datasets/dataset-profile-panel";
import { DatasetQualityPanel } from "@/components/datasets/dataset-quality-panel";
import { DatasetUploadPanel } from "@/components/datasets/dataset-upload-panel";
import { WorksheetSelector } from "@/components/datasets/worksheet-selector";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel, type StatusTone } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type {
  DatasetDeleteResponse,
  DatasetRecord,
  DatasetRestorationResponse,
  DatasetStatus,
  DatasetVersionRecord,
  WorksheetSelectionResult,
} from "@/types/dataset";

type DatasetSubTab = "versions" | "preview" | "schema" | "profile" | "quality" | "worksheets";

function datasetStatusTone(status: DatasetStatus): StatusTone {
  if (status === "active") return "success";
  if (status === "pending") return "warning";
  if (status === "error") return "critical";
  return "neutral";
}

function DatasetSchemaPanel({
  versionId,
  userId,
  workspaceId,
}: {
  readonly versionId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
}) {
  const schemaQuery = useQuery({
    queryKey: queryKeys.datasetVersions.schema(userId, workspaceId, versionId),
    queryFn: ({ signal }) => analystFlowApi.getDatasetVersionSchema(versionId, signal),
  });

  if (schemaQuery.isPending) {
    return (
      <LoadingState
        label="Loading version schema"
        detail="Retrieving stored tabular column schema and profiled indicators."
      />
    );
  }

  if (schemaQuery.isError) {
    const err = schemaQuery.error;
    return (
      <ErrorState
        title="Unable to load dataset schema"
        message={err instanceof ApiClientError ? err.detail : "Failed to load version schema."}
        onRetry={() => void schemaQuery.refetch()}
      />
    );
  }

  const schema = schemaQuery.data;

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold text-[var(--color-text-primary)]">
            Column Schema (V{schema.version_number})
          </h4>
          <p className="text-xs text-[var(--color-text-secondary)]">
            {schema.row_count.toLocaleString()} rows × {schema.column_count} columns.{" "}
            {schema.profiled
              ? "Enriched with profiled logical types, ambiguity, and heuristic PII indicators."
              : "Run profiling to populate logical types, ambiguity, and heuristic PII flags."}
          </p>
        </div>
        <StatusLabel
          tone={schema.profiled ? "success" : "neutral"}
          label={schema.profiled ? "Profiled" : "Not profiled yet"}
        />
      </CardHeader>
      <CardContent>
        <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
          <table className="w-full text-left text-xs">
            <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
              <tr>
                <th className="px-3 py-2 font-medium">Column</th>
                <th className="px-3 py-2 font-medium">DuckDB Type</th>
                <th className="px-3 py-2 font-medium">Nullable</th>
                <th className="px-3 py-2 font-medium">Logical Type</th>
                <th className="px-3 py-2 font-medium">Ambiguity</th>
                <th className="px-3 py-2 font-medium">Potential PII</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--color-border-subtle)]">
              {schema.columns.map((col) => (
                <tr key={col.name} className="hover:bg-[var(--color-interactive-hover)]">
                  <td className="px-3 py-2 font-mono font-medium text-[var(--color-text-primary)]">
                    {col.name}
                  </td>
                  <td className="px-3 py-2 font-mono text-[var(--color-text-secondary)]">
                    {col.dtype}
                  </td>
                  <td className="px-3 py-2 text-[var(--color-text-secondary)]">
                    {col.nullable ? "Yes" : "No"}
                  </td>
                  <td className="px-3 py-2 font-mono text-[var(--color-text-secondary)]">
                    {col.logical_type ?? "—"}
                  </td>
                  <td className="px-3 py-2">
                    {col.type_ambiguity_flag === null ? (
                      <span className="text-[var(--color-text-muted)]">—</span>
                    ) : col.type_ambiguity_flag ? (
                      <StatusLabel tone="info" label="Flagged" />
                    ) : (
                      <span className="text-[var(--color-text-muted)]">No</span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    {col.potential_pii === null ? (
                      <span className="text-[var(--color-text-muted)]">—</span>
                    ) : col.potential_pii ? (
                      <StatusLabel tone="warning" label="Potential PII" />
                    ) : (
                      <span className="text-[var(--color-text-muted)]">None flagged</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

function DatasetDetailPanel({
  dataset,
  userId,
  workspaceId,
  onDatasetUpdated,
  onDatasetRestored,
  onDatasetDeleted,
  onReloadDatasets,
}: {
  readonly dataset: DatasetRecord;
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly onDatasetUpdated: (updated: DatasetRecord, newVersionId?: string) => void;
  readonly onDatasetRestored: (result: DatasetRestorationResponse) => void;
  readonly onDatasetDeleted: (outcome: DatasetDeleteResponse) => void;
  readonly onReloadDatasets: () => void;
}) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<DatasetSubTab>(
    dataset.source_format === "xlsx" && dataset.status === "pending" ? "worksheets" : "versions",
  );
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(
    dataset.active_version_id,
  );
  const [editingMetadata, setEditingMetadata] = useState(false);
  const [restoreTarget, setRestoreTarget] = useState<DatasetVersionRecord | null>(null);

  const versionsQuery = useQuery({
    queryKey: queryKeys.datasets.versions(userId, workspaceId, dataset.id),
    queryFn: ({ signal }) => analystFlowApi.listDatasetVersions(dataset.id, signal),
  });

  const versions = versionsQuery.data?.items ?? [];
  const effectiveVersionId =
    selectedVersionId && versions.some((v) => v.id === selectedVersionId)
      ? selectedVersionId
      : (dataset.active_version_id ?? versions[versions.length - 1]?.id ?? null);

  const tabs: { slug: DatasetSubTab; label: string; visible: boolean }[] = [
    { slug: "versions", label: "Versions & Lineage", visible: true },
    { slug: "preview", label: "Data Preview", visible: true },
    { slug: "schema", label: "Schema", visible: true },
    { slug: "profile", label: "Profile", visible: true },
    { slug: "quality", label: "Data Quality", visible: true },
    {
      slug: "worksheets",
      label: "Worksheets",
      visible: dataset.source_format === "xlsx",
    },
  ];

  function handleWorksheetSelected(result: WorksheetSelectionResult) {
    setSelectedVersionId(result.version.id);
    setActiveTab("versions");
    void queryClient.invalidateQueries({
      queryKey: queryKeys.datasets.versions(userId, workspaceId, dataset.id),
    });
    onDatasetUpdated(result.dataset, result.version.id);
  }

  return (
    <Card elevated>
      <CardHeader className="space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Database aria-hidden="true" className="h-4 w-4 text-[var(--color-accent-primary)]" />
              <h3 className="text-base font-semibold text-[var(--color-text-primary)]">
                {dataset.original_filename}
              </h3>
            </div>
            <p className="font-mono text-[11px] text-[var(--color-text-muted)]">
              Dataset ID: {dataset.id} · Immutable V0 Artifact: {dataset.original_artifact_id}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {dataset.status !== "deleted" ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setEditingMetadata((prev) => !prev)}
              >
                <Edit3 aria-hidden="true" className="h-3.5 w-3.5" />
                <span>{editingMetadata ? "Close Editor" : "Edit Dataset"}</span>
              </Button>
            ) : null}
            <StatusLabel tone="neutral" label={dataset.source_format.toUpperCase()} />
            <StatusLabel tone={datasetStatusTone(dataset.status)} label={dataset.status} />
          </div>
        </div>

        {editingMetadata ? (
          <DatasetEditForm
            dataset={dataset}
            onSaved={(updated) => {
              setEditingMetadata(false);
              onDatasetUpdated(updated);
            }}
            onCancel={() => setEditingMetadata(false)}
            onReloadRequested={() => {
              setEditingMetadata(false);
              onReloadDatasets();
            }}
          />
        ) : null}

        <div
          role="tablist"
          aria-label="Dataset inspection tabs"
          className="flex flex-wrap gap-1.5 border-b border-[var(--color-border-subtle)] pb-2"
        >
          {tabs
            .filter((t) => t.visible)
            .map((tab) => {
              const isSelected = activeTab === tab.slug;
              return (
                <button
                  key={tab.slug}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  onClick={() => setActiveTab(tab.slug)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                    isSelected
                      ? "border border-[var(--color-accent-primary)]/45 bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                      : "border border-transparent text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)] hover:text-[var(--color-text-primary)]"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {activeTab === "worksheets" && dataset.source_format === "xlsx" ? (
          <WorksheetSelector
            datasetId={dataset.id}
            userId={userId}
            workspaceId={workspaceId}
            onSelected={handleWorksheetSelected}
          />
        ) : null}

        {activeTab === "versions" ? (
          versionsQuery.isPending || (versions.length === 0 && versionsQuery.isFetching) ? (
            <LoadingState
              label="Loading dataset versions"
              detail="Fetching immutable dataset lineage from backend."
            />
          ) : versionsQuery.isError ? (
            <ErrorState
              title="Unable to load version lineage"
              message={
                versionsQuery.error instanceof ApiClientError
                  ? versionsQuery.error.detail
                  : "Failed to fetch dataset versions."
              }
              onRetry={() => void versionsQuery.refetch()}
            />
          ) : versions.length === 0 ? (
            <EmptyState
              badgeLabel="Awaiting ingestion"
              title="No materialized V1 versions yet"
              description={
                dataset.source_format === "xlsx"
                  ? "Select a worksheet in the Worksheets tab to materialize immutable V1 Parquet without modifying V0."
                  : "No active tabular version is available for this dataset."
              }
              action={
                dataset.source_format === "xlsx" ? (
                  <Button
                    type="button"
                    variant="primary"
                    size="sm"
                    onClick={() => setActiveTab("worksheets")}
                  >
                    Select Worksheet
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
              <table className="w-full text-left text-xs">
                <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
                  <tr>
                    <th className="px-3 py-2 font-medium">Version</th>
                    <th className="px-3 py-2 font-medium">Shape</th>
                    <th className="px-3 py-2 font-medium">Parent</th>
                    <th className="px-3 py-2 font-medium">Artifact ID</th>
                    <th className="px-3 py-2 font-medium">Created (UTC)</th>
                    <th className="px-3 py-2 font-medium">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--color-border-subtle)]">
                  {versions.map((ver) => {
                    const isSelected = ver.id === effectiveVersionId;
                    const isActive = ver.id === dataset.active_version_id;
                    return (
                      <tr
                        key={ver.id}
                        className={
                          isSelected
                            ? "bg-[var(--color-interactive-active)]/40"
                            : "hover:bg-[var(--color-interactive-hover)]"
                        }
                      >
                        <td className="px-3 py-2 font-mono font-medium text-[var(--color-text-primary)]">
                          V{ver.version_number}{" "}
                          {isActive ? <StatusLabel tone="success" label="Active" className="ml-1" /> : null}
                          {ver.is_restoration ? (
                            <StatusLabel tone="info" label="Restored" className="ml-1" />
                          ) : null}
                        </td>
                        <td className="px-3 py-2 font-mono text-[var(--color-text-secondary)]">
                          {ver.row_count.toLocaleString()} × {ver.column_count}
                        </td>
                        <td className="px-3 py-2 font-mono text-[var(--color-text-muted)]">
                          {ver.parent_version_id ? `${ver.parent_version_id.slice(0, 8)}…` : "V0 (raw)"}
                        </td>
                        <td className="px-3 py-2 font-mono text-[var(--color-text-muted)]">
                          {ver.artifact_id.slice(0, 8)}…
                        </td>
                        <td className="px-3 py-2 font-mono text-[var(--color-text-muted)]">
                          {ver.created_at}
                        </td>
                        <td className="px-3 py-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Button
                              type="button"
                              variant={isSelected ? "secondary" : "ghost"}
                              size="sm"
                              onClick={() => setSelectedVersionId(ver.id)}
                            >
                              {isSelected ? "Selected" : "Inspect"}
                            </Button>
                            {!isActive && dataset.status === "active" ? (
                              <Button
                                type="button"
                                variant="secondary"
                                size="sm"
                                onClick={() => setRestoreTarget(ver)}
                              >
                                <History aria-hidden="true" className="h-3 w-3" />
                                <span>Restore V{ver.version_number}</span>
                              </Button>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )
        ) : null}

        {activeTab === "versions" && restoreTarget ? (
          <DatasetRestoreDialog
            dataset={dataset}
            targetVersion={restoreTarget}
            activeVersion={versions.find((v) => v.id === dataset.active_version_id) ?? null}
            userId={userId}
            workspaceId={workspaceId}
            onRestored={(result) => {
              setRestoreTarget(null);
              setSelectedVersionId(result.restored_version.id);
              onDatasetRestored(result);
            }}
            onCancel={() => setRestoreTarget(null)}
            onReloadRequested={() => {
              setRestoreTarget(null);
              onReloadDatasets();
            }}
          />
        ) : null}

        {(activeTab === "preview" ||
          activeTab === "schema" ||
          activeTab === "profile" ||
          activeTab === "quality") &&
        !effectiveVersionId ? (
          <EmptyState
            badgeLabel="No version"
            title="Select or materialize a dataset version first"
            description="Upload a CSV or complete XLSX worksheet selection to create an immutable V1 version before inspecting preview rows, schema, profile, or quality reports."
            action={
              dataset.source_format === "xlsx" ? (
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  onClick={() => setActiveTab("worksheets")}
                >
                  Open Worksheets Tab
                </Button>
              ) : undefined
            }
          />
        ) : null}

        {activeTab === "preview" && effectiveVersionId ? (
          <DatasetPreviewPanel
            key={effectiveVersionId}
            versionId={effectiveVersionId}
            userId={userId}
            workspaceId={workspaceId}
          />
        ) : null}

        {activeTab === "schema" && effectiveVersionId ? (
          <DatasetSchemaPanel
            versionId={effectiveVersionId}
            userId={userId}
            workspaceId={workspaceId}
          />
        ) : null}

        {activeTab === "profile" && effectiveVersionId ? (
          <DatasetProfilePanel
            key={effectiveVersionId}
            versionId={effectiveVersionId}
            userId={userId}
            workspaceId={workspaceId}
          />
        ) : null}

        {activeTab === "quality" && effectiveVersionId ? (
          <DatasetQualityPanel
            versionId={effectiveVersionId}
            userId={userId}
            workspaceId={workspaceId}
            onGoToProfile={() => setActiveTab("profile")}
          />
        ) : null}

        {dataset.status !== "deleted" ? (
          <div className="border-t border-[var(--color-border-subtle)] pt-4">
            <DatasetDeletePanel
              dataset={dataset}
              onDeleted={onDatasetDeleted}
              onReloadRequested={onReloadDatasets}
            />
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

export interface DatasetWorkspaceProps {
  readonly projectId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
}

/**
 * Full project-scoped Dataset section integrating upload, worksheet selection, version lineage,
 * schema inspection, profiling jobs, and data quality reports through same-origin BFF routes.
 */
export function DatasetWorkspace({ projectId, userId, workspaceId }: DatasetWorkspaceProps) {
  const queryClient = useQueryClient();
  const [cursor, setCursor] = useState<string | null>(null);
  const [cursorHistory, setCursorHistory] = useState<Array<string | null>>([]);
  const [selectedDatasetId, setSelectedDatasetId] = useState<string | null>(null);
  const [restoreBanner, setRestoreBanner] = useState<DatasetRestorationResponse | null>(null);
  const [deleteOutcome, setDeleteOutcome] = useState<DatasetDeleteResponse | null>(null);
  const pageLimit = 10;

  const listQuery = useQuery({
    queryKey: queryKeys.datasets.list(userId, workspaceId, projectId, cursor, pageLimit),
    queryFn: ({ signal }) =>
      analystFlowApi.listProjectDatasets(projectId, { cursor, limit: pageLimit, signal }),
  });

  const items = listQuery.data?.items ?? [];
  const selectedDataset =
    items.find((d) => d.id === selectedDatasetId) ?? items[0] ?? null;

  function invalidateProjectDatasets() {
    void queryClient.invalidateQueries({
      queryKey: ["datasets", "list", { userId, workspaceId, projectId }],
    });
  }

  function handleUploaded(created: DatasetRecord) {
    setCursor(null);
    setCursorHistory([]);
    setSelectedDatasetId(created.id);
    invalidateProjectDatasets();
  }

  function handleDatasetUpdated(updated: DatasetRecord) {
    setSelectedDatasetId(updated.id);
    invalidateProjectDatasets();
  }

  function handleDatasetRestored(result: DatasetRestorationResponse) {
    setRestoreBanner(result);
    setSelectedDatasetId(result.dataset.id);
    invalidateProjectDatasets();
  }

  function handleDatasetDeleted(outcome: DatasetDeleteResponse) {
    setDeleteOutcome(outcome);
    if (selectedDatasetId === outcome.dataset_id) {
      setSelectedDatasetId(null);
    }
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.datasets.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.datasetVersions.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.jobs.all }),
    ]);
  }

  return (
    <div className="space-y-6">
      <DatasetUploadPanel projectId={projectId} onUploaded={handleUploaded} />

      {restoreBanner ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--color-accent-primary)]/40 bg-[var(--color-interactive-active)] px-3 py-2 text-xs text-[var(--color-text-primary)]"
        >
          <span>
            Restored <strong>V{restoreBanner.source_version_number}</strong> as immutable active{" "}
            <strong>V{restoreBanner.restored_version.version_number}</strong>. Invalidated{" "}
            {restoreBanner.invalidated_transformation_proposals.length} proposal(s),{" "}
            {restoreBanner.invalidated_plan_versions.length} plan revision(s), and{" "}
            {restoreBanner.invalidated_approval_requests.length} approval request(s). Retained{" "}
            {restoreBanner.retained_historical_results_count} historical result(s).
          </span>
          <Button type="button" variant="ghost" size="sm" onClick={() => setRestoreBanner(null)}>
            Dismiss
          </Button>
        </div>
      ) : null}

      {deleteOutcome ? (
        <DatasetDeleteOutcomeBanner
          outcome={deleteOutcome}
          onDismiss={() => setDeleteOutcome(null)}
        />
      ) : null}

      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-semibold text-[var(--color-text-primary)]">
              Project Datasets
            </h3>
            <p className="text-xs text-[var(--color-text-secondary)]">
              Backend-owned datasets scoped to this project. Cross-tenant access is denied server-side.
            </p>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => void listQuery.refetch()}
          >
            <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </Button>
        </CardHeader>
        <CardContent className="space-y-4">
          {listQuery.isPending ? (
            <LoadingState
              label="Loading project datasets"
              detail="Fetching paginated dataset records via same-origin BFF."
            />
          ) : listQuery.isError ? (
            <ErrorState
              title="Unable to load datasets"
              message={
                listQuery.error instanceof ApiClientError
                  ? listQuery.error.detail
                  : "Failed to retrieve datasets for this project."
              }
              onRetry={() => void listQuery.refetch()}
            />
          ) : items.length === 0 ? (
            <EmptyState
              badgeLabel="No datasets"
              title="No datasets uploaded yet"
              description="Upload a synthetic or authorized CSV/XLSX dataset above to create an immutable V0 original and begin profiling."
            />
          ) : (
            <div className="space-y-3">
              <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
                    <tr>
                      <th className="px-3 py-2 font-medium">Filename</th>
                      <th className="px-3 py-2 font-medium">Format</th>
                      <th className="px-3 py-2 font-medium">Status</th>
                      <th className="px-3 py-2 font-medium">Active Version</th>
                      <th className="px-3 py-2 font-medium">Uploaded (UTC)</th>
                      <th className="px-3 py-2 font-medium">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--color-border-subtle)]">
                    {items.map((ds) => {
                      const isSelected = selectedDataset?.id === ds.id;
                      return (
                        <tr
                          key={ds.id}
                          className={
                            isSelected
                              ? "bg-[var(--color-interactive-active)]/40"
                              : "hover:bg-[var(--color-interactive-hover)]"
                          }
                        >
                          <td className="px-3 py-2 font-medium text-[var(--color-text-primary)]">
                            {ds.original_filename}
                          </td>
                          <td className="px-3 py-2 font-mono text-[var(--color-text-secondary)]">
                            {ds.source_format.toUpperCase()}
                          </td>
                          <td className="px-3 py-2">
                            <StatusLabel tone={datasetStatusTone(ds.status)} label={ds.status} />
                          </td>
                          <td className="px-3 py-2 font-mono text-[var(--color-text-muted)]">
                            {ds.active_version_id ? `${ds.active_version_id.slice(0, 8)}…` : "Pending"}
                          </td>
                          <td className="px-3 py-2 font-mono text-[var(--color-text-muted)]">
                            {ds.created_at}
                          </td>
                          <td className="px-3 py-2">
                            <Button
                              type="button"
                              variant={isSelected ? "secondary" : "ghost"}
                              size="sm"
                              onClick={() => setSelectedDatasetId(ds.id)}
                            >
                              {isSelected ? "Open" : "Inspect"}
                            </Button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {(cursorHistory.length > 0 || listQuery.data.has_more) ? (
                <div className="flex items-center justify-end gap-2">
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    disabled={cursorHistory.length === 0}
                    onClick={() => {
                      const prev = cursorHistory[cursorHistory.length - 1] ?? null;
                      setCursorHistory((h) => h.slice(0, -1));
                      setCursor(prev);
                    }}
                  >
                    Previous Page
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    disabled={!listQuery.data.has_more || !listQuery.data.cursor}
                    onClick={() => {
                      setCursorHistory((h) => [...h, cursor]);
                      setCursor(listQuery.data.cursor);
                    }}
                  >
                    Next Page
                  </Button>
                </div>
              ) : null}
            </div>
          )}
        </CardContent>
      </Card>

      {selectedDataset ? (
        <DatasetDetailPanel
          key={`${selectedDataset.id}:${selectedDataset.active_version_id ?? "none"}:${selectedDataset.row_version}`}
          dataset={selectedDataset}
          userId={userId}
          workspaceId={workspaceId}
          onDatasetUpdated={handleDatasetUpdated}
          onDatasetRestored={handleDatasetRestored}
          onDatasetDeleted={handleDatasetDeleted}
          onReloadDatasets={() => {
            invalidateProjectDatasets();
            void listQuery.refetch();
          }}
        />
      ) : null}
    </div>
  );
}
