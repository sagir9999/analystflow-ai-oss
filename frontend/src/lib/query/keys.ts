/**
 * Scoped TanStack Query keys ensuring user and workspace identity boundaries in client cache.
 */

export const queryKeys = {
  health: {
    all: ["health"] as const,
    live: () => ["health", "live"] as const,
    ready: () => ["health", "ready"] as const,
  },
  identity: {
    all: ["identity"] as const,
    me: () => ["identity", "me"] as const,
  },
  workspaces: {
    all: ["workspaces"] as const,
    list: (userId: string | null) => ["workspaces", "list", { userId }] as const,
    detail: (userId: string | null, workspaceId: string) =>
      ["workspaces", "detail", { userId, workspaceId }] as const,
  },
  projects: {
    all: ["projects"] as const,
    list: (
      userId: string | null,
      workspaceId: string | null,
      cursor: string | null,
      limit: number,
    ) => ["projects", "list", { userId, workspaceId, cursor, limit }] as const,
    detail: (userId: string | null, workspaceId: string | null, projectId: string) =>
      ["projects", "detail", { userId, workspaceId, projectId }] as const,
  },
  datasets: {
    all: ["datasets"] as const,
    list: (
      userId: string | null,
      workspaceId: string | null,
      projectId: string,
      cursor: string | null,
      limit: number,
    ) => ["datasets", "list", { userId, workspaceId, projectId, cursor, limit }] as const,
    detail: (userId: string | null, workspaceId: string | null, datasetId: string) =>
      ["datasets", "detail", { userId, workspaceId, datasetId }] as const,
    worksheets: (userId: string | null, workspaceId: string | null, datasetId: string) =>
      ["datasets", "worksheets", { userId, workspaceId, datasetId }] as const,
    versions: (userId: string | null, workspaceId: string | null, datasetId: string) =>
      ["datasets", "versions", { userId, workspaceId, datasetId }] as const,
  },
  datasetVersions: {
    all: ["dataset-versions"] as const,
    detail: (userId: string | null, workspaceId: string | null, versionId: string) =>
      ["dataset-versions", "detail", { userId, workspaceId, versionId }] as const,
    preview: (
      userId: string | null,
      workspaceId: string | null,
      versionId: string,
      cursor: string | null,
      limit: number,
    ) => ["dataset-versions", "preview", { userId, workspaceId, versionId, cursor, limit }] as const,
    schema: (userId: string | null, workspaceId: string | null, versionId: string) =>
      ["dataset-versions", "schema", { userId, workspaceId, versionId }] as const,
    profile: (userId: string | null, workspaceId: string | null, versionId: string) =>
      ["dataset-versions", "profile", { userId, workspaceId, versionId }] as const,
    quality: (userId: string | null, workspaceId: string | null, versionId: string) =>
      ["dataset-versions", "quality", { userId, workspaceId, versionId }] as const,
  },
  jobs: {
    all: ["jobs"] as const,
    detail: (userId: string | null, workspaceId: string | null, jobId: string) =>
      ["jobs", "detail", { userId, workspaceId, jobId }] as const,
    attempts: (userId: string | null, workspaceId: string | null, jobId: string) =>
      ["jobs", "attempts", { userId, workspaceId, jobId }] as const,
  },
  workflows: {
    all: ["workflows"] as const,
    list: (
      userId: string | null,
      workspaceId: string | null,
      projectId: string,
      cursor: string | null,
      limit: number,
    ) => ["workflows", "list", { userId, workspaceId, projectId, cursor, limit }] as const,
    detail: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "detail", { userId, workspaceId, workflowId }] as const,
    transformations: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "transformations", { userId, workspaceId, workflowId }] as const,
    executions: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "executions", { userId, workspaceId, workflowId }] as const,
    results: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "results", { userId, workspaceId, workflowId }] as const,
    validationReports: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "validation-reports", { userId, workspaceId, workflowId }] as const,
    steps: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "steps", { userId, workspaceId, workflowId }] as const,
    events: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "events", { userId, workspaceId, workflowId }] as const,
    progress: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "progress", { userId, workspaceId, workflowId }] as const,
    jobs: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "jobs", { userId, workspaceId, workflowId }] as const,
    usage: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["workflows", "usage", { userId, workspaceId, workflowId }] as const,
  },
  analyticalTools: {
    all: ["analytical-tools"] as const,
    list: (userId: string | null, workspaceId: string | null) =>
      ["analytical-tools", "list", { userId, workspaceId }] as const,
    detail: (userId: string | null, workspaceId: string | null, toolId: string) =>
      ["analytical-tools", "detail", { userId, workspaceId, toolId }] as const,
    schema: (userId: string | null, workspaceId: string | null, toolId: string) =>
      ["analytical-tools", "schema", { userId, workspaceId, toolId }] as const,
  },
  analyticalPlans: {
    all: ["analytical-plans"] as const,
    list: (userId: string | null, workspaceId: string | null, projectId: string) =>
      ["analytical-plans", "list", { userId, workspaceId, projectId }] as const,
    detail: (userId: string | null, workspaceId: string | null, planId: string) =>
      ["analytical-plans", "detail", { userId, workspaceId, planId }] as const,
    versions: (userId: string | null, workspaceId: string | null, planId: string) =>
      ["analytical-plans", "versions", { userId, workspaceId, planId }] as const,
  },
  planVersions: {
    all: ["plan-versions"] as const,
    detail: (userId: string | null, workspaceId: string | null, planVersionId: string) =>
      ["plan-versions", "detail", { userId, workspaceId, planVersionId }] as const,
    steps: (userId: string | null, workspaceId: string | null, planVersionId: string) =>
      ["plan-versions", "steps", { userId, workspaceId, planVersionId }] as const,
  },
  toolExecutions: {
    all: ["tool-executions"] as const,
    detail: (userId: string | null, workspaceId: string | null, executionId: string) =>
      ["tool-executions", "detail", { userId, workspaceId, executionId }] as const,
  },
  analyticalResults: {
    all: ["analytical-results"] as const,
    detail: (userId: string | null, workspaceId: string | null, resultId: string) =>
      ["analytical-results", "detail", { userId, workspaceId, resultId }] as const,
    methodology: (userId: string | null, workspaceId: string | null, resultId: string) =>
      ["analytical-results", "methodology", { userId, workspaceId, resultId }] as const,
  },
  validationReports: {
    all: ["validation-reports"] as const,
    detail: (userId: string | null, workspaceId: string | null, reportId: string) =>
      ["validation-reports", "detail", { userId, workspaceId, reportId }] as const,
    checks: (userId: string | null, workspaceId: string | null, reportId: string) =>
      ["validation-reports", "checks", { userId, workspaceId, reportId }] as const,
  },
  transformations: {
    all: ["transformations"] as const,
    detail: (userId: string | null, workspaceId: string | null, proposalId: string) =>
      ["transformations", "detail", { userId, workspaceId, proposalId }] as const,
    preview: (userId: string | null, workspaceId: string | null, proposalId: string) =>
      ["transformations", "preview", { userId, workspaceId, proposalId }] as const,
    result: (userId: string | null, workspaceId: string | null, proposalId: string) =>
      ["transformations", "result", { userId, workspaceId, proposalId }] as const,
  },
  approvalRequests: {
    all: ["approval-requests"] as const,
    list: (userId: string | null, workspaceId: string | null) =>
      ["approval-requests", "list", { userId, workspaceId }] as const,
    detail: (userId: string | null, workspaceId: string | null, requestId: string) =>
      ["approval-requests", "detail", { userId, workspaceId, requestId }] as const,
    decisions: (userId: string | null, workspaceId: string | null, requestId: string) =>
      ["approval-requests", "decisions", { userId, workspaceId, requestId }] as const,
    invalidations: (userId: string | null, workspaceId: string | null, requestId: string) =>
      ["approval-requests", "invalidations", { userId, workspaceId, requestId }] as const,
  },
  conversations: {
    all: ["conversations"] as const,
    list: (
      userId: string | null,
      workspaceId: string | null,
      projectId: string,
      cursor: string | null,
      limit: number,
    ) => ["conversations", "list", { userId, workspaceId, projectId, cursor, limit }] as const,
    detail: (userId: string | null, workspaceId: string | null, conversationId: string) =>
      ["conversations", "detail", { userId, workspaceId, conversationId }] as const,
    messages: (userId: string | null, workspaceId: string | null, conversationId: string) =>
      ["conversations", "messages", { userId, workspaceId, conversationId }] as const,
  },
  budgets: {
    all: ["budgets"] as const,
    list: (userId: string | null, workspaceId: string | null, limit: number) =>
      ["budgets", "list", { userId, workspaceId, limit }] as const,
  },
  usage: {
    all: ["usage"] as const,
    workspace: (
      userId: string | null,
      workspaceId: string | null,
      periodKey: string | null,
    ) => ["usage", "workspace", { userId, workspaceId, periodKey }] as const,
    project: (userId: string | null, workspaceId: string | null, projectId: string) =>
      ["usage", "project", { userId, workspaceId, projectId }] as const,
    workflow: (userId: string | null, workspaceId: string | null, workflowId: string) =>
      ["usage", "workflow", { userId, workspaceId, workflowId }] as const,
  },
} as const;
