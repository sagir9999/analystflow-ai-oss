"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, CheckCircle2, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { validateProjectCreateInput } from "@/components/projects/project-create-form";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { SelectField, TextInput, Textarea } from "@/components/ui/field";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { ProjectUpdatePayload } from "@/types/api";
import {
  PROJECT_DESCRIPTION_MAX_LENGTH,
  PROJECT_DOMAINS,
  PROJECT_NAME_MAX_LENGTH,
  PROJECT_OBJECTIVE_MAX_LENGTH,
  type ProjectDomain,
  type ProjectRecord,
} from "@/types/project";

export interface ProjectEditFormProps {
  readonly project: ProjectRecord;
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly onReloadLatest?: () => Promise<unknown>;
  /**
   * Optional controlled handler for deterministic unit testing of update & 409 conflicts.
   */
  readonly onUpdate?: (payload: ProjectUpdatePayload) => Promise<ProjectRecord>;
}

interface FieldErrors {
  name?: string;
  business_objective?: string;
  description?: string;
  domain?: string;
}

export function ProjectEditForm({
  project,
  userId,
  workspaceId,
  onReloadLatest,
  onUpdate,
}: ProjectEditFormProps) {
  const queryClient = useQueryClient();

  const [name, setName] = useState(project.name);
  const [businessObjective, setBusinessObjective] = useState(project.business_objective);
  const [description, setDescription] = useState(project.description ?? "");
  const [domain, setDomain] = useState<ProjectDomain>(project.domain);

  const [errors, setErrors] = useState<FieldErrors>({});
  const [conflictDetail, setConflictDetail] = useState<string | null>(null);
  const [saveMessage, setSaveMessage] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  const scopeKey = `${userId ?? ""}:${workspaceId ?? ""}`;
  const latestScopeRef = useRef(scopeKey);
  useEffect(() => {
    latestScopeRef.current = scopeKey;
  }, [scopeKey]);

  const mutation = useMutation({
    mutationFn: (payload: ProjectUpdatePayload) =>
      onUpdate ? onUpdate(payload) : analystFlowApi.updateProject(project.id, payload),
    retry: false,
  });

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (mutation.isPending) return;

    const validated = validateProjectCreateInput({
      name,
      business_objective: businessObjective,
      description,
      domain,
    });
    setErrors(validated.errors);
    setSaveMessage(null);
    setConflictDetail(null);

    if (!validated.payload) return;

    const payload: ProjectUpdatePayload = {
      expected_row_version: project.row_version,
      name: validated.payload.name,
      business_objective: validated.payload.business_objective,
      description: validated.payload.description,
      domain: validated.payload.domain,
    };

    const submitScope = latestScopeRef.current;
    try {
      const updated = await mutation.mutateAsync(payload);
      if (latestScopeRef.current !== submitScope) {
        return;
      }
      queryClient.setQueryData(
        queryKeys.projects.detail(userId, workspaceId, project.id),
        updated,
      );
      await queryClient.invalidateQueries({ queryKey: queryKeys.projects.all });
      setName(updated.name);
      setBusinessObjective(updated.business_objective);
      setDescription(updated.description ?? "");
      setDomain(updated.domain);
      setSaveMessage({
        kind: "success",
        text: `Metadata saved cleanly (version v${updated.row_version}).`,
      });
    } catch (error) {
      if (error instanceof ApiClientError && error.status === 409) {
        setConflictDetail(
          `${error.detail} Your unsaved edits remain in the form so you can review the latest server state before saving.`,
        );
        return;
      }
      const msg =
        error instanceof ApiClientError
          ? `${error.detail}${error.requestId ? ` (Request ID: ${error.requestId})` : ""}`
          : "Failed to update project metadata.";
      setSaveMessage({ kind: "error", text: msg });
    }
  };

  const handleReloadServerData = async () => {
    setConflictDetail(null);
    setSaveMessage(null);
    const latest = onReloadLatest
      ? ((await onReloadLatest()) as { data?: ProjectRecord } | undefined)?.data ?? project
      : await analystFlowApi.getProject(project.id);
    if (!onReloadLatest) {
      queryClient.setQueryData(
        queryKeys.projects.detail(userId, workspaceId, project.id),
        latest,
      );
    }
    setName(latest.name);
    setBusinessObjective(latest.business_objective);
    setDescription(latest.description ?? "");
    setDomain(latest.domain);
  };

  const domainOptions = PROJECT_DOMAINS.map((item) => ({
    value: item.value,
    label: item.label,
  }));

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
            Edit Project Metadata
          </h2>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Optimistic concurrency enforced via{" "}
            <code className="text-[var(--color-text-primary)]">expected_row_version</code> (currently{" "}
            <code className="text-[var(--color-text-primary)]">v{project.row_version}</code>).
            Lifecycle status, IDs, and ownership are backend-immutable here.
          </p>
        </div>
        <StatusLabel tone="neutral" label={`Row v${project.row_version}`} />
      </CardHeader>

      <CardContent className="space-y-4">
        {conflictDetail ? (
          <div
            role="alert"
            className="flex flex-col gap-3 rounded-lg border border-[var(--color-status-warning)]/50 bg-[var(--color-status-warning)]/10 p-3.5 text-xs text-[var(--color-text-primary)] sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="flex items-start gap-2.5">
              <AlertTriangle
                aria-hidden="true"
                className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-status-warning-text)]"
              />
              <div>
                <p className="font-semibold text-[var(--color-status-warning-text)]">
                  Stale Version Conflict (HTTP 409)
                </p>
                <p className="mt-1 text-[var(--color-text-secondary)]">{conflictDetail}</p>
              </div>
            </div>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void handleReloadServerData()}
              className="shrink-0"
            >
              <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Reload Latest Server Version</span>
            </Button>
          </div>
        ) : null}

        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          <TextInput
            id="edit-project-name"
            name="name"
            label="Project Name"
            required
            maxLength={PROJECT_NAME_MAX_LENGTH}
            disabled={mutation.isPending}
            value={name}
            onChange={(event) => setName(event.target.value)}
            error={errors.name}
          />

          <SelectField
            id="edit-project-domain"
            name="domain"
            label="Business Domain"
            required
            disabled={mutation.isPending}
            value={domain}
            onChange={(event) => setDomain(event.target.value as ProjectDomain)}
            options={domainOptions}
            error={errors.domain}
          />

          <Textarea
            id="edit-project-objective"
            name="business_objective"
            label="Business Objective"
            required
            rows={3}
            maxLength={PROJECT_OBJECTIVE_MAX_LENGTH}
            disabled={mutation.isPending}
            value={businessObjective}
            onChange={(event) => setBusinessObjective(event.target.value)}
            error={errors.business_objective}
          />

          <Textarea
            id="edit-project-description"
            name="description"
            label="Description"
            rows={2}
            maxLength={PROJECT_DESCRIPTION_MAX_LENGTH}
            disabled={mutation.isPending}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            error={errors.description}
          />

          {saveMessage ? (
            <div
              role={saveMessage.kind === "success" ? "status" : "alert"}
              className={`flex items-center gap-2 rounded-lg border p-3 text-xs ${
                saveMessage.kind === "success"
                  ? "border-[var(--color-status-success)]/40 bg-[var(--color-status-success)]/10 text-[var(--color-status-success-text)]"
                  : "border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/10 text-[var(--color-status-critical-text)]"
              }`}
            >
              {saveMessage.kind === "success" ? (
                <CheckCircle2 aria-hidden="true" className="h-4 w-4 shrink-0" />
              ) : (
                <AlertCircle aria-hidden="true" className="h-4 w-4 shrink-0" />
              )}
              <span>{saveMessage.text}</span>
            </div>
          ) : null}

          <div className="flex justify-end border-t border-[var(--color-border-subtle)] pt-3.5">
            <Button type="submit" variant="primary" size="md" disabled={mutation.isPending}>
              {mutation.isPending ? "Saving Changes..." : "Save Metadata"}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
