import type { NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  resolveSafeRequestId,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

interface RouteContext {
  readonly params: Promise<{ workspaceId: string }>;
}

export async function GET(request: NextRequest, context: RouteContext) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { workspaceId } = await context.params;
  if (!isValidUuidParam(workspaceId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid workspace_id UUID identifier.",
      request_id: requestId,
      retryable: false,
    });
  }

  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/workspaces/${workspaceId}`,
    request,
  });
}
