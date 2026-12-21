import { QueryClient } from "@tanstack/react-query";
import { ApiClientError } from "@/lib/api/client";

const NON_RETRYABLE_HTTP_STATUSES = new Set([400, 401, 403, 404, 409, 413, 415, 422]);

export function shouldRetryQueryFailure(failureCount: number, error: unknown): boolean {
  if (failureCount >= 1) return false;
  if (!(error instanceof ApiClientError)) return false;
  if (error.kind === "aborted" || error.kind === "invalid_response") return false;
  if (error.status !== undefined && NON_RETRYABLE_HTTP_STATUSES.has(error.status)) {
    return false;
  }
  return error.retryable;
}

export function createAnalystFlowQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        gcTime: 5 * 60_000,
        refetchOnWindowFocus: false,
        refetchOnReconnect: true,
        retry: shouldRetryQueryFailure,
      },
      mutations: {
        // Never automatically retry consequential POST/PATCH mutations.
        retry: false,
      },
    },
  });
}
