import { expect, test } from "@playwright/test";

test.describe("AnalystFlow AI Phase 4.12 Analytical Workspace & Gate G1 E2E", () => {
  test("E2E-ANA-01: builds 2-step plan, approves G1 with confirmation, executes, verifies results/validation, and exports JSON", async ({
    page,
  }) => {
    // 1. Create project
    await page.goto("/projects/new");
    await page.getByLabel(/project name/i).fill("Phase 4.12 Analytical E2E");
    await page.getByLabel(/business objective/i).fill("Verify governed multi-step execution.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);
    const projectId = new URL(page.url()).pathname.split("/")[2]!;

    // 2. Upload synthetic CSV (BENCH-001)
    await page.goto(`/projects/${projectId}/dataset`);
    const csvContent = "metric_x,metric_y\n10,2\n20,4\n30,6\n40,8\n50,10\n";
    await page.locator('input[type="file"]').setInputFiles({
      name: "bench001.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(csvContent, "utf-8"),
    });
    await page.getByRole("button", { name: /upload dataset/i }).click();
    await expect(page.getByText("5 × 2")).toBeVisible({ timeout: 15_000 });

    // 3. Open Analysis tab, create workflow, build 2-step plan (summary + pearson)
    await page.goto(`/projects/${projectId}/analysis`);
    await page.getByRole("button", { name: /new planning workflow/i }).click();
    await expect(page.getByText(/Created workflow/i)).toBeVisible({ timeout: 10_000 });

    await page.getByLabel("Plan Title").fill("BENCH-001 Live Plan");
    await page.locator('#Step_1-column').fill("metric_x");
    await page.getByRole("button", { name: /add step/i }).click();
    await page.getByLabel("Step 2 tool").selectOption("correlation:pearson");
    await page.locator('#Step_2-x_column').fill("metric_x");
    await page.locator('#Step_2-y_column').fill("metric_y");
    await page.getByRole("button", { name: /create analytical plan/i }).click();
    await expect(page.getByText(/Created analytical plan 'BENCH-001 Live Plan'/i)).toBeVisible({
      timeout: 10_000,
    });

    // 4. Submit Gate G1 review request
    await page.getByRole("button", { name: /submit for gate g1 review/i }).click();
    await expect(page.getByText(/Submitted Gate G1 review request/i)).toBeVisible({
      timeout: 10_000,
    });

    // 5. Open Review Center, verify G1 explicit confirmation gate, approve
    await page.goto("/reviews");
    await expect(page.getByText(/Gate G1 Approval Request/i)).toBeVisible({ timeout: 10_000 });
    const recordBtn = page.getByRole("button", { name: /record g1 decision/i });
    await expect(recordBtn).toBeDisabled();
    await page.getByRole("checkbox").click();
    await expect(recordBtn).toBeEnabled();
    await recordBtn.click();
    await expect(page.getByText("approved").first()).toBeVisible({ timeout: 10_000 });

    // 6. Return to Analysis tab, verify succeeded execution, numerical results, warning & download
    await page.goto(`/projects/${projectId}/analysis`);
    await expect(page.getByText("succeeded").first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/pending_gate \(not G3 approved\)/i).first()).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText(/CORRELATION_NOT_CAUSATION/i)).toBeVisible();
    await expect(page.getByText("250").first()).toBeVisible();

    const exportHref = await page
      .getByRole("link", { name: /json export/i })
      .first()
      .getAttribute("href");
    expect(exportHref).toBeTruthy();
    const dlResp = await page.request.get(exportHref!);
    expect(dlResp.status()).toBe(200);
    expect(dlResp.headers()["cache-control"]).toBe("no-store, max-age=0");
    expect(dlResp.headers()["content-disposition"]).toContain("attachment;");
    const dlJson = await dlResp.json();
    expect(dlJson.approved_for_publication).toBe(false);
    expect(dlJson.result.governance_status).toBe("pending_gate");

    // 7. Validation tab renders persisted checks
    await page.goto(`/projects/${projectId}/validation`);
    await expect(page.getByText(/Validation Report/i).first()).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText("INPUT_SCHEMA_VALID").first()).toBeVisible({ timeout: 10_000 });
  });

  test("E2E-ANA-02: rejects G1 plan, blocks execution, keeps Conditional V1 disabled, and checks responsive layout", async ({
    page,
  }) => {
    await page.goto("/projects/new");
    await page.getByLabel(/project name/i).fill("Phase 4.12 Reject & Responsive");
    await page.getByLabel(/business objective/i).fill("Verify G1 reject blocks execution.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);
    const projectId = new URL(page.url()).pathname.split("/")[2]!;

    await page.goto(`/projects/${projectId}/dataset`);
    await page.locator('input[type="file"]').setInputFiles({
      name: "small.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("x\n1\n2\n3\n", "utf-8"),
    });
    await page.getByRole("button", { name: /upload dataset/i }).click();
    await expect(page.getByText("3 × 1")).toBeVisible({ timeout: 15_000 });

    await page.goto(`/projects/${projectId}/analysis`);
    // Conditional V1 tool option is disabled in selector
    const disabledOpt = page.locator(
      'select[aria-label="Step 1 tool"] option[value="statistics:ttest_independent"]',
    );
    await expect(disabledOpt).toBeDisabled();

    await page.getByRole("button", { name: /new planning workflow/i }).click();
    await expect(page.getByText(/Created workflow/i)).toBeVisible({ timeout: 10_000 });
    await page.getByLabel("Plan Title").fill("Rejected Plan");
    await page.locator('#Step_1-column').fill("x");
    await page.getByRole("button", { name: /create analytical plan/i }).click();
    await expect(page.getByText(/Created analytical plan 'Rejected Plan'/i)).toBeVisible({
      timeout: 10_000,
    });
    await page.getByRole("button", { name: /submit for gate g1 review/i }).click();
    await expect(page.getByText(/Submitted Gate G1 review request/i)).toBeVisible({
      timeout: 10_000,
    });

    await page.goto("/reviews");
    await page.getByLabel(/decision outcome/i).first().selectOption("reject");
    await page.getByRole("button", { name: /record g1 decision/i }).first().click();
    await expect(page.getByText("rejected").first()).toBeVisible({ timeout: 10_000 });

    await page.goto(`/projects/${projectId}/analysis`);
    await expect(page.getByText(/No tool executions queued/i)).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText(/No analytical results yet/i)).toBeVisible();

    // Check zero horizontal overflow at 1440px, 768px, and 375px
    for (const width of [1440, 768, 375]) {
      await page.setViewportSize({ width, height: 900 });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow, `horizontal overflow at ${width}px`).toBe(false);
    }
  });

  test("E2E-ANA-03: revises submitted plan into immutable v2, marks v1 superseded/non-executable, and displays job attempt history after G1 approval", async ({
    page,
  }) => {
    await page.goto("/projects/new");
    await page.getByLabel(/project name/i).fill("Phase 4.12 Revision & Attempts E2E");
    await page.getByLabel(/business objective/i).fill("Verify plan revisions and attempt ledger.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);
    const projectId = new URL(page.url()).pathname.split("/")[2]!;

    await page.goto(`/projects/${projectId}/dataset`);
    await page.locator('input[type="file"]').setInputFiles({
      name: "rev_data.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("sales,cost\n100,40\n200,80\n300,120\n400,160\n", "utf-8"),
    });
    await page.getByRole("button", { name: /upload dataset/i }).click();
    await expect(page.getByText("4 × 2")).toBeVisible({ timeout: 15_000 });

    await page.goto(`/projects/${projectId}/analysis`);
    await page.getByRole("button", { name: /new planning workflow/i }).click();
    await expect(page.getByText(/Created workflow/i)).toBeVisible({ timeout: 10_000 });

    // Create v1 using schema-driven control
    await page.getByLabel("Plan Title").fill("Revisable Plan");
    await page.locator("#Step_1-column").fill("sales");
    await page.getByRole("button", { name: /create analytical plan/i }).click();
    await expect(page.getByText(/Created analytical plan 'Revisable Plan' v1/i)).toBeVisible({
      timeout: 10_000,
    });

    // Submit v1 for Gate G1
    await page.getByRole("button", { name: /submit for gate g1 review/i }).click();
    await expect(page.getByText(/Submitted Gate G1 review request/i)).toBeVisible({
      timeout: 10_000,
    });

    // Revise active plan into immutable v2 (should supersede v1 and its pending G1 request)
    await page.getByRole("button", { name: /revise active plan/i }).click();
    await expect(page.getByText(/Revision Mode:/i)).toBeVisible();
    await page.getByLabel(/Revision Rationale/i).fill("Switch target column to cost for v2.");
    await page.locator("#Step_1-column").fill("cost");
    await page.getByRole("button", { name: /Save Immutable Revision v2/i }).click();
    await expect(page.getByText(/Created immutable revision v2/i)).toBeVisible({
      timeout: 10_000,
    });

    // Immutable Plan Revision History shows v2 and superseded (non-executable) v1
    await expect(page.getByText(/Immutable Plan Revision History \(2\)/i)).toBeVisible();
    await expect(page.getByText(/superseded \(non-executable\)/i)).toBeVisible();

    // Submit v2 for G1 and approve in Review Center
    await page.getByRole("button", { name: /submit for gate g1 review/i }).click();
    await expect(page.getByText(/Submitted Gate G1 review request/i)).toBeVisible({
      timeout: 10_000,
    });

    await page.goto("/reviews");
    await expect(page.getByText(/superseded/i).first()).toBeVisible({ timeout: 10_000 });
    await page.getByRole("checkbox").first().click();
    await page.getByRole("button", { name: /record g1 decision/i }).first().click();
    await expect(page.getByText("approved").first()).toBeVisible({ timeout: 10_000 });

    // Return to Analysis tab and inspect Job Attempt History
    await page.goto(`/projects/${projectId}/analysis`);
    await expect(page.getByText("succeeded").first()).toBeVisible({ timeout: 15_000 });
    await page.getByRole("button", { name: /Attempt History/i }).first().click();
    await expect(page.getByRole("columnheader", { name: "Attempt" })).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.getByText("#1").first()).toBeVisible();
  });
});
