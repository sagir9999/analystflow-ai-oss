import fs from "node:fs";
import path from "node:path";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import HomePage from "@/app/page";
import { AppProviders } from "@/components/providers/app-providers";
import { AppShell } from "@/components/shell/app-shell";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
}));

describe("AnalystFlow AI Overview Entry & Design Tokens (UI-001 / NFR-UX-001)", () => {
  it("renders product identity, tagline, and honest backend-bound status", () => {
    render(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <HomePage />
        </AppShell>
      </AppProviders>,
    );

    expect(
      screen.getByRole("heading", { level: 1, name: "AnalystFlow AI" }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText(/Autonomous Analytics\. Human Governance\./).length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("Checking Backend").length).toBeGreaterThanOrEqual(1);
  });

  it("renders the four Core MVP workspace summary areas honestly without fake live counts", () => {
    render(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <HomePage />
        </AppShell>
      </AppProviders>,
    );

    expect(
      screen.getByRole("heading", { level: 2, name: "Workspace Summary Areas" }),
    ).toBeInTheDocument();

    for (const area of [
      "Projects",
      "Review Center (Gates G1–G4)",
      "Datasets & Lineage",
      "Reports & Passports",
    ]) {
      expect(screen.getByRole("heading", { level: 3, name: area })).toBeVisible();
    }

    expect(screen.getAllByText("Not connected")).toHaveLength(3);
    expect(screen.getAllByText("Live data: Unavailable")).toHaveLength(3);
  });

  it("avoids misleading live-connection indicators or fake logout/approval controls", () => {
    render(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <HomePage />
        </AppShell>
      </AppProviders>,
    );

    expect(screen.queryByText(/Live Backend Connected/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Pending Approvals:\s*\d+/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Sign out|Log out/i })).not.toBeInTheDocument();
  });

  it("uses accessible semantic landmarks and valid heading hierarchy", () => {
    render(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <HomePage />
        </AppShell>
      </AppProviders>,
    );

    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Primary navigation" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();

    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getAllByRole("heading", { level: 2 })).toHaveLength(2);
    expect(screen.getAllByRole("heading", { level: 3 })).toHaveLength(4);
  });

  it("defines approved dark-theme CSS tokens in globals.css without remote fonts", () => {
    const cssPath = path.resolve(__dirname, "../src/app/globals.css");
    const css = fs.readFileSync(cssPath, "utf8");

    const expectedTokens = [
      "--color-bg-primary: #0B1120;",
      "--color-bg-surface: #111827;",
      "--color-border-subtle: #334155;",
      "--color-accent-primary: #6366F1;",
      "--color-accent-ai: #8B5CF6;",
      "--color-text-primary: #F8FAFC;",
      "--color-status-success: #10B981;",
      "--color-status-warning: #F59E0B;",
      "--color-status-critical: #EF4444;",
    ];

    for (const token of expectedTokens) {
      expect(css).toContain(token);
    }

    expect(css).not.toMatch(/fonts\.googleapis\.com|fonts\.gstatic\.com/);
  });
});
