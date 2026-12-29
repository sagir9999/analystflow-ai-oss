"use client";

import { QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import { createAnalystFlowQueryClient } from "@/lib/query/query-client";
import type { CurrentUserResponse, HealthReadyStatus, WorkspaceRecord } from "@/types/api";

export type BackendAvailabilityKind =
  | "checking"
  | "foundation_ready"
  | "not_ready"
  | "unreachable";

export interface SessionWorkspaceContextValue {
  readonly availability: BackendAvailabilityKind;
  readonly healthReady: HealthReadyStatus | null;
  readonly healthError: ApiClientError | null;
  readonly me: CurrentUserResponse | null;
  readonly meLoading: boolean;
  readonly meError: ApiClientError | null;
  readonly workspace: WorkspaceRecord | null;
  readonly workspaceLoading: boolean;
  readonly workspaceError: ApiClientError | null;
  readonly hasActiveSessionAndWorkspace: boolean;
  readonly refreshAll: () => Promise<void>;
}

const DEFAULT_CONTEXT: SessionWorkspaceContextValue = {
  availability: "checking",
  healthReady: null,
  healthError: null,
  me: null,
  meLoading: false,
  meError: null,
  workspace: null,
  workspaceLoading: false,
  workspaceError: null,
  hasActiveSessionAndWorkspace: false,
  refreshAll: async () => {},
};

const SessionWorkspaceContext = createContext<SessionWorkspaceContextValue>(DEFAULT_CONTEXT);

export function useSessionWorkspace(): SessionWorkspaceContextValue {
  return useContext(SessionWorkspaceContext);
}

function SessionWorkspaceSynchronizer({ children }: { readonly children: ReactNode }) {
  const queryClient = useQueryClient();

  const healthQuery = useQuery({
    queryKey: queryKeys.health.ready(),
    queryFn: ({ signal }) => analystFlowApi.getHealthReady(signal),
  });

  const meQuery = useQuery({
    queryKey: queryKeys.identity.me(),
    queryFn: ({ signal }) => analystFlowApi.getMe(signal),
  });

  const meData = meQuery.isError ? null : (meQuery.data ?? null);
  const userId = meData?.status === "active" ? meData.user_id : null;

  const workspacesQuery = useQuery({
    queryKey: queryKeys.workspaces.list(userId),
    queryFn: ({ signal }) => analystFlowApi.listWorkspaces({ limit: 10, signal }),
    enabled: userId !== null,
  });

  const activeWorkspace: WorkspaceRecord | null = useMemo(() => {
    if (userId === null || workspacesQuery.isError) return null;
    const items = workspacesQuery.data?.items ?? [];
    if (items.length === 0) return null;
    return items.find((ws) => ws.status === "active") ?? items[0] ?? null;
  }, [userId, workspacesQuery.isError, workspacesQuery.data]);

  // Clear stale project & workspace caches whenever identity or workspace scope changes or fails.
  const scopeKey =
    userId && activeWorkspace ? `${userId}:${activeWorkspace.id}:${activeWorkspace.status}` : null;
  const prevScopeRef = useRef<string | null>(scopeKey);

  useEffect(() => {
    if (prevScopeRef.current !== scopeKey) {
      const previous = prevScopeRef.current;
      prevScopeRef.current = scopeKey;
      if (previous !== null) {
        void queryClient.cancelQueries({ queryKey: queryKeys.projects.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.datasets.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.datasetVersions.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.jobs.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.workflows.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.transformations.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.approvalRequests.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.analyticalTools.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.analyticalPlans.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.planVersions.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.toolExecutions.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.analyticalResults.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.validationReports.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.conversations.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.budgets.all });
        void queryClient.cancelQueries({ queryKey: queryKeys.usage.all });
        queryClient.removeQueries({ queryKey: queryKeys.projects.all });
        queryClient.removeQueries({ queryKey: queryKeys.datasets.all });
        queryClient.removeQueries({ queryKey: queryKeys.datasetVersions.all });
        queryClient.removeQueries({ queryKey: queryKeys.jobs.all });
        queryClient.removeQueries({ queryKey: queryKeys.workflows.all });
        queryClient.removeQueries({ queryKey: queryKeys.transformations.all });
        queryClient.removeQueries({ queryKey: queryKeys.approvalRequests.all });
        queryClient.removeQueries({ queryKey: queryKeys.analyticalTools.all });
        queryClient.removeQueries({ queryKey: queryKeys.analyticalPlans.all });
        queryClient.removeQueries({ queryKey: queryKeys.planVersions.all });
        queryClient.removeQueries({ queryKey: queryKeys.toolExecutions.all });
        queryClient.removeQueries({ queryKey: queryKeys.analyticalResults.all });
        queryClient.removeQueries({ queryKey: queryKeys.validationReports.all });
        queryClient.removeQueries({ queryKey: queryKeys.conversations.all });
        queryClient.removeQueries({ queryKey: queryKeys.budgets.all });
        queryClient.removeQueries({ queryKey: queryKeys.usage.all });
        if (userId === null) {
          void queryClient.cancelQueries({ queryKey: queryKeys.workspaces.all });
          queryClient.removeQueries({ queryKey: queryKeys.workspaces.all });
        }
      }
    }
  }, [scopeKey, userId, queryClient]);

  const availability: BackendAvailabilityKind = useMemo(() => {
    if (healthQuery.isPending) return "checking";
    if (healthQuery.isError) return "unreachable";
    if (healthQuery.data?.payload.foundation_ready) return "foundation_ready";
    return "not_ready";
  }, [healthQuery.isPending, healthQuery.isError, healthQuery.data]);

  const refreshAll = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.health.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.identity.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.workspaces.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projects.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.workflows.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.transformations.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.approvalRequests.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.conversations.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.usage.all }),
    ]);
  }, [queryClient]);

  const value: SessionWorkspaceContextValue = useMemo(
    () => ({
      availability,
      healthReady: healthQuery.data ?? null,
      healthError: healthQuery.error instanceof ApiClientError ? healthQuery.error : null,
      me: meData,
      meLoading: meQuery.isPending,
      meError: meQuery.error instanceof ApiClientError ? meQuery.error : null,
      workspace: activeWorkspace,
      workspaceLoading: userId !== null && workspacesQuery.isPending,
      workspaceError:
        workspacesQuery.error instanceof ApiClientError ? workspacesQuery.error : null,
      hasActiveSessionAndWorkspace:
        meData?.status === "active" && activeWorkspace?.status === "active",
      refreshAll,
    }),
    [
      availability,
      healthQuery.data,
      healthQuery.error,
      meData,
      meQuery.isPending,
      meQuery.error,
      activeWorkspace,
      userId,
      workspacesQuery.isPending,
      workspacesQuery.error,
      refreshAll,
    ],
  );

  return (
    <SessionWorkspaceContext.Provider value={value}>{children}</SessionWorkspaceContext.Provider>
  );
}

export function AppProviders({
  children,
  useLiveSession = true,
}: {
  readonly children: ReactNode;
  readonly useLiveSession?: boolean;
}) {
  const [queryClient] = useState(() => createAnalystFlowQueryClient());

  return (
    <QueryClientProvider client={queryClient}>
      {useLiveSession ? (
        <SessionWorkspaceSynchronizer>{children}</SessionWorkspaceSynchronizer>
      ) : (
        children
      )}
    </QueryClientProvider>
  );
}
