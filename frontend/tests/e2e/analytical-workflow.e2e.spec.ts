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

    // 4. Submit Gate G1 review request (capture exact request & target identity)
    const g1CreatePromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        /\/api\/bff\/v1\/plan-versions\/[^/]+\/review-requests$/.test(new URL(res.url()).pathname),
    );
    await page.getByRole("button", { name: /submit for gate g1 review/i }).click();
    const g1CreateResp = await g1CreatePromise;
    expect(g1CreateResp.status()).toBe(201);
    const g1Req = (await g1CreateResp.json()) as {
      id: string;
      project_id: string;
      target_id: string;
      workflow_id: string;
    };
    expect(g1Req.project_id).toBe(projectId);
    await expect(page.getByText(/Submitted Gate G1 review request/i)).toBeVisible({
      timeout: 10_000,
    });

    // 5. Open Review Center, scope strictly to this G1 request card, verify confirmation, approve
    await page.goto("/reviews");
    const reqCard = page.locator(
      `[data-approval-request-id="${g1Req.id}"][data-project-id="${projectId}"][data-target-id="${g1Req.target_id}"][data-gate="G1"]`,
    );
    await expect(reqCard).toBeVisible({ timeout: 10_000 });
    const recordBtn = reqCard.getByRole("button", { name: /record g1 decision/i });
    await expect(recordBtn).toBeDisabled();
    await reqCard.getByRole("checkbox").click();
    await expect(recordBtn).toBeEnabled();
    const decisionPromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        new URL(res.url()).pathname === `/api/bff/v1/approval-requests/${g1Req.id}/decisions`,
    );
    await recordBtn.click();
    const decisionResp = await decisionPromise;
    expect(decisionResp.status()).toBe(201);
    const decisionBody = (await decisionResp.json()) as {
      approval_request_id: string;
      decision: string;
    };
    expect(decisionBody.approval_request_id).toBe(g1Req.id);
    expect(decisionBody.decision).toBe("approve");
    await expect(reqCard).toHaveAttribute("data-status", "approved", { timeout: 10_000 });
    await expect
      .poll(
        async () => {
          const authReq = (await (
            await page.request.get(`/api/bff/v1/approval-requests/${g1Req.id}`)
          ).json()) as { status: string };
          return authReq.status;
        },
        { timeout: 10_000 },
      )
      .toBe("approved");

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
    // All 56 analytical/ML catalog tools are manually available (Phase 6.5b); 0 Conditional V1
    // analytical tools disabled, 0 AI-enabled. The 31 non-plan catalog tools (ingestion, G2
    // preprocessing, profile, visualization) remain disabled in this selector.
    await expect(
      page.getByText(
        /56 manual analytical tools available \(24 Core MVP · 32 Conditional V1 AI-blocked\) · 0 Conditional V1 analytical tools disabled · 0 AI execution-enabled · 31 non-plan catalog tools disabled\./i,
      ),
    ).toBeVisible({ timeout: 10_000 });
    for (const toolId of [
      "ml:kmeans",
      "ml:clustering_evaluation",
      "ml:forecast_naive",
      "ml:forecast_moving_average",
      "ml:forecast_evaluation",
    ]) {
      await expect(
        page.locator(`select[aria-label="Step 1 tool"] option[value="${toolId}"]`),
      ).toBeEnabled();
    }
    await expect(
      page.locator('select[aria-label="Step 1 tool"] option:disabled'),
    ).toHaveCount(31);

    await page.getByRole("button", { name: /new planning workflow/i }).click();
    await expect(page.getByText(/Created workflow/i)).toBeVisible({ timeout: 10_000 });
    await page.getByLabel("Plan Title").fill("Rejected Plan");
    await page.locator('#Step_1-column').fill("x");
    await page.getByRole("button", { name: /create analytical plan/i }).click();
    await expect(page.getByText(/Created analytical plan 'Rejected Plan'/i)).toBeVisible({
      timeout: 10_000,
    });
    const g1CreatePromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        /\/api\/bff\/v1\/plan-versions\/[^/]+\/review-requests$/.test(new URL(res.url()).pathname),
    );
    await page.getByRole("button", { name: /submit for gate g1 review/i }).click();
    const g1CreateResp = await g1CreatePromise;
    expect(g1CreateResp.status()).toBe(201);
    const g1Req = (await g1CreateResp.json()) as {
      id: string;
      project_id: string;
      target_id: string;
    };
    await expect(page.getByText(/Submitted Gate G1 review request/i)).toBeVisible({
      timeout: 10_000,
    });

    await page.goto("/reviews");
    const reqCard = page.locator(
      `[data-approval-request-id="${g1Req.id}"][data-project-id="${projectId}"][data-target-id="${g1Req.target_id}"][data-gate="G1"]`,
    );
    await expect(reqCard).toBeVisible({ timeout: 10_000 });
    await reqCard.getByLabel(/decision outcome/i).selectOption("reject");
    const rejectPromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        new URL(res.url()).pathname === `/api/bff/v1/approval-requests/${g1Req.id}/decisions`,
    );
    await reqCard.getByRole("button", { name: /record g1 decision/i }).click();
    const rejectResp = await rejectPromise;
    expect(rejectResp.status()).toBe(201);
    const rejectBody = (await rejectResp.json()) as {
      approval_request_id: string;
      decision: string;
    };
    expect(rejectBody.approval_request_id).toBe(g1Req.id);
    expect(rejectBody.decision).toBe("reject");
    await expect(reqCard).toHaveAttribute("data-status", "rejected", { timeout: 10_000 });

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

    // Submit v1 for Gate G1 (capture exact v1 request & target identity)
    const v1G1Promise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        /\/api\/bff\/v1\/plan-versions\/[^/]+\/review-requests$/.test(new URL(res.url()).pathname),
    );
    await page.getByRole("button", { name: /submit for gate g1 review/i }).click();
    const v1G1Resp = await v1G1Promise;
    expect(v1G1Resp.status()).toBe(201);
    const v1G1 = (await v1G1Resp.json()) as {
      id: string;
      project_id: string;
      target_id: string;
      workflow_id: string;
    };
    expect(v1G1.project_id).toBe(projectId);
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

    // Submit v2 for G1 (capture exact v2 request & target identity)
    const v2G1Promise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        /\/api\/bff\/v1\/plan-versions\/[^/]+\/review-requests$/.test(new URL(res.url()).pathname),
    );
    await page.getByRole("button", { name: /submit for gate g1 review/i }).click();
    const v2G1Resp = await v2G1Promise;
    expect(v2G1Resp.status()).toBe(201);
    const v2G1 = (await v2G1Resp.json()) as {
      id: string;
      project_id: string;
      target_id: string;
      workflow_id: string;
    };
    expect(v2G1.project_id).toBe(projectId);
    expect(v2G1.workflow_id).toBe(v1G1.workflow_id);
    expect(v2G1.id).not.toBe(v1G1.id);
    expect(v2G1.target_id).not.toBe(v1G1.target_id);
    await expect(page.getByText(/Submitted Gate G1 review request/i)).toBeVisible({
      timeout: 10_000,
    });

    // Open Review Center, verify v1 is superseded/non-executable, and approve ONLY v2
    await page.goto("/reviews");
    const v1Card = page.locator(
      `[data-approval-request-id="${v1G1.id}"][data-project-id="${projectId}"][data-target-id="${v1G1.target_id}"][data-gate="G1"]`,
    );
    const v2Card = page.locator(
      `[data-approval-request-id="${v2G1.id}"][data-project-id="${projectId}"][data-target-id="${v2G1.target_id}"][data-gate="G1"]`,
    );
    await expect(v1Card).toHaveAttribute("data-status", "superseded", { timeout: 10_000 });
    await expect(v1Card.getByRole("button", { name: /record g1 decision/i })).toHaveCount(0);
    await expect(v2Card).toHaveAttribute("data-status", "pending", { timeout: 10_000 });

    const v2RecordBtn = v2Card.getByRole("button", { name: /record g1 decision/i });
    await expect(v2RecordBtn).toBeDisabled();
    await v2Card.getByRole("checkbox").click();
    await expect(v2RecordBtn).toBeEnabled();

    const v2ApprovePromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        new URL(res.url()).pathname === `/api/bff/v1/approval-requests/${v2G1.id}/decisions`,
    );
    await v2RecordBtn.click();
    const v2ApproveResp = await v2ApprovePromise;
    expect(v2ApproveResp.status()).toBe(201);
    const v2ApproveBody = (await v2ApproveResp.json()) as {
      approval_request_id: string;
      decision: string;
    };
    expect(v2ApproveBody.approval_request_id).toBe(v2G1.id);
    expect(v2ApproveBody.decision).toBe("approve");

    // Verify authoritative persisted approval and durable execution enqueue for ONLY v2
    await expect(v2Card).toHaveAttribute("data-status", "approved", { timeout: 10_000 });
    await expect(v1Card).toHaveAttribute("data-status", "superseded");
    await expect
      .poll(
        async () => {
          const authReq = (await (
            await page.request.get(`/api/bff/v1/approval-requests/${v2G1.id}`)
          ).json()) as { status: string };
          const execData = (await (
            await page.request.get(`/api/bff/v1/workflows/${v2G1.workflow_id}/executions`)
          ).json()) as { items: Array<{ plan_version_id: string; status: string }> };
          const v1Execs = execData.items.filter((e) => e.plan_version_id === v1G1.target_id);
          const v2Execs = execData.items.filter((e) => e.plan_version_id === v2G1.target_id);
          return {
            status: authReq.status,
            v1Count: v1Execs.length,
            v2Count: v2Execs.length,
          };
        },
        { timeout: 10_000 },
      )
      .toEqual({ status: "approved", v1Count: 0, v2Count: 1 });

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
