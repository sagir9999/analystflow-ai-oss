import { afterEach, describe, expect, it } from "vitest";
import { getAppConfig } from "@/config/app";

describe("appConfig", () => {
  const originalEnv = { ...process.env };

  afterEach(() => {
    process.env = { ...originalEnv };
  });

  it("provides safe defaults when public environment variables are unset", () => {
    delete process.env.NEXT_PUBLIC_APP_NAME;
    delete process.env.NEXT_PUBLIC_API_BASE_URL;

    const config = getAppConfig();

    expect(config).toEqual({
      name: "AnalystFlow AI",
      tagline: "Autonomous Analytics. Human Governance.",
      environmentLabel: "Development Preview — Foundation Phase",
      apiBaseUrl: "http://127.0.0.1:8000",
      foundationVersion: "Phase 3.4",
    });
  });

  it("normalizes valid HTTP(S) NEXT_PUBLIC_API_BASE_URL values to their origin", () => {
    process.env.NEXT_PUBLIC_APP_NAME = "AnalystFlow Custom";
    process.env.NEXT_PUBLIC_API_BASE_URL = "http://localhost:8000/api/v1";

    const config = getAppConfig();

    expect(config.name).toBe("AnalystFlow Custom");
    expect(config.apiBaseUrl).toBe("http://localhost:8000");
  });

  it("falls back to default loopback URL for malformed or non-HTTP URLs", () => {
    process.env.NEXT_PUBLIC_API_BASE_URL = "javascript:alert(1)";
    expect(getAppConfig().apiBaseUrl).toBe("http://127.0.0.1:8000");

    process.env.NEXT_PUBLIC_API_BASE_URL = "not-a-valid-url";
    expect(getAppConfig().apiBaseUrl).toBe("http://127.0.0.1:8000");
  });
});
