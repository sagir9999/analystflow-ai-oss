import { expect, test } from "@playwright/test";

test.describe("AnalystFlow AI Phase 5.5 AI Analyst Frontend Integration E2E", () => {
  test("E2E-AI-01: creates conversation, persists mock messages across reload, displays budgets/usage, and recovers from privacy denial", async ({
    page,
  }) => {
    await page.goto("/projects/new");
    await page.getByLabel(/project name/i).fill("Phase 5.5 AI Conversation E2E");
    await page.getByLabel(/business objective/i).fill("Validate mock AI analyst conversations.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);

    // Honest mock-provider badge & zero fake progress
    await expect(page.getByText("Mock Provider (Offline)")).toBeVisible();
    await expect(page.getByText("Human Gate G1 Required")).toBeVisible();

    // Create conversation
    await page.getByLabel("New conversation title").fill("Q4 Revenue Scoping");
    await page.getByRole("button", { name: "New Conversation" }).click();
    await expect(page.getByRole("tab", { name: /Q4 Revenue Scoping/i })).toBeVisible({
      timeout: 10_000,
    });

    // Send safe message and confirm mock reply + badges
    await page.getByLabel(/Message \(no raw dataset rows/i).fill("Outline revenue drivers.");
    await page.getByRole("button", { name: "Send Message" }).click();
    await expect(page.getByText("Outline revenue drivers.")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText("Mock AI").first()).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText("Untrusted Proposal").first()).toBeVisible();

    // Persistence across page reload
    await page.reload();
    await expect(page.getByRole("tab", { name: /Q4 Revenue Scoping/i })).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.getByText("Outline revenue drivers.")).toBeVisible({ timeout: 10_000 });

    // Authoritative read-only usage/budget display
    await expect(page.getByText(/AI Usage & Budgets \(Read-Only\)/i)).toBeVisible();
    await expect(page.getByText("Mock Only ($0 Live Spend)")).toBeVisible();
    await expect(page.getByText("Workspace Usage")).toBeVisible();
    await expect(page.getByText("Project Usage")).toBeVisible();

    // Privacy denial recovery (contains_pii_flag blocks outbound mock call without losing input)
    await page.getByLabel("Contains PII").check();
    const sensitiveDraft = "Review customer SSN list for scoping.";
    await page.getByLabel(/Message \(no raw dataset rows/i).fill(sensitiveDraft);
    const denyPromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        /\/api\/bff\/v1\/conversations\/[^/]+\/messages$/.test(new URL(res.url()).pathname),
    );
    await page.getByRole("button", { name: "Send Message" }).click();
    const denyResp = await denyPromise;
    expect(denyResp.status()).toBe(403);
    await expect(
      page.getByRole("alert").filter({ hasText: "AI_PRIVACY_POLICY_DENIED" }),
    ).toBeVisible({ timeout: 10_000 });
    await expect(page.getByLabel(/Message \(no raw dataset rows/i)).toHaveValue(sensitiveDraft);
  });

  test("E2E-AI-02: handles objective clarification, creates AI draft plan, revises with feedback, hands off exact v2 to Gate G1, and controls workflow lifecycle", async ({
    page,
  }) => {
    // 1. Create project & upload synthetic dataset
    await page.goto("/projects/new");
    await page.getByLabel(/project name/i).fill("Phase 5.5 AI Planning E2E");
    await page.getByLabel(/business objective/i).fill("Test governed AI planning pipeline.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);
    const projectId = new URL(page.url()).pathname.split("/")[2]!;

    await page.goto(`/projects/${projectId}/dataset`);
    const csvContent = "metric_x,metric_y\n10,2\n20,4\n30,6\n40,8\n50,10\n";
    await page.locator('input[type="file"]').setInputFiles({
      name: "ai_plan_sample.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(csvContent, "utf-8"),
    });
    await page.getByRole("button", { name: /upload dataset/i }).click();
    await expect(page.getByText("5 × 2")).toBeVisible({ timeout: 15_000 });

    // 2. Open AI Analyst tab & create draft workflow
    await page.goto(`/projects/${projectId}/analyst`);
    await page.getByRole("button", { name: "Create Draft Workflow" }).click();
    await expect(page.getByLabel("Workflow")).toContainText(/planning_g1/i, { timeout: 10_000 });

    // 3. Submit ambiguous objective -> clarification_required (no plan created)
    await page.getByLabel("Plan Title").fill("AI Governed Plan");
    await page.getByLabel(/Natural-Language Business Objective/i).fill("figure out something");
    await page.getByRole("button", { name: "Generate AI Draft Plan" }).click();
    await expect(page.getByText(/Clarification Required \(No Plan Created\)/i)).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.getByText(/target business KPI\/metric column/i)).toBeVisible();

    // 4. Refine objective & resubmit -> AI-Assisted Draft (Unapproved) v1
    await page.getByRole("button", { name: /Refine Objective & Resubmit/i }).click();
    await page
      .getByLabel(/Natural-Language Business Objective/i)
      .fill("Compute descriptive summary statistics for metric_x and metric_y.");
    await page.getByRole("button", { name: "Generate AI Draft Plan" }).click();
    await expect(page.getByText("AI-Assisted Draft (Unapproved)")).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.getByText(/AI Governed Plan \(v1\)/i)).toBeVisible();

    // 5. Revise with feedback -> immutable v2
    await page
      .getByLabel(/Revise Plan with Human Feedback/i)
      .fill("Add correlation analysis between metric_x and metric_y.");
    await page.getByRole("button", { name: "Save AI-Assisted Revision" }).click();
    await expect(page.getByText(/AI Governed Plan \(v2\)/i)).toBeVisible({ timeout: 10_000 });

    // 6. Submit exact v2 for Gate G1 review & approve in Review Center
    const g1CreatePromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        /\/api\/bff\/v1\/plan-versions\/[^/]+\/review-requests$/.test(new URL(res.url()).pathname),
    );
    await page.getByRole("button", { name: "Submit for Gate G1 Review" }).click();
    const g1CreateResp = await g1CreatePromise;
    expect(g1CreateResp.status()).toBe(201);
    const g1Req = (await g1CreateResp.json()) as {
      id: string;
      project_id: string;
      target_id: string;
    };
    expect(g1Req.project_id).toBe(projectId);

    await page.goto("/reviews");
    const reqCard = page.locator(
      `[data-approval-request-id="${g1Req.id}"][data-project-id="${projectId}"][data-target-id="${g1Req.target_id}"][data-gate="G1"]`,
    );
    await expect(reqCard).toBeVisible({ timeout: 10_000 });
    await reqCard.getByRole("checkbox").click();
    const decisionPromise = page.waitForResponse(
      (res) =>
        res.request().method() === "POST" &&
        new URL(res.url()).pathname === `/api/bff/v1/approval-requests/${g1Req.id}/decisions`,
    );
    await reqCard.getByRole("button", { name: /record g1 decision/i }).click();
    expect((await decisionPromise).status()).toBe(201);
    await expect(reqCard).toHaveAttribute("data-status", "approved", { timeout: 10_000 });

    // 7. Return to AI Analyst tab -> check workflow steps/events & verify 375px mobile reflow
    await page.goto(`/projects/${projectId}/analyst`);
    await expect(page.getByText(/Workflow Execution & Orchestration/i)).toBeVisible();
    await expect(page.getByText("Chronological Events")).toBeVisible();

    if (process.env.AI_E2E_SCREENSHOT_DIR) {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.screenshot({
        path: `${process.env.AI_E2E_SCREENSHOT_DIR}/phase-5-5-analyst-desktop.png`,
        fullPage: true,
      });
    }

    // Mobile 375px zero horizontal overflow
    await page.setViewportSize({ width: 375, height: 812 });
    await expect(page.locator("h1")).toHaveCount(1);
    const mobileOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(mobileOverflow, "Mobile 375px horizontal overflow on /projects/{id}/analyst").toBe(
      false,
    );

    if (process.env.AI_E2E_SCREENSHOT_DIR) {
      await page.screenshot({
        path: `${process.env.AI_E2E_SCREENSHOT_DIR}/phase-5-5-analyst-mobile.png`,
        fullPage: true,
      });
    }
  });
});
