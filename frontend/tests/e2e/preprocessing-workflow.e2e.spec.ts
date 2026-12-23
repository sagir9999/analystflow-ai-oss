import { expect, test } from "@playwright/test";

test.describe("AnalystFlow AI Phase 4.9 Preprocessing & Gate G2 E2E", () => {
  test("E2E-PRE-01: builds recipe, previews exact impacts, enforces G2 block, approves, executes, and inspects V2", async ({
    page,
  }) => {
    const projectName = `Prep E2E ${Date.now()}`;
    await page.goto("/projects/new");
    await page.getByLabel(/Project Name/i).fill(projectName);
    await page.getByLabel(/Business Objective/i).fill("Verify governed preprocessing & Gate G2");
    await page.getByRole("button", { name: /Create Project/i }).click();
    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}/);

    const projectUrl = page.url();
    const projectId = projectUrl.split("/projects/")[1]!.split("/")[0]!;

    // Upload synthetic CSV
    await page.goto(`/projects/${projectId}/dataset`);
    const csvBuffer = Buffer.from("region,amount\n East ,10\nWest,\nEast,30\n", "utf8");
    await page.locator('input[type="file"]').setInputFiles({
      name: "prep_e2e.csv",
      mimeType: "text/csv",
      buffer: csvBuffer,
    });
    await page.getByRole("button", { name: /Upload Dataset/i }).click();
    await expect(page.getByText(/Uploaded prep_e2e\.csv/i)).toBeVisible({ timeout: 15_000 });

    // Open Workflow / Preprocessing workspace
    await page.goto(`/projects/${projectId}/workflow`);
    await page.getByRole("button", { name: /New Draft Workflow/i }).click();
    await expect(page.getByRole("heading", { name: /Transformation Recipe Builder/i })).toBeVisible({
      timeout: 15_000,
    });

    // Add impute_mean (material R3 -> requires G2)
    await page.getByLabel("Select preprocessing tool").selectOption("preprocessing:impute_mean");
    await page.getByRole("button", { name: "Add Step" }).click();
    await page.getByRole("button", { name: /Preview Recipe \(No Mutation\)/i }).click();
    await expect(page.getByText("Exact (not sampled)")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("Sample only (not full dataset)")).toBeVisible();
    await expect(page.getByText("Source Modified: No")).toBeVisible();

    // Backend blocks execution before G2 approval
    await page.getByRole("button", { name: "Execute Transformation" }).click();
    await expect(page.getByText("APPROVAL_REQUIRED")).toBeVisible({ timeout: 10_000 });

    // Submit G2 review request, approve, and execute
    await page.getByRole("button", { name: /Submit for Gate G2 Review/i }).click();
    const g2Card = page.locator(`[data-project-id="${projectId}"][data-gate="G2"][data-status="pending"]`);
    await expect(g2Card).toBeVisible({ timeout: 15_000 });
    const g2ApprovePromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        /\/api\/bff\/v1\/approval-requests\/[^/]+\/decisions$/.test(new URL(res.url()).pathname),
    );
    await g2Card.getByRole("button", { name: "Record G2 Decision" }).click();
    const g2ApproveResp = await g2ApprovePromise;
    expect(g2ApproveResp.status()).toBe(201);
    await expect(
      page.locator(`[data-project-id="${projectId}"][data-gate="G2"][data-status="approved"]`),
    ).toBeVisible({ timeout: 15_000 });

    await page.getByRole("button", { name: "Execute Transformation" }).click();
    await expect(page.getByText("succeeded", { exact: true }).first()).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("link", { name: /Inspect New Version in Dataset Explorer/i })).toBeVisible();

    // Navigate back to Dataset Explorer and verify V2 lineage
    await page.getByRole("link", { name: /Inspect New Version in Dataset Explorer/i }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${projectId}/dataset`));
    await expect(page.getByText("V2")).toBeVisible({ timeout: 15_000 });
  });

  test("E2E-PRE-02: rejects G2 proposal, runs R0 non-material skip, preserves raw duplicate keys in BFF, and checks responsiveness", async ({
    page,
    request,
  }) => {
    await page.goto("/projects/new");
    await page.getByLabel(/Project Name/i).fill(`Prep Guard E2E ${Date.now()}`);
    await page.getByLabel(/Business Objective/i).fill("Test rejection, R0 skip, and BFF raw JSON");
    await page.getByRole("button", { name: /Create Project/i }).click();
    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}/);
    const projectId = page.url().split("/projects/")[1]!.split("/")[0]!;

    // Raw duplicate-key preservation through BFF -> FastAPI StrictCanonicalJsonMiddleware
    const appOrigin = new URL(page.url()).origin;
    const dupResp = await request.post(`/api/bff/v1/projects/${projectId}/workflows`, {
      headers: {
        Origin: appOrigin,
        "Content-Type": "application/json",
        "Idempotency-Key": `e2e-dup-${Date.now()}`,
      },
      data: '{"stage":"planning_g1","stage":"preparation_g2"}',
    });
    expect(dupResp.status()).toBe(422);
    const dupBody = (await dupResp.json()) as { code: string; detail: string };
    expect(dupBody.code).toBe("VALIDATION_ERROR");
    expect(dupBody.detail.toLowerCase()).toContain("duplicate");

    // Upload CSV
    await page.goto(`/projects/${projectId}/dataset`);
    await page.locator('input[type="file"]').setInputFiles({
      name: "r0_reject.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("metric\n10\n11\n12\n100\n10\n", "utf8"),
    });
    await page.getByRole("button", { name: /Upload Dataset/i }).click();
    await expect(page.getByText(/Uploaded r0_reject\.csv/i)).toBeVisible({ timeout: 15_000 });

    // Workflow: R0 outlier_iqr skip
    await page.goto(`/projects/${projectId}/workflow`);
    await page.getByRole("button", { name: /New Draft Workflow/i }).click();
    await expect(page.getByRole("heading", { name: /Transformation Recipe Builder/i })).toBeVisible({
      timeout: 15_000,
    });
    await page.getByLabel("Select preprocessing tool").selectOption("preprocessing:outlier_iqr");
    await page.getByRole("button", { name: "Add Step" }).click();
    await page.getByRole("button", { name: /Preview Recipe \(No Mutation\)/i }).click();
    await expect(page.getByText("R0 · G2 Optional")).toBeVisible({ timeout: 15_000 });

    await page.getByRole("button", { name: "Execute Transformation" }).click();
    await expect(page.getByText(/Skipped \(R0\)/i)).toBeVisible({ timeout: 20_000 });

    // Responsive check: zero horizontal overflow at 1440px, 768px, 375px
    for (const width of [1440, 768, 375]) {
      await page.setViewportSize({ width, height: 900 });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
      );
      expect(overflow, `Horizontal overflow at ${width}px`).toBe(false);
    }

    // Material proposal rejected via G2 blocks execution
    await page.getByLabel("Select preprocessing tool").selectOption("preprocessing:drop_duplicates");
    await page.getByRole("button", { name: "Add Step" }).click();
    await page.getByRole("button", { name: /Preview Recipe \(No Mutation\)/i }).click();
    await expect(page.getByText("R3 · G2 Required")).toBeVisible({ timeout: 15_000 });
    await page.getByRole("button", { name: /Submit for Gate G2 Review/i }).click();
    const g2RejectCard = page.locator(
      `[data-project-id="${projectId}"][data-gate="G2"][data-status="pending"]`,
    );
    await expect(g2RejectCard).toBeVisible({ timeout: 15_000 });
    await g2RejectCard.getByLabel("Decision Outcome").selectOption("reject");
    const g2RejectPromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        /\/api\/bff\/v1\/approval-requests\/[^/]+\/decisions$/.test(new URL(res.url()).pathname),
    );
    await g2RejectCard.getByRole("button", { name: "Record G2 Decision" }).click();
    const g2RejectResp = await g2RejectPromise;
    expect(g2RejectResp.status()).toBe(201);
    await expect(
      page.locator(`[data-project-id="${projectId}"][data-gate="G2"][data-status="rejected"]`),
    ).toBeVisible({ timeout: 15_000 });
    await page.getByRole("button", { name: "Execute Transformation" }).click();
    await expect(page.getByText("WORKFLOW_STATE_CONFLICT")).toBeVisible({ timeout: 10_000 });
  });
});
