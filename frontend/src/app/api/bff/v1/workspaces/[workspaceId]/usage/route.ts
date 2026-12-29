import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  resolveSafeRequestId,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

const PERIOD_KEY_RE = /^\d{4}-\d{2}$/;

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ workspaceId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { workspaceId } = await context.params;
  if (!isValidUuidParam(workspaceId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid workspace identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  const rawPeriodKey = request.nextUrl.searchParams.get("period_key");
  let queryString = "";
  if (rawPeriodKey !== null && rawPeriodKey.length > 0) {
    if (!PERIOD_KEY_RE.test(rawPeriodKey)) {
      return problemJsonResponse(422, {
        code: "VALIDATION_ERROR",
        detail: "Query parameter 'period_key' must use YYYY-MM format.",
        request_id: requestId,
        retryable: false,
      });
    }
    queryString = `?period_key=${encodeURIComponent(rawPeriodKey)}`;
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/usage${queryString}`,
    request,
    timeoutMs: 15_000,
  });
}
