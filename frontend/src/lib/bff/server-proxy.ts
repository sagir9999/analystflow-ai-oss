/**
 * Controlled Next.js server-side Backend for Frontend (BFF) boundary utilities.
 *
 * Security invariants:
 * - No unrestricted proxy targets: resolves backend URL strictly to a validated loopback HTTP origin.
 * - No untrusted header forwarding: strips inbound cookies, Authorization, Host, X-User-ID, X-Workspace-ID, X-Role, X-Forwarded-*.
 * - Validates Origin/Referer/Sec-Fetch-Site and application/json on mutations at the BFF layer.
 * - Never follows redirects automatically (`redirect: "manual"`).
 * - Disables response caching (`Cache-Control: no-store`).
 */

import { NextResponse, type NextRequest } from "next/server";
import type { ProblemDetails } from "@/types/api";

export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const VALID_REQUEST_ID_RE = /^[A-Za-z0-9._-]{1,64}$/;
const VALID_IDEMPOTENCY_KEY_RE = /^[\x21-\x7E]{1,128}$/;
const VALID_CURSOR_RE = /^[A-Za-z0-9_=+\-/]{1,512}$/;
const LOOPBACK_HOSTNAMES = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);
const DEFAULT_BACKEND_ORIGIN = "http://127.0.0.1:8000";
const DEFAULT_ALLOWED_FRONTEND_ORIGINS = new Set([
  "http://127.0.0.1:3000",
  "http://localhost:3000",
]);
const MAX_JSON_BODY_BYTES = 64 * 1024;
const MAX_UPLOAD_BODY_BYTES = (25 * 1024 * 1024) + (1024 * 1024);
const MAX_UPSTREAM_RESPONSE_BYTES = 1024 * 1024;
const UPSTREAM_TIMEOUT_MS = 8000;
const MULTIPART_UPSTREAM_TIMEOUT_MS = 60_000;
const DEFAULT_ALLOWED_BACKEND_PORTS = new Set(["8000"]);

function resolveAllowedBackendPorts(): Set<string> {
  const raw = process.env.BACKEND_ALLOWED_PORTS?.trim();
  if (!raw) return DEFAULT_ALLOWED_BACKEND_PORTS;
  return new Set(
    raw
      .split(",")
      .map((item) => item.trim())
      .filter((item) => /^\d{1,5}$/.test(item)),
  );
}

export function resolveValidatedBackendOrigin(): string {
  const candidates = [
    process.env.BACKEND_API_BASE_URL?.trim(),
    process.env.NEXT_PUBLIC_API_BASE_URL?.trim(),
    DEFAULT_BACKEND_ORIGIN,
  ];
  const allowedPorts = resolveAllowedBackendPorts();

  for (const candidate of candidates) {
    if (!candidate) continue;
    const parsed = new URL(candidate);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      throw new Error("Configured backend API URL must use HTTP(S).");
    }
    if (!LOOPBACK_HOSTNAMES.has(parsed.hostname.toLowerCase())) {
      throw new Error(
        `Refusing non-loopback BFF backend target '${parsed.hostname}' in development mode.`,
      );
    }
    if (parsed.username || parsed.password) {
      throw new Error("Configured backend URL must not include embedded credentials.");
    }
    if ((parsed.pathname && parsed.pathname !== "/") || parsed.search || parsed.hash) {
      throw new Error("Configured backend URL must contain only scheme, host, and port.");
    }
    const effectivePort = parsed.port || (parsed.protocol === "https:" ? "443" : "80");
    if (!allowedPorts.has(effectivePort)) {
      throw new Error(`Configured backend port '${effectivePort}' is not in the approved allowlist.`);
    }
    return parsed.origin;
  }
  return DEFAULT_BACKEND_ORIGIN;
}

async function readStreamWithByteLimit(
  stream: ReadableStream<Uint8Array>,
  maxBytes: number,
): Promise<{ exceeded: false; text: string } | { exceeded: true }> {
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let totalBytes = 0;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value) {
        totalBytes += value.byteLength;
        if (totalBytes > maxBytes) {
          await reader.cancel().catch(() => {});
          return { exceeded: true };
        }
        chunks.push(value);
      }
    }
  } finally {
    reader.releaseLock();
  }

  const combined = new Uint8Array(totalBytes);
  let offset = 0;
  for (const chunk of chunks) {
    combined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { exceeded: false, text: new TextDecoder("utf-8").decode(combined) };
}

function resolveAllowedFrontendOrigins(): Set<string> {
  const raw = process.env.ANALYSTFLOW_ALLOWED_ORIGIN?.trim();
  if (!raw) return DEFAULT_ALLOWED_FRONTEND_ORIGINS;
  return new Set(
    raw
      .split(",")
      .map((item) => item.trim().replace(/\/+$/, "").toLowerCase())
      .filter(Boolean),
  );
}

function extractNormalizedOrigin(rawUrl: string): string | null {
  const cleaned = rawUrl.trim().replace(/\/+$/, "");
  if (!cleaned || cleaned.toLowerCase() === "null") return null;
  try {
    const parsed = new URL(cleaned);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    return parsed.origin.toLowerCase();
  } catch {
    return null;
  }
}

export function resolveSafeRequestId(inbound: string | null): string {
  if (inbound) {
    const trimmed = inbound.trim();
    if (VALID_REQUEST_ID_RE.test(trimmed)) return trimmed;
  }
  return crypto.randomUUID();
}

export function problemJsonResponse(
  status: number,
  problem: ProblemDetails,
): NextResponse<ProblemDetails> {
  const res = NextResponse.json(problem, { status });
  res.headers.set("Cache-Control", "no-store, max-age=0");
  res.headers.set("Pragma", "no-cache");
  res.headers.set("X-Content-Type-Options", "nosniff");
  if (problem.request_id) {
    res.headers.set("X-Request-ID", problem.request_id);
  }
  return res;
}

export function isValidUuidParam(value: string): boolean {
  return UUID_RE.test(value);
}

export function validatePaginationParams(
  searchParams: URLSearchParams,
  maxLimit = 100,
):
  | { ok: true; queryString: string }
  | { ok: false; error: NextResponse<ProblemDetails> } {
  const out = new URLSearchParams();

  const rawLimit = searchParams.get("limit");
  if (rawLimit !== null) {
    if (!/^\d+$/.test(rawLimit)) {
      return {
        ok: false,
        error: problemJsonResponse(422, {
          code: "VALIDATION_ERROR",
          detail: `Query parameter 'limit' must be an integer between 1 and ${maxLimit}.`,
          request_id: null,
          retryable: false,
        }),
      };
    }
    const parsedLimit = Number.parseInt(rawLimit, 10);
    if (parsedLimit < 1 || parsedLimit > maxLimit) {
      return {
        ok: false,
        error: problemJsonResponse(422, {
          code: "VALIDATION_ERROR",
          detail: `Query parameter 'limit' must be between 1 and ${maxLimit}.`,
          request_id: null,
          retryable: false,
        }),
      };
    }
    out.set("limit", String(parsedLimit));
  }

  const rawCursor = searchParams.get("cursor");
  if (rawCursor !== null && rawCursor.length > 0) {
    if (!VALID_CURSOR_RE.test(rawCursor)) {
      return {
        ok: false,
        error: problemJsonResponse(422, {
          code: "VALIDATION_ERROR",
          detail: "Query parameter 'cursor' has an invalid format.",
          request_id: null,
          retryable: false,
        }),
      };
    }
    out.set("cursor", rawCursor);
  }

  const encoded = out.toString();
  return { ok: true, queryString: encoded ? `?${encoded}` : "" };
}

export function validateBffMutationRequest(
  request: NextRequest,
  requestId: string,
  options?: { readonly requireJsonContentType?: boolean },
): { ok: true; forwardedOrigin: string | null } | { ok: false; response: NextResponse<ProblemDetails> } {
  const requireJsonContentType = options?.requireJsonContentType ?? true;
  const secFetchSite = (request.headers.get("sec-fetch-site") ?? "").trim().toLowerCase();
  if (secFetchSite === "cross-site") {
    return {
      ok: false,
      response: problemJsonResponse(403, {
        code: "CROSS_SITE_REQUEST_BLOCKED",
        detail: "Cross-site state-changing requests are forbidden.",
        request_id: requestId,
        retryable: false,
      }),
    };
  }

  const allowedOrigins = resolveAllowedFrontendOrigins();
  const originHeader = request.headers.get("origin");
  let resolvedOrigin: string | null = null;

  if (originHeader !== null) {
    const parsed = extractNormalizedOrigin(originHeader);
    if (!parsed || !allowedOrigins.has(parsed)) {
      return {
        ok: false,
        response: problemJsonResponse(403, {
          code: "ORIGIN_NOT_ALLOWED",
          detail: "Origin is not permitted for state-changing BFF requests.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
    resolvedOrigin = parsed;
  } else {
    const refererHeader = request.headers.get("referer");
    if (refererHeader !== null) {
      const parsedRef = extractNormalizedOrigin(refererHeader);
      if (!parsedRef || !allowedOrigins.has(parsedRef)) {
        return {
          ok: false,
          response: problemJsonResponse(403, {
            code: "ORIGIN_NOT_ALLOWED",
            detail: "Referer origin is not permitted for state-changing BFF requests.",
            request_id: requestId,
            retryable: false,
          }),
        };
      }
      resolvedOrigin = parsedRef;
    }
  }

  if (requireJsonContentType) {
    const rawContentType = request.headers.get("content-type") ?? "";
    const mediaType = rawContentType.split(";", 1)[0]?.trim().toLowerCase() ?? "";
    if (mediaType !== "application/json") {
      return {
        ok: false,
        response: problemJsonResponse(415, {
          code: "UNSUPPORTED_MEDIA_TYPE",
          detail: "State-changing BFF requests must use 'application/json'.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
  }

  return { ok: true, forwardedOrigin: resolvedOrigin };
}

export interface ForwardOptions {
  readonly method: "GET" | "POST" | "PATCH" | "DELETE";
  readonly upstreamPath: string;
  readonly request: NextRequest;
  readonly bodyText?: string;
  readonly timeoutMs?: number;
  readonly maxResponseBytes?: number;
  readonly forwardIdempotencyKey?: boolean;
  readonly optionalIdempotencyKey?: boolean;
}

export async function forwardJsonToBackend({
  method,
  upstreamPath,
  request,
  bodyText,
  timeoutMs = UPSTREAM_TIMEOUT_MS,
  maxResponseBytes = MAX_UPSTREAM_RESPONSE_BYTES,
  forwardIdempotencyKey = false,
  optionalIdempotencyKey = false,
}: ForwardOptions): Promise<NextResponse> {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));

  if (
    upstreamPath.includes("..") ||
    upstreamPath.includes("%2e") ||
    upstreamPath.includes("%2E") ||
    !upstreamPath.startsWith("/")
  ) {
    return problemJsonResponse(400, {
      code: "INVALID_ROUTE_PATH",
      detail: "Invalid backend path.",
      request_id: requestId,
      retryable: false,
    });
  }

  // Never strip an unexpected Authorization header into a valid local dev identity:
  // reject unexpected Authorization headers on /api/bff/v1/* consistently with FastAPI.
  if (upstreamPath.startsWith("/api/v1/") && request.headers.get("authorization") !== null) {
    return problemJsonResponse(401, {
      code: "UNAUTHORIZED",
      detail: "Bearer or custom Authorization credentials are unsupported in local development mode.",
      request_id: requestId,
      retryable: false,
    });
  }

  let forwardedOrigin: string | null = null;
  if (method !== "GET") {
    const guard = validateBffMutationRequest(request, requestId, {
      requireJsonContentType: method !== "DELETE" || bodyText !== undefined,
    });
    if (!guard.ok) return guard.response;
    forwardedOrigin = guard.forwardedOrigin;
  }

  if (bodyText !== undefined && new TextEncoder().encode(bodyText).byteLength > MAX_JSON_BODY_BYTES) {
    return problemJsonResponse(413, {
      code: "PAYLOAD_TOO_LARGE",
      detail: "JSON payload exceeds maximum allowed size.",
      request_id: requestId,
      retryable: false,
    });
  }

  let backendOrigin: string;
  try {
    backendOrigin = resolveValidatedBackendOrigin();
  } catch {
    return problemJsonResponse(500, {
      code: "BFF_CONFIGURATION_ERROR",
      detail: "Backend target configuration failed security validation.",
      request_id: requestId,
      retryable: false,
    });
  }

  const targetUrl = new URL(upstreamPath, backendOrigin);
  if (targetUrl.origin !== backendOrigin) {
    return problemJsonResponse(400, {
      code: "INVALID_ROUTE_PATH",
      detail: "Resolved upstream origin mismatch.",
      request_id: requestId,
      retryable: false,
    });
  }

  const outboundHeaders: Record<string, string> = {
    Accept: "application/json",
    "X-Request-ID": requestId,
  };
  if (method !== "GET") {
    if (bodyText !== undefined || method !== "DELETE") {
      outboundHeaders["Content-Type"] = "application/json";
    }
    if (forwardedOrigin) {
      outboundHeaders.Origin = forwardedOrigin;
    }
    if (forwardIdempotencyKey || optionalIdempotencyKey) {
      const rawKey = request.headers.get("idempotency-key");
      const trimmedKey = rawKey?.trim() ?? "";
      if (forwardIdempotencyKey && (!trimmedKey || !VALID_IDEMPOTENCY_KEY_RE.test(trimmedKey))) {
        return problemJsonResponse(422, {
          code: "VALIDATION_ERROR",
          detail: "Header 'Idempotency-Key' is required (1-128 printable ASCII characters).",
          request_id: requestId,
          retryable: false,
        });
      }
      if (optionalIdempotencyKey && rawKey !== null) {
        if (!trimmedKey || !VALID_IDEMPOTENCY_KEY_RE.test(trimmedKey)) {
          return problemJsonResponse(422, {
            code: "VALIDATION_ERROR",
            detail: "Header 'Idempotency-Key' must be 1-128 printable ASCII characters.",
            request_id: requestId,
            retryable: false,
          });
        }
        outboundHeaders["Idempotency-Key"] = trimmedKey;
      } else if (trimmedKey) {
        outboundHeaders["Idempotency-Key"] = trimmedKey;
      }
    }
  }

  try {
    const upstreamResponse = await fetch(targetUrl.toString(), {
      method,
      headers: outboundHeaders,
      body: bodyText,
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });

    if (upstreamResponse.status >= 300 && upstreamResponse.status < 400) {
      return problemJsonResponse(502, {
        code: "UPSTREAM_REDIRECT_BLOCKED",
        detail: "Unexpected backend redirect response was blocked.",
        request_id: requestId,
        retryable: false,
      });
    }

    const upstreamRequestId = resolveSafeRequestId(
      upstreamResponse.headers.get("x-request-id") ?? requestId,
    );
    const contentType = upstreamResponse.headers.get("content-type") ?? "";
    if (!contentType.toLowerCase().includes("application/json")) {
      return problemJsonResponse(502, {
        code: "UPSTREAM_INVALID_RESPONSE",
        detail: "Backend returned a non-JSON response.",
        request_id: upstreamRequestId,
        retryable: upstreamResponse.status >= 500,
      });
    }

    let parsedJson: unknown;
    if (upstreamResponse.body) {
      const limited = await readStreamWithByteLimit(
        upstreamResponse.body,
        maxResponseBytes,
      );
      if (limited.exceeded) {
        return problemJsonResponse(502, {
          code: "UPSTREAM_RESPONSE_TOO_LARGE",
          detail: "Backend response exceeded maximum allowed size.",
          request_id: upstreamRequestId,
          retryable: false,
        });
      }
      parsedJson = JSON.parse(limited.text);
    } else {
      parsedJson = await upstreamResponse.json();
    }
    const res = NextResponse.json(parsedJson, { status: upstreamResponse.status });
    res.headers.set("Cache-Control", "no-store, max-age=0");
    res.headers.set("Pragma", "no-cache");
    res.headers.set("X-Content-Type-Options", "nosniff");
    res.headers.set("X-Request-ID", upstreamRequestId);
    return res;
  } catch (error) {
    const isTimeout = error instanceof DOMException && error.name === "TimeoutError";
    return problemJsonResponse(isTimeout ? 504 : 503, {
      code: isTimeout ? "BACKEND_TIMEOUT" : "BACKEND_UNAVAILABLE",
      detail: isTimeout
        ? "Backend API request timed out."
        : "Backend API is unreachable on configured local loopback.",
      request_id: requestId,
      retryable: !isTimeout && method === "GET",
    });
  }
}

export async function readBoundedJsonBody(
  request: NextRequest,
  requestId: string,
): Promise<{ ok: true; bodyText: string } | { ok: false; response: NextResponse<ProblemDetails> }> {
  const rawLength = request.headers.get("content-length");
  if (rawLength !== null) {
    const parsed = Number.parseInt(rawLength, 10);
    if (Number.isFinite(parsed) && parsed > MAX_JSON_BODY_BYTES) {
      return {
        ok: false,
        response: problemJsonResponse(413, {
          code: "PAYLOAD_TOO_LARGE",
          detail: "JSON payload exceeds maximum allowed size.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
  }

  let text: string;
  if (request.body) {
    const streamed = await readStreamWithByteLimit(request.body, MAX_JSON_BODY_BYTES);
    if (streamed.exceeded) {
      return {
        ok: false,
        response: problemJsonResponse(413, {
          code: "PAYLOAD_TOO_LARGE",
          detail: "JSON payload exceeds maximum allowed size.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
    text = streamed.text;
  } else {
    text = await request.text();
    if (new TextEncoder().encode(text).byteLength > MAX_JSON_BODY_BYTES) {
      return {
        ok: false,
        response: problemJsonResponse(413, {
          code: "PAYLOAD_TOO_LARGE",
          detail: "JSON payload exceeds maximum allowed size.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
  }

  let parsedBody: unknown;
  try {
    parsedBody = JSON.parse(text);
  } catch {
    return {
      ok: false,
      response: problemJsonResponse(400, {
        code: "INVALID_JSON",
        detail: "Request body must be valid JSON.",
        request_id: requestId,
        retryable: false,
      }),
    };
  }

  if (typeof parsedBody !== "object" || parsedBody === null || Array.isArray(parsedBody)) {
    return {
      ok: false,
      response: problemJsonResponse(422, {
        code: "VALIDATION_ERROR",
        detail: "JSON request body must be an object.",
        request_id: requestId,
        retryable: false,
      }),
    };
  }

  return { ok: true, bodyText: JSON.stringify(parsedBody) };
}

/**
 * Read bounded raw UTF-8 JSON bytes WITHOUT parsing and reserializing.
 *
 * Preserves duplicate object keys, non-finite constants, and raw Unicode sequences
 * so the backend's RFC 8785 StrictCanonicalJsonMiddleware rejects bypass attempts.
 */
export async function readRawBoundedJsonBody(
  request: NextRequest,
  requestId: string,
): Promise<{ ok: true; bodyText: string } | { ok: false; response: NextResponse<ProblemDetails> }> {
  const rawLength = request.headers.get("content-length");
  if (rawLength !== null) {
    const parsed = Number.parseInt(rawLength, 10);
    if (Number.isFinite(parsed) && parsed > MAX_JSON_BODY_BYTES) {
      return {
        ok: false,
        response: problemJsonResponse(413, {
          code: "PAYLOAD_TOO_LARGE",
          detail: "JSON payload exceeds maximum allowed size.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
  }

  let bodyBytes: Uint8Array<ArrayBuffer>;
  if (request.body) {
    const streamed = await readBinaryStreamWithByteLimit(request.body, MAX_JSON_BODY_BYTES);
    if (streamed.exceeded) {
      return {
        ok: false,
        response: problemJsonResponse(413, {
          code: "PAYLOAD_TOO_LARGE",
          detail: "JSON payload exceeds maximum allowed size.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
    bodyBytes = streamed.body;
  } else {
    const raw = await request.arrayBuffer();
    if (raw.byteLength > MAX_JSON_BODY_BYTES) {
      return {
        ok: false,
        response: problemJsonResponse(413, {
          code: "PAYLOAD_TOO_LARGE",
          detail: "JSON payload exceeds maximum allowed size.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
    bodyBytes = new Uint8Array(raw);
  }

  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(bodyBytes);
  } catch {
    return {
      ok: false,
      response: problemJsonResponse(422, {
        code: "VALIDATION_ERROR",
        detail: "Request body is not valid strict UTF-8 JSON.",
        request_id: requestId,
        retryable: false,
      }),
    };
  }

  if (!text.trim()) {
    return {
      ok: false,
      response: problemJsonResponse(400, {
        code: "INVALID_JSON",
        detail: "Request body must not be empty.",
        request_id: requestId,
        retryable: false,
      }),
    };
  }

  return { ok: true, bodyText: text };
}

function validateBffOriginAndCsrf(
  request: NextRequest,
  requestId: string,
): { ok: true; forwardedOrigin: string | null } | { ok: false; response: NextResponse<ProblemDetails> } {
  const secFetchSite = (request.headers.get("sec-fetch-site") ?? "").trim().toLowerCase();
  if (secFetchSite === "cross-site") {
    return {
      ok: false,
      response: problemJsonResponse(403, {
        code: "CROSS_SITE_REQUEST_BLOCKED",
        detail: "Cross-site state-changing requests are forbidden.",
        request_id: requestId,
        retryable: false,
      }),
    };
  }

  const allowedOrigins = resolveAllowedFrontendOrigins();
  const originHeader = request.headers.get("origin");
  if (originHeader !== null) {
    const parsed = extractNormalizedOrigin(originHeader);
    if (!parsed || !allowedOrigins.has(parsed)) {
      return {
        ok: false,
        response: problemJsonResponse(403, {
          code: "ORIGIN_NOT_ALLOWED",
          detail: "Origin is not permitted for state-changing BFF requests.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
    return { ok: true, forwardedOrigin: parsed };
  }

  const refererHeader = request.headers.get("referer");
  if (refererHeader !== null) {
    const parsedRef = extractNormalizedOrigin(refererHeader);
    if (!parsedRef || !allowedOrigins.has(parsedRef)) {
      return {
        ok: false,
        response: problemJsonResponse(403, {
          code: "ORIGIN_NOT_ALLOWED",
          detail: "Referer origin is not permitted for state-changing BFF requests.",
          request_id: requestId,
          retryable: false,
        }),
      };
    }
    return { ok: true, forwardedOrigin: parsedRef };
  }

  return { ok: true, forwardedOrigin: null };
}

async function readBinaryStreamWithByteLimit(
  stream: ReadableStream<Uint8Array>,
  maxBytes: number,
): Promise<{ exceeded: false; body: Uint8Array<ArrayBuffer> } | { exceeded: true }> {
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let totalBytes = 0;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value) {
        totalBytes += value.byteLength;
        if (totalBytes > maxBytes) {
          await reader.cancel().catch(() => {});
          return { exceeded: true };
        }
        chunks.push(value);
      }
    }
  } finally {
    reader.releaseLock();
  }

  const combined = new Uint8Array(new ArrayBuffer(totalBytes));
  let offset = 0;
  for (const chunk of chunks) {
    combined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { exceeded: false, body: combined };
}

/**
 * Controlled multipart dataset upload proxy enforcing CSRF, loopback origin allowlist,
 * Authorization header rejection, media-type validation, and bounded 25 MiB + 1 MiB framing cap.
 */
export const TOOL_ID_RE = /^[a-z][a-z0-9_]*:[a-z][a-z0-9_]*$/;

export function isValidToolIdParam(value: string): boolean {
  return TOOL_ID_RE.test(value);
}

/**
 * Forward a bounded structured JSON attachment download without caching or unsafe headers.
 */
export async function forwardJsonDownloadToBackend({
  upstreamPath,
  request,
  filename,
  maxResponseBytes = 4 * 1024 * 1024,
  timeoutMs = 15_000,
}: {
  readonly upstreamPath: string;
  readonly request: NextRequest;
  readonly filename: string;
  readonly maxResponseBytes?: number;
  readonly timeoutMs?: number;
}): Promise<NextResponse> {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  if (
    upstreamPath.includes("..") ||
    upstreamPath.includes("%2e") ||
    upstreamPath.includes("%2E") ||
    !upstreamPath.startsWith("/api/v1/")
  ) {
    return problemJsonResponse(400, {
      code: "INVALID_ROUTE_PATH",
      detail: "Invalid backend path.",
      request_id: requestId,
      retryable: false,
    });
  }
  if (request.headers.get("authorization") !== null) {
    return problemJsonResponse(401, {
      code: "UNAUTHORIZED",
      detail: "Bearer or custom Authorization credentials are unsupported in local development mode.",
      request_id: requestId,
      retryable: false,
    });
  }
  let backendOrigin: string;
  try {
    backendOrigin = resolveValidatedBackendOrigin();
  } catch {
    return problemJsonResponse(500, {
      code: "BFF_CONFIGURATION_ERROR",
      detail: "Backend target configuration failed security validation.",
      request_id: requestId,
      retryable: false,
    });
  }
  const targetUrl = new URL(upstreamPath, backendOrigin);
  if (targetUrl.origin !== backendOrigin) {
    return problemJsonResponse(400, {
      code: "INVALID_ROUTE_PATH",
      detail: "Resolved upstream origin mismatch.",
      request_id: requestId,
      retryable: false,
    });
  }
  try {
    const upstreamResponse = await fetch(targetUrl.toString(), {
      method: "GET",
      headers: { Accept: "application/json", "X-Request-ID": requestId },
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (upstreamResponse.status >= 300 && upstreamResponse.status < 400) {
      return problemJsonResponse(502, {
        code: "UPSTREAM_REDIRECT_BLOCKED",
        detail: "Unexpected backend redirect response was blocked.",
        request_id: requestId,
        retryable: false,
      });
    }
    const upstreamRequestId = resolveSafeRequestId(
      upstreamResponse.headers.get("x-request-id") ?? requestId,
    );
    if (!upstreamResponse.body) {
      return problemJsonResponse(502, {
        code: "UPSTREAM_INVALID_RESPONSE",
        detail: "Backend returned an empty response.",
        request_id: upstreamRequestId,
        retryable: false,
      });
    }
    const limited = await readStreamWithByteLimit(upstreamResponse.body, maxResponseBytes);
    if (limited.exceeded) {
      return problemJsonResponse(502, {
        code: "UPSTREAM_RESPONSE_TOO_LARGE",
        detail: "Backend download exceeded maximum allowed size.",
        request_id: upstreamRequestId,
        retryable: false,
      });
    }
    if (!upstreamResponse.ok) {
      return new NextResponse(limited.text, {
        status: upstreamResponse.status,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store, max-age=0",
          Pragma: "no-cache",
          "X-Content-Type-Options": "nosniff",
          "X-Request-ID": upstreamRequestId,
        },
      });
    }
    const safeFilename = filename.replace(/[^A-Za-z0-9._-]/g, "_");
    return new NextResponse(limited.text, {
      status: 200,
      headers: {
        "Content-Type": "application/json",
        "Content-Disposition": `attachment; filename="${safeFilename}"`,
        "Cache-Control": "no-store, max-age=0",
        Pragma: "no-cache",
        "X-Content-Type-Options": "nosniff",
        "X-Request-ID": upstreamRequestId,
      },
    });
  } catch (error) {
    const isTimeout = error instanceof DOMException && error.name === "TimeoutError";
    return problemJsonResponse(isTimeout ? 504 : 503, {
      code: isTimeout ? "BACKEND_TIMEOUT" : "BACKEND_UNAVAILABLE",
      detail: isTimeout
        ? "Backend download request timed out."
        : "Backend API is unreachable on configured local loopback.",
      request_id: requestId,
      retryable: !isTimeout,
    });
  }
}

export async function forwardMultipartUploadToBackend({
  upstreamPath,
  request,
}: {
  readonly upstreamPath: string;
  readonly request: NextRequest;
}): Promise<NextResponse> {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));

  if (
    upstreamPath.includes("..") ||
    upstreamPath.includes("%2e") ||
    upstreamPath.includes("%2E") ||
    !upstreamPath.startsWith("/api/v1/")
  ) {
    return problemJsonResponse(400, {
      code: "INVALID_ROUTE_PATH",
      detail: "Invalid backend upload path.",
      request_id: requestId,
      retryable: false,
    });
  }

  if (request.headers.get("authorization") !== null) {
    return problemJsonResponse(401, {
      code: "UNAUTHORIZED",
      detail: "Bearer or custom Authorization credentials are unsupported in local development mode.",
      request_id: requestId,
      retryable: false,
    });
  }

  const csrfGuard = validateBffOriginAndCsrf(request, requestId);
  if (!csrfGuard.ok) return csrfGuard.response;

  const rawContentType = request.headers.get("content-type") ?? "";
  const mediaType = rawContentType.split(";", 1)[0]?.trim().toLowerCase() ?? "";
  if (mediaType !== "multipart/form-data" || !rawContentType.toLowerCase().includes("boundary=")) {
    return problemJsonResponse(415, {
      code: "UNSUPPORTED_MEDIA_TYPE",
      detail: "Dataset uploads must use 'multipart/form-data' with a valid boundary.",
      request_id: requestId,
      retryable: false,
    });
  }

  const rawLength = request.headers.get("content-length");
  if (rawLength !== null) {
    if (!/^\d+$/.test(rawLength.trim())) {
      return problemJsonResponse(400, {
        code: "BAD_REQUEST",
        detail: "Invalid Content-Length header.",
        request_id: requestId,
        retryable: false,
      });
    }
    const parsedLength = Number.parseInt(rawLength, 10);
    if (parsedLength > MAX_UPLOAD_BODY_BYTES) {
      return problemJsonResponse(413, {
        code: "DATASET_TOO_LARGE",
        detail: "Uploaded dataset exceeds maximum allowed size (25 MiB).",
        request_id: requestId,
        retryable: false,
      });
    }
  }

  if (!request.body) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Dataset upload body is empty.",
      request_id: requestId,
      retryable: false,
    });
  }

  const bounded = await readBinaryStreamWithByteLimit(request.body, MAX_UPLOAD_BODY_BYTES);
  if (bounded.exceeded) {
    return problemJsonResponse(413, {
      code: "DATASET_TOO_LARGE",
      detail: "Uploaded dataset exceeds maximum allowed size (25 MiB).",
      request_id: requestId,
      retryable: false,
    });
  }

  let backendOrigin: string;
  try {
    backendOrigin = resolveValidatedBackendOrigin();
  } catch {
    return problemJsonResponse(500, {
      code: "BFF_CONFIGURATION_ERROR",
      detail: "Backend target configuration failed security validation.",
      request_id: requestId,
      retryable: false,
    });
  }

  const targetUrl = new URL(upstreamPath, backendOrigin);
  if (targetUrl.origin !== backendOrigin) {
    return problemJsonResponse(400, {
      code: "INVALID_ROUTE_PATH",
      detail: "Resolved upstream origin mismatch.",
      request_id: requestId,
      retryable: false,
    });
  }

  const outboundHeaders: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": rawContentType,
    "Content-Length": String(bounded.body.byteLength),
    "X-Request-ID": requestId,
  };
  if (csrfGuard.forwardedOrigin) {
    outboundHeaders.Origin = csrfGuard.forwardedOrigin;
  }

  try {
    const upstreamResponse = await fetch(targetUrl.toString(), {
      method: "POST",
      headers: outboundHeaders,
      body: bounded.body,
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(MULTIPART_UPSTREAM_TIMEOUT_MS),
    });

    if (upstreamResponse.status >= 300 && upstreamResponse.status < 400) {
      return problemJsonResponse(502, {
        code: "UPSTREAM_REDIRECT_BLOCKED",
        detail: "Unexpected backend redirect response was blocked.",
        request_id: requestId,
        retryable: false,
      });
    }

    const upstreamRequestId = resolveSafeRequestId(
      upstreamResponse.headers.get("x-request-id") ?? requestId,
    );
    const respType = upstreamResponse.headers.get("content-type") ?? "";
    if (!respType.toLowerCase().includes("application/json")) {
      return problemJsonResponse(502, {
        code: "UPSTREAM_INVALID_RESPONSE",
        detail: "Backend returned a non-JSON response.",
        request_id: upstreamRequestId,
        retryable: upstreamResponse.status >= 500,
      });
    }

    let parsedJson: unknown;
    if (upstreamResponse.body) {
      const limited = await readStreamWithByteLimit(
        upstreamResponse.body,
        MAX_UPSTREAM_RESPONSE_BYTES,
      );
      if (limited.exceeded) {
        return problemJsonResponse(502, {
          code: "UPSTREAM_RESPONSE_TOO_LARGE",
          detail: "Backend response exceeded maximum allowed size.",
          request_id: upstreamRequestId,
          retryable: false,
        });
      }
      parsedJson = JSON.parse(limited.text);
    } else {
      parsedJson = await upstreamResponse.json();
    }

    const res = NextResponse.json(parsedJson, { status: upstreamResponse.status });
    res.headers.set("Cache-Control", "no-store, max-age=0");
    res.headers.set("Pragma", "no-cache");
    res.headers.set("X-Content-Type-Options", "nosniff");
    res.headers.set("X-Request-ID", upstreamRequestId);
    return res;
  } catch (error) {
    const isTimeout = error instanceof DOMException && error.name === "TimeoutError";
    return problemJsonResponse(isTimeout ? 504 : 503, {
      code: isTimeout ? "BACKEND_TIMEOUT" : "BACKEND_UNAVAILABLE",
      detail: isTimeout
        ? "Dataset upload timed out after submission. Refresh project datasets before retrying."
        : "Backend API is unreachable on configured local loopback.",
      request_id: requestId,
      retryable: false,
    });
  }
}
