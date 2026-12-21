/**
 * Typed public frontend foundation configuration.
 *
 * Only non-secret public metadata belongs here. Backend secrets, tokens, and
 * server-only credentials must never be exposed through NEXT_PUBLIC_* variables.
 */

export interface AppConfig {
  readonly name: string;
  readonly tagline: string;
  readonly environmentLabel: string;
  readonly apiBaseUrl: string;
  readonly foundationVersion: string;
}

const DEFAULT_APP_NAME = "AnalystFlow AI";
const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

function normalizePublicHttpUrl(rawValue: string | undefined, fallback: string): string {
  const candidate = rawValue?.trim();
  if (!candidate) {
    return fallback;
  }

  try {
    const parsed = new URL(candidate);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.origin;
    }
  } catch {
    return fallback;
  }

  return fallback;
}

export function getAppConfig(): AppConfig {
  const configuredName = process.env.NEXT_PUBLIC_APP_NAME?.trim();

  return {
    name: configuredName && configuredName.length > 0 ? configuredName : DEFAULT_APP_NAME,
    tagline: "Autonomous Analytics. Human Governance.",
    environmentLabel: "Development Preview — Foundation Phase",
    apiBaseUrl: normalizePublicHttpUrl(
      process.env.NEXT_PUBLIC_API_BASE_URL,
      DEFAULT_API_BASE_URL,
    ),
    foundationVersion: "Phase 3.4",
  };
}

export const appConfig: AppConfig = getAppConfig();
