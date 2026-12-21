"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, AlertTriangle, CheckCircle2, Info } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSessionWorkspace } from "@/components/providers/app-providers";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { SelectField, TextInput, Textarea } from "@/components/ui/field";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import {
  PROJECT_DESCRIPTION_MAX_LENGTH,
  PROJECT_DOMAINS,
  PROJECT_NAME_MAX_LENGTH,
  PROJECT_OBJECTIVE_MAX_LENGTH,
  type ProjectCreatePayload,
  type ProjectDomain,
} from "@/types/project";

interface FormErrors {
  name?: string;
  business_objective?: string;
  description?: string;
  domain?: string;
}

export interface ProjectCreateFormProps {
  /**
   * Optional controlled submission handler for pure unit tests.
   * When omitted, submits live via POST /api/bff/v1/projects without automatic retries.
   */
  readonly onSubmit?: (payload: ProjectCreatePayload) => void | Promise<void>;
}

const VALID_DOMAIN_VALUES = new Set<string>(PROJECT_DOMAINS.map((d) => d.value));

export function validateProjectCreateInput(values: {
  name: string;
  business_objective: string;
  description: string;
  domain: string;
}): { errors: FormErrors; payload: ProjectCreatePayload | null } {
  const errors: FormErrors = {};
  const trimmedName = values.name.trim();
  const trimmedObjective = values.business_objective.trim();
  const trimmedDescription = values.description.trim();

  if (!trimmedName) {
    errors.name = "Project name is required and cannot be blank whitespace.";
  } else if (trimmedName.length > PROJECT_NAME_MAX_LENGTH) {
    errors.name = `Project name must be at most ${PROJECT_NAME_MAX_LENGTH} characters.`;
  }

  if (!trimmedObjective) {
    errors.business_objective = "Business objective is required and cannot be blank whitespace.";
  } else if (trimmedObjective.length > PROJECT_OBJECTIVE_MAX_LENGTH) {
    errors.business_objective = `Business objective must be at most ${PROJECT_OBJECTIVE_MAX_LENGTH} characters.`;
  }

  if (trimmedDescription.length > PROJECT_DESCRIPTION_MAX_LENGTH) {
    errors.description = `Description must be at most ${PROJECT_DESCRIPTION_MAX_LENGTH} characters.`;
  }

  if (!VALID_DOMAIN_VALUES.has(values.domain)) {
    errors.domain = "Select a supported analytical business domain.";
  }

  if (Object.keys(errors).length > 0) {
    return { errors, payload: null };
  }

  return {
    errors: {},
    payload: {
      name: trimmedName,
      business_objective: trimmedObjective,
      description: trimmedDescription.length > 0 ? trimmedDescription : null,
      domain: values.domain as ProjectDomain,
    },
  };
}

export function ProjectCreateForm({ onSubmit }: ProjectCreateFormProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { hasActiveSessionAndWorkspace, me, meError, workspaceError, workspace } =
    useSessionWorkspace();

  const currentScopeKey =
    me?.status === "active" && workspace?.status === "active"
      ? `${me.user_id}:${workspace.id}`
      : null;
  const latestScopeRef = useRef<string | null>(currentScopeKey);
  useEffect(() => {
    latestScopeRef.current = currentScopeKey;
  }, [currentScopeKey]);

  const [name, setName] = useState("");
  const [businessObjective, setBusinessObjective] = useState("");
  const [description, setDescription] = useState("");
  const [domain, setDomain] = useState<ProjectDomain>("general");
  const [errors, setErrors] = useState<FormErrors>({});
  const [statusMessage, setStatusMessage] = useState<{
    kind: "success" | "error" | "timeout";
    text: string;
  } | null>(null);

  const createMutation = useMutation({
    mutationFn: (payload: ProjectCreatePayload) => analystFlowApi.createProject(payload),
    retry: false,
  });

  const isCustomTestHandler = Boolean(onSubmit);
  const canAttemptLiveCreate = isCustomTestHandler || hasActiveSessionAndWorkspace;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (createMutation.isPending) return;

    const { errors: nextErrors, payload } = validateProjectCreateInput({
      name,
      business_objective: businessObjective,
      description,
      domain,
    });
    setErrors(nextErrors);
    setStatusMessage(null);

    if (!payload) {
      return;
    }

    if (onSubmit) {
      await onSubmit(payload);
      setStatusMessage({
        kind: "success",
        text: "Submitted via controlled test callback.",
      });
      return;
    }

    if (!hasActiveSessionAndWorkspace) {
      setStatusMessage({
        kind: "error",
        text:
          meError?.detail ??
          workspaceError?.detail ??
          "Active development identity and personal workspace are required before creating a project.",
      });
      return;
    }

    const submitScope = latestScopeRef.current;
    try {
      const created = await createMutation.mutateAsync(payload);
      if (latestScopeRef.current !== submitScope) {
        setStatusMessage({
          kind: "error",
          text: "Active identity or workspace changed before creation settled; discarded stale navigation.",
        });
        return;
      }
      await queryClient.invalidateQueries({ queryKey: queryKeys.projects.all });
      setStatusMessage({
        kind: "success",
        text: `Project '${created.name}' persisted cleanly. Redirecting to workspace...`,
      });
      router.push(`/projects/${encodeURIComponent(created.id)}/analyst`);
    } catch (error) {
      if (
        error instanceof ApiClientError &&
        (error.kind === "timeout" || error.kind === "network")
      ) {
        if (latestScopeRef.current !== submitScope) return;
        let reconciled = false;
        try {
          await queryClient.fetchQuery({
            queryKey: queryKeys.projects.list(me?.user_id ?? null, workspace?.id ?? null, null, 20),
            queryFn: ({ signal }) => analystFlowApi.listProjects({ limit: 20, signal }),
            staleTime: 0,
            retry: false,
          });
          reconciled = true;
        } catch {
          reconciled = false;
        }
        setStatusMessage({
          kind: "timeout",
          text: reconciled
            ? "Request timed out or lost connection after submission. Outcome is uncertain because POST /api/v1/projects does not use persistent idempotency keys. Projects list was refreshed—inspect Projects before creating again."
            : "Request timed out or lost connection after submission (outcome is uncertain because POST /api/v1/projects does not use persistent idempotency keys), and refreshing the Projects list failed. Check backend availability and inspect Projects manually before creating again.",
        });
        return;
      }
      const message =
        error instanceof ApiClientError
          ? `${error.detail}${error.requestId ? ` (Request ID: ${error.requestId})` : ""}`
          : "Project creation request failed.";
      setStatusMessage({ kind: "error", text: message });
    }
  };

  const domainOptions = PROJECT_DOMAINS.map((item) => ({
    value: item.value,
    label: item.label,
  }));

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
            Project Definition Schema
          </h2>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Persists via same-origin BFF to{" "}
            <code className="text-[var(--color-text-primary)]">POST /api/v1/projects</code> with
            server-derived workspace ownership.
          </p>
        </div>
        <StatusLabel
          tone={canAttemptLiveCreate ? "info" : "warning"}
          label={
            isCustomTestHandler
              ? "Test Handler"
              : hasActiveSessionAndWorkspace
                ? `Target: ${workspace?.name ?? "Personal Workspace"}`
                : "Workspace Unavailable"
          }
        />
      </CardHeader>

      <CardContent className="space-y-5">
        {!canAttemptLiveCreate ? (
          <div
            role="note"
            className="flex items-start gap-3 rounded-lg border border-[var(--color-status-warning)]/40 bg-[var(--color-status-warning)]/10 p-3.5 text-xs text-[var(--color-text-secondary)]"
          >
            <AlertTriangle
              aria-hidden="true"
              className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-status-warning-text)]"
            />
            <div>
              <p className="font-semibold text-[var(--color-status-warning-text)]">
                Protected Creation Blocked
              </p>
              <p className="mt-1">
                {meError?.detail ??
                  workspaceError?.detail ??
                  "Ensure the local backend is running, migrated, and provisioned with an active development user and personal workspace."}
              </p>
            </div>
          </div>
        ) : null}

        <form onSubmit={handleSubmit} noValidate className="space-y-5">
          <TextInput
            id="project-name"
            name="name"
            label="Project Name"
            required
            maxLength={PROJECT_NAME_MAX_LENGTH}
            disabled={createMutation.isPending}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g., Q4 Regional Margin Diagnostic"
            hint={`Required (1–${PROJECT_NAME_MAX_LENGTH} characters). Whitespace is trimmed.`}
            error={errors.name}
          />

          <SelectField
            id="project-domain"
            name="domain"
            label="Business Domain"
            required
            disabled={createMutation.isPending}
            value={domain}
            onChange={(event) => setDomain(event.target.value as ProjectDomain)}
            options={domainOptions}
            hint="Matches allowlisted backend ProjectDomain classification values."
            error={errors.domain}
          />

          <Textarea
            id="project-objective"
            name="business_objective"
            label="Business Objective"
            required
            rows={4}
            maxLength={PROJECT_OBJECTIVE_MAX_LENGTH}
            disabled={createMutation.isPending}
            value={businessObjective}
            onChange={(event) => setBusinessObjective(event.target.value)}
            placeholder="State the analytical questions, KPI focus, and operational decision context."
            hint={`Required (1–${PROJECT_OBJECTIVE_MAX_LENGTH} characters).`}
            error={errors.business_objective}
          />

          <Textarea
            id="project-description"
            name="description"
            label="Description"
            rows={3}
            maxLength={PROJECT_DESCRIPTION_MAX_LENGTH}
            disabled={createMutation.isPending}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Optional scope boundaries, dataset context, or stakeholder notes."
            hint={`Optional (up to ${PROJECT_DESCRIPTION_MAX_LENGTH} characters).`}
            error={errors.description}
          />

          {statusMessage ? (
            <div
              role={statusMessage.kind === "success" ? "status" : "alert"}
              aria-live="polite"
              className={`flex items-start gap-2.5 rounded-lg border p-3 text-xs ${
                statusMessage.kind === "success"
                  ? "border-[var(--color-status-success)]/40 bg-[var(--color-status-success)]/10 text-[var(--color-text-primary)]"
                  : statusMessage.kind === "timeout"
                    ? "border-[var(--color-status-warning)]/45 bg-[var(--color-status-warning)]/10 text-[var(--color-text-primary)]"
                    : "border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/10 text-[var(--color-status-critical-text)]"
              }`}
            >
              {statusMessage.kind === "success" ? (
                <CheckCircle2
                  aria-hidden="true"
                  className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-status-success-text)]"
                />
              ) : statusMessage.kind === "timeout" ? (
                <Info
                  aria-hidden="true"
                  className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-status-warning-text)]"
                />
              ) : (
                <AlertCircle
                  aria-hidden="true"
                  className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-status-critical-text)]"
                />
              )}
              <div className="space-y-1.5">
                <p>{statusMessage.text}</p>
                {statusMessage.kind === "timeout" ? (
                  <Link
                    href="/projects"
                    className="inline-block font-medium text-[#C7D2FE] underline"
                  >
                    Open Projects to verify creation
                  </Link>
                ) : null}
              </div>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--color-border-subtle)] pt-4">
            <Link href="/projects" className={buttonClasses("secondary", "md")}>
              Back to Projects
            </Link>

            <Button
              type="submit"
              variant="primary"
              size="md"
              disabled={!canAttemptLiveCreate || createMutation.isPending}
            >
              {createMutation.isPending ? "Creating Project..." : "Create Project"}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
