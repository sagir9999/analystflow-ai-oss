import { expect, test } from "@playwright/test";

test.describe("AnalystFlow AI Phase 4.14 Dataset Lifecycle E2E", () => {
  test("E2E-LIF-01: edits dataset metadata and recovers from 409 stale-version conflict", async ({
    page,
  }) => {
    await page.goto("/projects/new");
    await page.getByLabel(/project name/i).fill("Phase 4.14 Metadata Edit E2E");
    await page.getByLabel(/business objective/i).fill("Verify dataset metadata edit & conflict.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);
    const projectId = new URL(page.url()).pathname.split("/")[2]!;

    await page.goto(`/projects/${projectId}/dataset`);
    await page.locator('input[type="file"]').setInputFiles({
      name: "original_sales.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("metric,val\n1,10\n2,20\n", "utf-8"),
    });
    await page.getByRole("button", { name: /upload dataset/i }).click();
    await expect(page.getByText("original_sales.csv").first()).toBeVisible({ timeout: 15_000 });

    // Edit display name once successfully
    await page.getByRole("button", { name: /edit dataset/i }).click();
    await page.getByLabel(/display filename/i).fill("renamed_sales.csv");
    await page.getByRole("button", { name: /save dataset metadata/i }).click();
    await expect(page.getByText("renamed_sales.csv").first()).toBeVisible({ timeout: 10_000 });

    // Open edit form, simulate concurrent update behind the scenes via BFF PATCH, then save stale
    await page.getByRole("button", { name: /edit dataset/i }).click();
    const origin = new URL(page.url()).origin;
    const listResp = await page.request.get(`/api/bff/v1/projects/${projectId}/datasets`);
    const ds = (await listResp.json()).items[0];
    const racePatch = await page.request.patch(`/api/bff/v1/datasets/${ds.id}`, {
      headers: { Origin: origin, "Content-Type": "application/json" },
      data: { original_filename: "concurrent_winner.csv", expected_row_version: ds.row_version },
    });
    expect(racePatch.status()).toBe(200);

    await page.getByLabel(/display filename/i).fill("stale_overwrite.csv");
    await page.getByRole("button", { name: /save dataset metadata/i }).click();
    await expect(page.getByText(/STALE_VERSION_CONFLICT/i)).toBeVisible({ timeout: 10_000 });

    await page.getByRole("button", { name: /reload latest dataset/i }).click();
    await expect(page.getByText("concurrent_winner.csv").first()).toBeVisible({ timeout: 10_000 });
  });

  test("E2E-LIF-02: restores historical V1 as immutable V3 successor and invalidates downstream G2 approval", async ({
    page,
  }) => {
    await page.goto("/projects/new");
    await page.getByLabel(/project name/i).fill("Phase 4.14 Restoration E2E");
    await page.getByLabel(/business objective/i).fill("Verify V1 restore & G2 invalidation.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);
    const projectId = new URL(page.url()).pathname.split("/")[2]!;

    await page.goto(`/projects/${projectId}/dataset`);
    await page.locator('input[type="file"]').setInputFiles({
      name: "restore_me.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("metric_x,region\n10,north\n,south\n30,north\n", "utf-8"),
    });
    await page.getByRole("button", { name: /upload dataset/i }).click();
    await expect(page.getByText("3 × 2")).toBeVisible({ timeout: 15_000 });

    // Create workflow + transform V1 -> V2 via live API so we test exact restoration UX
    const origin = new URL(page.url()).origin;
    const wfResp = await page.request.post(`/api/bff/v1/projects/${projectId}/workflows`, {
      headers: {
        Origin: origin,
        "Content-Type": "application/json",
        "Idempotency-Key": `wf-${Date.now()}`,
      },
      data: {},
    });
    expect(wfResp.status()).toBe(201);
    const wfId = (await wfResp.json()).id;

    const ds = (await (await page.request.get(`/api/bff/v1/projects/${projectId}/datasets`)).json())
      .items[0];
    const p1 = await page.request.post(`/api/bff/v1/workflows/${wfId}/transformations`, {
      headers: {
        Origin: origin,
        "Content-Type": "application/json",
        "Idempotency-Key": `p1-${Date.now()}`,
      },
      data: {
        dataset_version_id: ds.active_version_id,
        steps: [{ tool_id: "preprocessing:drop_missing", columns: ["metric_x"] }],
      },
    });
    expect(p1.status()).toBe(201);
    const prop1 = await p1.json();
    const r1 = await (
      await page.request.post(`/api/bff/v1/transformations/${prop1.id}/review-requests`, {
        headers: {
          Origin: origin,
          "Content-Type": "application/json",
          "Idempotency-Key": `r1-${Date.now()}`,
        },
        data: { rationale: "Approve drop missing" },
      })
    ).json();
    await page.request.post(`/api/bff/v1/approval-requests/${r1.id}/decisions`, {
      headers: {
        Origin: origin,
        "Content-Type": "application/json",
        "Idempotency-Key": `d1-${Date.now()}`,
      },
      data: {
        decision: "approve",
        proposal_version: r1.proposal_version,
        canonical_hash: r1.canonical_hash,
        expected_row_version: r1.row_version,
      },
    });
    const ex = await (
      await page.request.post(`/api/bff/v1/transformations/${prop1.id}/executions`, {
        headers: {
          Origin: origin,
          "Content-Type": "application/json",
          "Idempotency-Key": `e1-${Date.now()}`,
        },
        data: {
          expected_proposal_version: r1.proposal_version,
          expected_canonical_hash: r1.canonical_hash,
        },
      })
    ).json();
    for (let i = 0; i < 40; i++) {
      const jr = await (await page.request.get(`/api/bff/v1/jobs/${ex.job.id}`)).json();
      if (jr.status === "succeeded") break;
      await page.waitForTimeout(100);
    }

    // Create a pending G2 proposal on V2 that must be invalidated by restoring V1
    const dsV2 = (
      await (await page.request.get(`/api/bff/v1/projects/${projectId}/datasets`)).json()
    ).items[0];
    const p2 = await (
      await page.request.post(`/api/bff/v1/workflows/${wfId}/transformations`, {
        headers: {
          Origin: origin,
          "Content-Type": "application/json",
          "Idempotency-Key": `p2-${Date.now()}`,
        },
        data: {
          dataset_version_id: dsV2.active_version_id,
          steps: [{ tool_id: "preprocessing:drop_duplicates" }],
        },
      })
    ).json();
    await page.request.post(`/api/bff/v1/transformations/${p2.id}/review-requests`, {
      headers: {
        Origin: origin,
        "Content-Type": "application/json",
        "Idempotency-Key": `r2-${Date.now()}`,
      },
      data: { rationale: "Pending before restore" },
    });

    // Restore V1 via the live UI
    await page.goto(`/projects/${projectId}/dataset`);
    await page.getByRole("button", { name: /Restore V1/i }).click();
    await expect(page.getByText(/Restore Historical Version V1/i)).toBeVisible();
    const confirmBtn = page.getByRole("button", { name: /Confirm Restore V1/i });
    await expect(confirmBtn).toBeDisabled();
    await page.getByLabel(/I understand that restoring/i).click();
    await expect(confirmBtn).toBeEnabled();
    await confirmBtn.click();

    await expect(page.getByText(/Restored V1 as immutable active V3/i)).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText("Restored").first()).toBeVisible({ timeout: 10_000 });

    // Confirm affected approval was invalidated/superseded in Review Center
    await page.goto("/reviews");
    const projectG2Card = page.locator(`[data-project-id="${projectId}"][data-gate="G2"]`);
    await expect(projectG2Card.first()).toBeVisible({ timeout: 10_000 });
    await expect(
      page
        .locator(
          `[data-project-id="${projectId}"][data-gate="G2"][data-status="invalidated"], [data-project-id="${projectId}"][data-gate="G2"][data-status="superseded"]`,
        )
        .first(),
    ).toBeVisible({ timeout: 10_000 });

    // Referenced dataset deletion refusal via UI
    await page.goto(`/projects/${projectId}/dataset`);
    await page
      .getByLabel("Danger Zone: controlled dataset deletion")
      .getByRole("checkbox")
      .click();
    await page.getByRole("button", { name: /Delete Dataset/i }).click();
    await expect(page.getByText(/DATASET_REFERENCED/i)).toBeVisible({ timeout: 10_000 });
  });

  test("E2E-LIF-03: deletes eligible synthetic dataset and preserves responsive zero-overflow layouts", async ({
    page,
  }) => {
    await page.goto("/projects/new");
    await page.getByLabel(/project name/i).fill("Phase 4.14 Eligible Delete E2E");
    await page.getByLabel(/business objective/i).fill("Verify controlled eligible deletion.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);
    const projectId = new URL(page.url()).pathname.split("/")[2]!;

    await page.goto(`/projects/${projectId}/dataset`);
    await page.locator('input[type="file"]').setInputFiles({
      name: "disposable.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("a,b\n1,2\n3,4\n", "utf-8"),
    });
    await page.getByRole("button", { name: /upload dataset/i }).click();
    await expect(page.getByText("disposable.csv").first()).toBeVisible({ timeout: 15_000 });

    // Check responsive zero horizontal overflow before deletion at 1440px, 768px, 375px
    for (const width of [1440, 768, 375]) {
      await page.setViewportSize({ width, height: 900 });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow, `horizontal overflow at ${width}px`).toBe(false);
    }

    await page.setViewportSize({ width: 1440, height: 900 });
    const delBtn = page.getByRole("button", { name: /Delete Dataset/i });
    await expect(delBtn).toBeDisabled();
    await page
      .getByLabel("Danger Zone: controlled dataset deletion")
      .getByRole("checkbox")
      .click();
    await expect(delBtn).toBeEnabled();
    await delBtn.click();

    await expect(page.getByText(/Dataset deleted and unshared artifacts removed/i)).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText(/No datasets uploaded yet/i)).toBeVisible({ timeout: 10_000 });
  });
});
