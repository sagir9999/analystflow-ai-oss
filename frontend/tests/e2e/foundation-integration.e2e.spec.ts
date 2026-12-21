import { expect, test } from "@playwright/test";

test.describe("AnalystFlow AI Phase 3.11 Browser Integration & Security", () => {
  test("E2E-INT-01: verifies browser multi-page cursor pagination and 409 stale-version conflict recovery", async ({
    page,
    request,
    baseURL,
  }) => {
    const origin = baseURL!;
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // Seed 21 synthetic projects directly through hardened BFF so /projects spans 2 pages (PAGE_LIMIT=20)
    const seededIds: string[] = [];
    for (let i = 1; i <= 21; i += 1) {
      const resp = await request.post(`${origin}/api/bff/v1/projects`, {
        headers: {
          "Content-Type": "application/json",
          Origin: origin,
        },
        data: {
          name: `Batch Project ${String(i).padStart(2, "0")}`,
          domain: "sales",
          business_objective: `Synthetic batch project ${i} for browser cursor pagination checks.`,
        },
      });
      expect(resp.status()).toBe(201);
      const body = (await resp.json()) as { id: string };
      seededIds.push(body.id);
    }

    await page.goto("/projects");
    await expect(page.getByText(/Page 1 • Displayed projects: 20 \(more available\)/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Previous Page" })).toBeDisabled();

    // Navigate to Page 2
    await page.getByRole("button", { name: "Next Page" }).click();
    await expect(page.getByText(/Page 2 • Displayed projects:/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Previous Page" })).toBeEnabled();

    // Navigate back to Page 1 cleanly
    await page.getByRole("button", { name: "Previous Page" }).click();
    await expect(page.getByText(/Page 1 • Displayed projects: 20 \(more available\)/)).toBeVisible();

    // Test 409 Stale Version Conflict UI recovery on seededIds[0]
    const conflictTargetId = seededIds[0]!;
    await page.goto(`/projects/${conflictTargetId}/analyst`);
    await expect(page.getByRole("definition").filter({ hasText: /^v1$/ })).toBeVisible();

    // Advance backend version silently via concurrent BFF PATCH while form still holds row_version=1
    const winnerResp = await request.patch(`${origin}/api/bff/v1/projects/${conflictTargetId}`, {
      headers: {
        "Content-Type": "application/json",
        Origin: origin,
      },
      data: {
        expected_row_version: 1,
        name: "Concurrent Winner Name",
      },
    });
    expect(winnerResp.status()).toBe(200);

    // User submits unsaved draft name in browser -> receives explicit 409 and preserves draft input!
    const draftName = "Unsaved Browser Draft";
    await page.locator("#edit-project-name").fill(draftName);
    await page.getByRole("button", { name: "Save Metadata" }).click();
    await expect(
      page.getByText(/Your unsaved edits remain in the form/i),
    ).toBeVisible();
    await expect(page.locator("#edit-project-name")).toHaveValue(draftName);
    expect(pageErrors).toEqual([]);
  });

  test("E2E-SEC-02: enforces live BFF CSRF, forged identity headers, content-type, and invalid route protections", async ({
    request,
    baseURL,
  }) => {
    const origin = baseURL!;

    // 1. Forged identity headers cannot spoof identity
    const spoofMe = await request.get(`${origin}/api/bff/v1/me`, {
      headers: {
        "X-User-ID": "99999999-9999-9999-9999-999999999999",
        "X-Workspace-ID": "99999999-9999-9999-9999-999999999999",
        "X-Role": "admin",
        Cookie: "session=forged-cookie-value",
      },
    });
    expect(spoofMe.status()).toBe(200);
    const meJson = (await spoofMe.json()) as { user_id: string };
    expect(meJson.user_id).toBe("00000000-0000-0000-0000-000000000001");

    // 2. Disallowed Origin rejected with 403
    const evilOrigin = await request.post(`${origin}/api/bff/v1/projects`, {
      headers: {
        "Content-Type": "application/json",
        Origin: "https://evil.example",
      },
      data: { name: "Blocked", domain: "general", business_objective: "Blocked" },
    });
    expect(evilOrigin.status()).toBe(403);

    // 3. Disallowed Referer rejected with 403
    const evilReferer = await request.post(`${origin}/api/bff/v1/projects`, {
      headers: {
        "Content-Type": "application/json",
        Referer: "https://evil.example/form",
      },
      data: { name: "Blocked", domain: "general", business_objective: "Blocked" },
    });
    expect(evilReferer.status()).toBe(403);

    // 4. Cross-site Sec-Fetch-Site rejected with 403
    const crossSite = await request.post(`${origin}/api/bff/v1/projects`, {
      headers: {
        "Content-Type": "application/json",
        Origin: origin,
        "Sec-Fetch-Site": "cross-site",
      },
      data: { name: "Blocked", domain: "general", business_objective: "Blocked" },
    });
    expect(crossSite.status()).toBe(403);

    // 5. Unsupported Content-Type rejected (415)
    const badType = await request.post(`${origin}/api/bff/v1/projects`, {
      headers: {
        "Content-Type": "text/plain",
        Origin: origin,
      },
      data: "name=plain-text",
    });
    expect(badType.status()).toBe(415);

    // 6. Malformed JSON rejected (400 or 422 without persisting)
    const badJson = await request.post(`${origin}/api/bff/v1/projects`, {
      headers: {
        "Content-Type": "application/json",
        Origin: origin,
      },
      data: "{not-valid-json",
    });
    expect([400, 422]).toContain(badJson.status());

    // 7. Unknown BFF route returns 404 cleanly
    const unknownRoute = await request.get(`${origin}/api/bff/v1/nonexistent`);
    expect(unknownRoute.status()).toBe(404);
  });

  test("E2E-ACC-02: verifies AI Analyst panel toggle, mobile 375px responsiveness, and browser zoom reflow", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/overview");

    // Verify AI Analyst panel toggle controls aria-expanded & visibility cleanly
    const aiToggle = page.getByRole("button", { name: /^(Open|Close) AI Analyst panel$/i });
    const initiallyExpanded = await aiToggle.getAttribute("aria-expanded");
    await aiToggle.click();
    const afterToggleExpanded = await aiToggle.getAttribute("aria-expanded");
    expect(afterToggleExpanded).not.toBe(initiallyExpanded);
    await aiToggle.click();

    // Verify 375x812 mobile viewport layout renders with zero horizontal overflow
    await page.setViewportSize({ width: 375, height: 812 });
    for (const route of ["/overview", "/projects", "/projects/new", "/settings"]) {
      await page.goto(route);
      await expect(page.locator("main")).toBeVisible();
      await expect(page.locator("h1")).toHaveCount(1);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow, `Mobile 375px horizontal overflow at ${route}`).toBe(false);
    }

    // Verify CSS 125% zoom reflow simulation at desktop viewport without clipping/overflow
    await page.setViewportSize({ width: 1152, height: 720 });
    await page.goto("/projects/new");
    await expect(page.getByLabel(/Project Name/i)).toBeVisible();
    await expect(page.getByLabel(/Business Objective/i)).toBeVisible();
    const zoomOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(zoomOverflow).toBe(false);
  });
});
