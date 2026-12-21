import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { expect, test } from "@playwright/test";

const BENCH_002_CSV = path.resolve(
  __dirname,
  "../../../benchmarks/fixtures/bench_002_quality_edge_cases.csv",
);

function createSyntheticXlsxFixture(targetPath: string): void {
  const venvPython = path.resolve(
    __dirname,
    process.platform === "win32"
      ? "../../../backend/.venv/Scripts/python.exe"
      : "../../../backend/.venv/bin/python",
  );
  const script = [
    "import openpyxl, sys",
    "wb = openpyxl.Workbook()",
    "ws0 = wb.active",
    "ws0.title = 'Summary'",
    "ws0.append(['note', 'value'])",
    "ws0.append(['synthetic_only', 1])",
    "ws1 = wb.create_sheet('Orders')",
    "ws1.append(['Synthetic Orders Export — Title Banner'])",
    "ws1.append(['order_id', 'region', 'amount_usd'])",
    "ws1.append(['ord_001', 'north', 120.5])",
    "ws1.append(['ord_002', 'south', 250.0])",
    "ws1.append(['ord_002', 'south', 250.0])",
    "ws1.append(['ord_003', 'north', 9900.0])",
    "wb.save(sys.argv[1])",
  ].join("; ");
  execFileSync(venvPython, ["-c", script, targetPath], { stdio: "pipe" });
}

test.describe("AnalystFlow AI Phase 4.6 Dataset & Profiling E2E", () => {
  test("E2E-DAT-01: uploads CSV via BFF, inspects version/schema, runs DuckDB profiling, and renders quality indicators", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/projects/new");

    // 1. Create a fresh project inside isolated ephemeral E2E database
    await page.getByLabel(/Project Name/i).fill("E2E Dataset Profiling Project");
    await page
      .getByLabel(/Business Objective/i)
      .fill("Verify full CSV upload, lineage, profiling job, and quality UI workflow.");
    await page.getByRole("button", { name: /Create Project/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]+/i, { timeout: 15_000 });

    // 2. Navigate to Dataset tab
    await page.getByRole("link", { name: "Dataset", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: /Upload Dataset \(Immutable V0 Original\)/i }),
    ).toBeVisible();

    // 3. Upload synthetic BENCH-002 CSV fixture through same-origin BFF
    await page.getByLabel("Dataset file").setInputFiles(BENCH_002_CSV);
    await page.getByRole("button", { name: /Upload Dataset/i }).click();
    await expect(page.getByText(/Uploaded bench_002_quality_edge_cases\.csv/i)).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText(/FR-DAT-006/)).toBeVisible();

    // 4. Schema tab (before profiling)
    await page.getByRole("tab", { name: "Schema" }).click();
    await expect(page.getByText("revenue_usd")).toBeVisible();
    await expect(page.getByText("Not profiled yet")).toBeVisible();

    // 5. Profile tab -> trigger durable 202 profiling job and wait for completion
    await page.getByRole("tab", { name: "Profile" }).click();
    await page.getByRole("button", { name: /Run Profiling/i }).click();
    await expect(page.getByText("succeeded")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/Distribution histogram/i).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/heuristic and not infallible/i)).toBeVisible();

    // Check attempt ledger
    await page.getByRole("button", { name: /View Attempts/i }).click();
    await expect(page.getByText(/#1 · token 2 · succeeded/)).toBeVisible();

    // 6. Data Quality tab -> verify BENCH-002 edge-case indicators
    await page.getByRole("tab", { name: "Data Quality" }).click();
    await expect(page.getByText("Data Quality Summary")).toBeVisible();
    await expect(page.getByText("DUPLICATE_ROWS")).toBeVisible();
    await expect(page.getByText("CONSTANT_COLUMN")).toBeVisible();
    await expect(page.getByText("OUTLIERS_IQR").first()).toBeVisible();

    // 7. Responsive overflow checks (desktop, tablet, mobile)
    for (const vp of [
      { width: 1440, height: 900 },
      { width: 768, height: 1024 },
      { width: 375, height: 812 },
    ]) {
      await page.setViewportSize(vp);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 1,
      );
      expect(overflow, `Unexpected horizontal overflow at ${vp.width}x${vp.height}`).toBe(false);
    }
  });

  test("E2E-DAT-02: uploads XLSX, selects worksheet with header row, materializes V1, profiles via DuckDB, and enforces live BFF security guards", async ({
    page,
    request,
    baseURL,
  }) => {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "analystflow-xlsx-e2e-"));
    const xlsxPath = path.join(tmpDir, "synthetic_orders.xlsx");
    createSyntheticXlsxFixture(xlsxPath);

    try {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto("/projects/new");

      // 1. Create project
      await page.getByLabel(/Project Name/i).fill("E2E XLSX Worksheet Project");
      await page
        .getByLabel(/Business Objective/i)
        .fill("Verify multi-sheet XLSX upload, worksheet selection, V1 Parquet, and profiling.");
      await page.getByRole("button", { name: /Create Project/i }).click();
      await page.waitForURL(/\/projects\/[0-9a-f-]+/i, { timeout: 15_000 });
      const projectId = page.url().match(/\/projects\/([0-9a-f-]+)/i)?.[1] ?? "";
      expect(projectId).toMatch(/^[0-9a-f-]{36}$/i);

      // 2. Live BFF upload security guards on this real server
      const originHeader = baseURL ?? "http://127.0.0.1:3000";
      const badAuth = await request.post(`/api/bff/v1/projects/${projectId}/datasets`, {
        headers: {
          Authorization: "Bearer forged-token",
          Origin: originHeader,
          "Content-Type": "multipart/form-data; boundary=x",
        },
        data: "--x--",
      });
      expect(badAuth.status()).toBe(401);

      const badCsrf = await request.post(`/api/bff/v1/projects/${projectId}/datasets`, {
        headers: {
          "Sec-Fetch-Site": "cross-site",
          "Content-Type": "multipart/form-data; boundary=x",
        },
        data: "--x--",
      });
      expect(badCsrf.status()).toBe(403);

      const badType = await request.post(`/api/bff/v1/projects/${projectId}/datasets`, {
        headers: {
          Origin: originHeader,
          "Content-Type": "application/json",
        },
        data: "{}",
      });
      expect(badType.status()).toBe(415);

      const badUuid = await request.get("/api/bff/v1/datasets/not-a-uuid/worksheets");
      expect(badUuid.status()).toBe(422);

      // 3. Upload XLSX through Dataset tab
      await page.getByRole("link", { name: "Dataset", exact: true }).click();
      await page.getByLabel("Dataset file").setInputFiles(xlsxPath);
      await page.getByRole("button", { name: /Upload Dataset/i }).click();
      await expect(page.getByText(/Uploaded synthetic_orders\.xlsx/i)).toBeVisible({
        timeout: 15_000,
      });
      await expect(page.getByText(/Select an XLSX worksheet below/i)).toBeVisible();
      await expect(page.getByText(/FR-DAT-006/)).toBeVisible();

      // 4. Inspect worksheets & select Orders with header row index 1
      await expect(page.getByRole("cell", { name: "Summary", exact: true })).toBeVisible({
        timeout: 15_000,
      });
      await expect(page.getByRole("cell", { name: "Orders", exact: true })).toBeVisible();
      await page.getByLabel("Select worksheet Orders").check();
      await page.getByLabel(/Header row index/i).fill("1");
      await page.getByRole("button", { name: /Confirm Worksheet & Ingest V1/i }).click();

      // 5. Verify V1 materialized row (4 rows x 3 columns) in Versions & Lineage table
      const v1Row = page
        .getByRole("row")
        .filter({ has: page.getByRole("cell", { name: /^V1\b/ }) })
        .filter({ has: page.getByRole("cell", { name: "4 × 3", exact: true }) });
      await expect(v1Row).toBeVisible({ timeout: 15_000 });

      // 6. Schema tab shows XLSX Orders columns before profiling
      await page.getByRole("tab", { name: "Schema" }).click();
      await expect(page.getByText("amount_usd")).toBeVisible();
      await expect(page.getByText("order_id")).toBeVisible();
      await expect(page.getByText("Not profiled yet")).toBeVisible();

      // 7. Run durable DuckDB profiling job
      await page.getByRole("tab", { name: "Profile" }).click();
      await page.getByRole("button", { name: /Run Profiling/i }).click();
      await expect(page.getByText("succeeded")).toBeVisible({ timeout: 20_000 });
      await expect(page.getByText(/heuristic and not infallible/i)).toBeVisible();

      // 8. Data Quality tab confirms duplicate row detection from Orders sheet
      await page.getByRole("tab", { name: "Data Quality" }).click();
      await expect(page.getByText("DUPLICATE_ROWS")).toBeVisible();
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });
});
