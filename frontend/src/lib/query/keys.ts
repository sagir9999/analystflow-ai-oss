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
} as const;
