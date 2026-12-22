import { expect, test } from "@playwright/test";

test.describe("AnalystFlow AI Phase 4.15 Controlled Project Deletion E2E", () => {
  test("E2E-PRJ-DEL-01: deletes an eligible empty project after explicit confirmation and persists after reload", async ({
    page,
  }) => {
    await page.goto("/projects/new");
    const projName = `Phase 4.15 Delete Me ${Date.now()}`;
    await page.getByLabel(/project name/i).fill(projName);
    await page.getByLabel(/business objective/i).fill("Verify controlled project deletion flow.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);

    const deletePanel = page.getByLabel("Danger Zone: controlled project deletion");
    const deleteBtn = deletePanel.getByRole("button", { name: /delete project/i });
    await expect(deleteBtn).toBeDisabled();

    await deletePanel.getByRole("checkbox").check();
    await expect(deleteBtn).toBeEnabled();
    await deleteBtn.click();

    await page.waitForURL(/\/projects$/);
    await expect(page.getByText(projName)).toHaveCount(0);

    await page.reload();
    await expect(page.getByText(projName)).toHaveCount(0);
  });

  test("E2E-PRJ-DEL-02: blocks deleting a referenced project and keeps the user on the project page", async ({
    page,
  }) => {
    await page.goto("/projects/new");
    const projName = `Phase 4.15 Referenced ${Date.now()}`;
    await page.getByLabel(/project name/i).fill(projName);
    await page.getByLabel(/business objective/i).fill("Verify PROJECT_REFERENCED conflict.");
    await page.getByRole("button", { name: /create project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}\/analyst/);
    const projectUrl = page.url();
    const projectId = new URL(projectUrl).pathname.split("/")[2]!;
    const origin = new URL(projectUrl).origin;

    const wfResp = await page.request.post(`/api/bff/v1/projects/${projectId}/workflows`, {
      headers: {
        Origin: origin,
        "Content-Type": "application/json",
        "Idempotency-Key": `p415-wf-${Date.now()}`,
      },
      data: {},
    });
    expect(wfResp.status()).toBe(201);

    const deletePanel = page.getByLabel("Danger Zone: controlled project deletion");
    await deletePanel.getByRole("checkbox").check();
    await deletePanel.getByRole("button", { name: /delete project/i }).click();

    await expect(deletePanel.getByRole("alert")).toContainText("PROJECT_REFERENCED");
    await expect(page).toHaveURL(projectUrl);

    for (const width of [1440, 768, 375]) {
      await page.setViewportSize({ width, height: 900 });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 1,
      );
      expect(overflow).toBe(false);
    }
  });
});
