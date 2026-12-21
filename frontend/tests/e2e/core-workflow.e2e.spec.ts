import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const SEED_PATH = path.join(REPO_ROOT, "benchmarks", "fixtures", "projects_seed.json");
const SEED_DATA = JSON.parse(fs.readFileSync(SEED_PATH, "utf-8")) as {
  valid_projects: Array<{
    name: string;
    domain: string;
    description: string;
    business_objective: string;
  }>;
};

test.describe("AnalystFlow AI Core Foundation E2E Workflows", () => {
  test("E2E-APP-01: displays overview identity, personal workspace, readiness, and dark-first theme", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("/overview");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText("Local Development Analyst").first()).toBeVisible();
    await expect(page.getByText("Local Development Workspace").first()).toBeVisible();
    await expect(page.getByText("Local Foundation Ready").first()).toBeVisible();

    const bgColor = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    expect(bgColor).toBe("rgb(11, 17, 32)");
    expect(pageErrors).toEqual([]);
  });

  test("E2E-APP-02: validates, creates, lists, updates metadata with persistence across reload, and displays Settings", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    const projectFixture = SEED_DATA.valid_projects[0];
    if (!projectFixture) {
      throw new Error("Missing synthetic valid_projects[0] seed fixture.");
    }
    await page.goto("/projects/new");

    // Negative form check: empty submit displays validation guidance without navigating
    await page.getByRole("button", { name: "Create Project" }).click();
    await expect(page.getByText(/required|character/i).first()).toBeVisible();
    expect(page.url()).toContain("/projects/new");

    // Valid project creation using synthetic non-PII seed fixture
    await page.locator("#project-name").fill(projectFixture.name);
    await page.locator("#project-domain").selectOption(projectFixture.domain);
    await page.locator("#project-objective").fill(projectFixture.business_objective);
    await page.locator("#project-description").fill(projectFixture.description);
    await page.getByRole("button", { name: "Create Project" }).click();

    await page.waitForURL(/\/projects\/[0-9a-f-]+\/analyst$/i);
    await expect(page.getByRole("heading", { level: 1, name: projectFixture.name })).toBeVisible();
    await expect(page.getByRole("definition").filter({ hasText: /^v1$/ })).toBeVisible();

    // Navigate to Projects list and confirm persistence
    await page.getByRole("link", { name: "Projects", exact: true }).first().click();
    await page.waitForURL(/\/projects$/);
    await expect(page.getByRole("heading", { name: projectFixture.name })).toBeVisible();

    // Open project workspace and update metadata cleanly (row_version increments to v2)
    await page.getByRole("link", { name: "Open Workspace" }).first().click();
    await page.waitForURL(/\/projects\/[0-9a-f-]+\/analyst$/i);
    const updatedName = `${projectFixture.name} Updated`;
    await page.locator("#edit-project-name").fill(updatedName);
    await page.getByRole("button", { name: "Save Metadata" }).click();
    await expect(page.getByText("Metadata saved cleanly (version v2).")).toBeVisible();

    // Reload browser page and verify persisted DB update
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: updatedName })).toBeVisible();
    await expect(page.getByRole("definition").filter({ hasText: /^v2$/ })).toBeVisible();

    // Verify Settings screen reports honest loopback auth boundaries
    await page.goto("/settings");
    await expect(page.getByText(/development_loopback/).first()).toBeVisible();
    await expect(page.getByText(/hosted_auth_implemented=false/).first()).toBeVisible();
    expect(pageErrors).toEqual([]);
  });

  test("E2E-SEC-01: enforces BFF auth header rejection, payload cap, and invalid-ID handling", async ({
    page,
    request,
    baseURL,
  }) => {
    const origin = baseURL!;

    const unauthResp = await request.get(`${origin}/api/bff/v1/me`, {
      headers: { Authorization: "Bearer synthetic-forged-token" },
    });
    expect(unauthResp.status()).toBe(401);
    const unauthBody = (await unauthResp.json()) as { code: string };
    expect(unauthBody.code).toBe("UNAUTHORIZED");

    const largeResp = await request.post(`${origin}/api/bff/v1/projects`, {
      headers: {
        "Content-Type": "application/json",
        Origin: origin,
      },
      data: { name: "x".repeat(70_000) },
    });
    expect(largeResp.status()).toBe(413);
    const largeBody = (await largeResp.json()) as { code: string };
    expect(largeBody.code).toBe("PAYLOAD_TOO_LARGE");

    const missingResp = await request.get(
      `${origin}/api/bff/v1/projects/00000000-0000-0000-0000-000000009999`,
    );
    expect(missingResp.status()).toBe(404);

    // Malformed UUID UI route renders structured not-found state safely without crashing
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));
    await page.goto("/projects/not-a-valid-uuid/analyst");
    await expect(page.getByText("Project was not found or is inaccessible")).toBeVisible();
    expect(pageErrors).toEqual([]);
  });

  test("E2E-ACC-01: preserves landmarks, keyboard drawer/focus progression, and zero horizontal overflow on desktop & tablet", async ({
    page,
  }) => {
    // Desktop (1440x900) checks
    await page.setViewportSize({ width: 1440, height: 900 });
    for (const route of ["/overview", "/projects", "/settings"]) {
      await page.goto(route);
      await expect(page.locator("main")).toBeVisible();
      await expect(page.getByRole("navigation", { name: "Primary navigation" })).toBeVisible();
      await expect(page.locator("h1")).toHaveCount(1);

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow, `Desktop horizontal overflow at ${route}`).toBe(false);
    }

    // Keyboard focus traversal
    await page.goto("/overview");
    await page.keyboard.press("Tab");
    const focusedTag = await page.evaluate(() => document.activeElement?.tagName ?? "");
    expect(focusedTag).not.toBe("BODY");

    // Tablet (768x1024) checks including mobile drawer open/Escape close
    await page.setViewportSize({ width: 768, height: 1024 });
    for (const route of ["/overview", "/projects", "/settings"]) {
      await page.goto(route);
      await expect(page.locator("main")).toBeVisible();
      await expect(page.locator("h1")).toHaveCount(1);

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow, `Tablet horizontal overflow at ${route}`).toBe(false);
    }

    const menuButton = page.getByRole("button", { name: "Open navigation menu" });
    await expect(menuButton).toBeVisible();
    await menuButton.click();
    await expect(page.locator("#mobile-navigation-drawer")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator("#mobile-navigation-drawer")).toBeHidden();
  });
});
