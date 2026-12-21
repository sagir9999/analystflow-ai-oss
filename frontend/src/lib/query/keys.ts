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
} as const;
