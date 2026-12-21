import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ReportsPage from "@/app/reports/page";
import ReviewCenterPage from "@/app/reviews/page";
import SettingsPage from "@/app/settings/page";
import { AppProviders } from "@/components/providers/app-providers";
import { AppShell } from "@/components/shell/app-shell";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

let mockedPathname = "/projects";

vi.mock("next/navigation", () => ({
  usePathname: () => mockedPathname,
}));

describe("Application Shell, Navigation, AI Panel & Deferred Sections (UI-002 / UI-004 / UI-019)", () => {
  beforeEach(() => {
    mockedPathname = "/projects";
  });

  it("renders persistent primary navigation and highlights the active route", () => {
    render(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <div>Shell content</div>
        </AppShell>
      </AppProviders>,
    );

    const primaryNav = screen.getByRole("navigation", { name: "Primary navigation" });
    for (const label of ["Overview", "Projects", "Review Center", "Reports", "Settings"]) {
      expect(within(primaryNav).getByRole("link", { name: label })).toBeInTheDocument();
    }

    expect(within(primaryNav).getByRole("link", { name: "Projects" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(primaryNav).getByRole("link", { name: "Overview" })).not.toHaveAttribute(
      "aria-current",
    );
  });

  it("toggles desktop sidebar collapse/expansion and mobile drawer with focus restoration", () => {
    render(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <div>Shell content</div>
        </AppShell>
      </AppProviders>,
    );

    const sidebarToggle = screen.getByRole("button", { name: "Collapse navigation sidebar" });
    expect(sidebarToggle).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(sidebarToggle);
    expect(
      screen.getByRole("button", { name: "Expand navigation sidebar" }),
    ).toHaveAttribute("aria-expanded", "false");

    const mobileToggle = screen.getByRole("button", { name: "Open navigation menu" });
    expect(mobileToggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(mobileToggle);
    expect(screen.getByRole("navigation", { name: "Mobile primary navigation" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close navigation drawer" })).toHaveFocus();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(
      screen.queryByRole("navigation", { name: "Mobile primary navigation" }),
    ).not.toBeInTheDocument();
    expect(mobileToggle).toHaveFocus();
  });

  it("expands and collapses AI Analyst panel with honest not-connected status and no fake chat", () => {
    render(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <div>Shell content</div>
        </AppShell>
      </AppProviders>,
    );

    const openBtn = screen.getByRole("button", { name: "Open AI Analyst panel" });
    expect(openBtn).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("complementary", { name: "AI Analyst panel" })).not.toBeInTheDocument();

    fireEvent.click(openBtn);
    const panel = screen.getByRole("complementary", { name: "AI Analyst panel" });
    expect(panel).toBeInTheDocument();
    expect(within(panel).getByRole("heading", { level: 2, name: "AI Analyst" })).toBeInTheDocument();
    expect(within(panel).getByText("Not connected")).toBeInTheDocument();
    expect(within(panel).getByText("Assistant Messaging Unavailable")).toBeInTheDocument();
    expect(within(panel).queryByRole("textbox")).not.toBeInTheDocument();

    fireEvent.click(within(panel).getByRole("button", { name: "Collapse AI Analyst panel" }));
    expect(screen.queryByRole("complementary", { name: "AI Analyst panel" })).not.toBeInTheDocument();
  });

  it("renders Review Center, Reports, and Settings honestly without fabricated records or actions", () => {
    mockedPathname = "/reviews";
    const { rerender } = render(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <ReviewCenterPage />
        </AppShell>
      </AppProviders>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Review Center" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve|Reject/i })).not.toBeInTheDocument();

    mockedPathname = "/reports";
    rerender(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <ReportsPage />
        </AppShell>
      </AppProviders>,
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Reports & Analysis Passports" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Download|Publish/i })).not.toBeInTheDocument();

    mockedPathname = "/settings";
    rerender(
      <AppProviders useLiveSession={false}>
        <AppShell>
          <SettingsPage />
        </AppShell>
      </AppProviders>,
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Settings & Development Context" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/\$0\.|\d+ tokens/i)).not.toBeInTheDocument();
  });

  it("supports accessible dialog Escape dismissal and focus restoration", () => {
    function DialogHarness() {
      const [open, setOpen] = useState(false);
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Trigger Modal
          </button>
          <ConfirmDialog
            open={open}
            title="Boundary Notice"
            description="Confirm scope boundaries."
            onClose={() => setOpen(false)}
          />
        </div>
      );
    }

    render(<DialogHarness />);
    const trigger = screen.getByRole("button", { name: "Trigger Modal" });
    trigger.focus();
    fireEvent.click(trigger);

    const dialog = screen.getByRole("dialog", { name: "Boundary Notice" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    fireEvent.keyDown(window, { key: "Escape" });

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});
