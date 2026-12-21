"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Bot,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  useSessionWorkspace,
  type BackendAvailabilityKind,
} from "@/components/providers/app-providers";
import { AiAnalystPanel } from "@/components/shell/ai-analyst-panel";
import {
  getRouteHeading,
  isNavItemActive,
  PRIMARY_NAV_ITEMS,
} from "@/components/shell/nav-config";
import { Button } from "@/components/ui/button";
import { StatusLabel, type StatusTone } from "@/components/ui/status-label";
import { appConfig } from "@/config/app";

export interface AppShellProps {
  readonly children: ReactNode;
  readonly defaultSidebarCollapsed?: boolean;
  readonly defaultAiPanelOpen?: boolean;
}

function getAvailabilityBadge(availability: BackendAvailabilityKind): {
  tone: StatusTone;
  label: string;
} {
  switch (availability) {
    case "foundation_ready":
      return { tone: "info", label: "Local Foundation Ready" };
    case "not_ready":
      return { tone: "warning", label: "Foundation Not Ready" };
    case "unreachable":
      return { tone: "critical", label: "Backend Unreachable" };
    case "checking":
    default:
      return { tone: "neutral", label: "Checking Backend" };
  }
}

export function AppShell({
  children,
  defaultSidebarCollapsed = false,
  defaultAiPanelOpen = false,
}: AppShellProps) {
  const pathname = usePathname() || "/";
  const [sidebarCollapsed, setSidebarCollapsed] = useState(defaultSidebarCollapsed);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [aiPanelOpen, setAiPanelOpen] = useState(defaultAiPanelOpen);
  const mobileTriggerRef = useRef<HTMLButtonElement>(null);
  const mobileCloseRef = useRef<HTMLButtonElement>(null);
  const wasMobileNavOpenRef = useRef(false);

  const { availability, me, meLoading, meError, workspace, workspaceError } = useSessionWorkspace();

  useEffect(() => {
    if (mobileNavOpen) {
      wasMobileNavOpenRef.current = true;
      mobileCloseRef.current?.focus();
    } else if (wasMobileNavOpenRef.current) {
      wasMobileNavOpenRef.current = false;
      mobileTriggerRef.current?.focus();
    }
  }, [mobileNavOpen]);

  useEffect(() => {
    if (!mobileNavOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMobileNavOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileNavOpen]);

  const activeRouteLabel = getRouteHeading(pathname);
  const availabilityBadge = getAvailabilityBadge(availability);

  const identityLabel = meLoading
    ? "Resolving Identity..."
    : me
      ? `${me.display_name} (Local Dev)`
      : meError
        ? "Identity Unavailable"
        : "Local Dev Context";

  const workspaceSubtitle = workspace
    ? `${workspace.name} (${workspace.status})`
    : workspaceError
      ? "Workspace unavailable"
      : "No active workspace resolved";

  return (
    <div className="foundation-grid-bg flex min-h-screen flex-col bg-[var(--color-bg-primary)] text-[var(--color-text-primary)]">
      {/* Top Bar (~56px target) */}
      <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between gap-3 border-b border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)]/95 px-3 backdrop-blur-sm sm:px-5">
        <div className="flex min-w-0 items-center gap-2.5">
          {/* Mobile menu trigger */}
          <button
            ref={mobileTriggerRef}
            type="button"
            aria-label={mobileNavOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={mobileNavOpen}
            aria-controls="mobile-navigation-drawer"
            onClick={() => setMobileNavOpen((prev) => !prev)}
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-[var(--color-text-secondary)] transition-colors hover:bg-[var(--color-interactive-hover)] hover:text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-focus-ring)] lg:hidden"
          >
            {mobileNavOpen ? (
              <X aria-hidden="true" className="h-4 w-4" />
            ) : (
              <Menu aria-hidden="true" className="h-4 w-4" />
            )}
          </button>

          {/* Desktop sidebar collapse toggle */}
          <Button
            variant="ghost"
            size="sm"
            aria-label={sidebarCollapsed ? "Expand navigation sidebar" : "Collapse navigation sidebar"}
            aria-expanded={!sidebarCollapsed}
            aria-controls="primary-sidebar"
            onClick={() => setSidebarCollapsed((prev) => !prev)}
            className="hidden h-9 w-9 p-0 lg:inline-flex"
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen aria-hidden="true" className="h-4 w-4" />
            ) : (
              <PanelLeftClose aria-hidden="true" className="h-4 w-4" />
            )}
          </Button>

          <Link
            href="/overview"
            className="flex min-w-0 items-center gap-2.5 rounded-md px-1 py-0.5 focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
          >
            <span
              aria-hidden="true"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[var(--color-accent-primary)]/40 bg-[var(--color-accent-primary)]/15 text-[var(--color-accent-primary)]"
            >
              <ShieldCheck className="h-4 w-4" />
            </span>
            <span className="truncate text-sm font-semibold tracking-tight text-[var(--color-text-primary)]">
              {appConfig.name}
            </span>
          </Link>

          <span
            aria-hidden="true"
            className="hidden text-[var(--color-border-strong)] sm:inline"
          >
            /
          </span>
          <span className="hidden truncate text-xs font-medium text-[var(--color-text-secondary)] sm:inline">
            {activeRouteLabel}
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <div className="hidden md:inline-flex">
            <StatusLabel tone={availabilityBadge.tone} label={availabilityBadge.label} />
          </div>

          <span
            title="Local loopback development identity only — hosted login is not implemented"
            className="hidden items-center gap-1.5 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2.5 py-1 text-xs text-[var(--color-text-secondary)] xl:inline-flex"
          >
            <Terminal aria-hidden="true" className="h-3.5 w-3.5 text-[var(--color-text-muted)]" />
            <span className="max-w-[200px] truncate">{identityLabel}</span>
          </span>

          <Button
            variant={aiPanelOpen ? "primary" : "secondary"}
            size="sm"
            aria-label={aiPanelOpen ? "Close AI Analyst panel" : "Open AI Analyst panel"}
            aria-expanded={aiPanelOpen}
            aria-controls="ai-analyst-panel"
            onClick={() => setAiPanelOpen((prev) => !prev)}
            className="h-9 px-3"
          >
            <Bot aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span className="hidden sm:inline">AI Analyst</span>
          </Button>
        </div>
      </header>

      {/* Three-region body: Sidebar + Center + AI Panel */}
      <div className="relative flex min-h-0 flex-1">
        {/* Desktop Persistent Navigation Sidebar (~232px / collapsed ~68px) */}
        <aside
          id="primary-sidebar"
          aria-label="Workspace sidebar"
          className={`hidden shrink-0 flex-col justify-between border-r border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)]/90 transition-[width] duration-150 lg:flex ${
            sidebarCollapsed ? "w-[68px]" : "w-[232px]"
          }`}
        >
          <nav aria-label="Primary navigation" className="space-y-1 p-2.5">
            {PRIMARY_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = isNavItemActive(pathname, item);
              return (
                <Link
                  key={item.id}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  title={sidebarCollapsed ? item.label : undefined}
                  className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                    active
                      ? "border border-[var(--color-accent-primary)]/40 bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                      : "border border-transparent text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)] hover:text-[var(--color-text-primary)]"
                  } ${sidebarCollapsed ? "justify-center px-2" : ""}`}
                >
                  <Icon
                    aria-hidden="true"
                    className={`h-4 w-4 shrink-0 ${
                      active ? "text-[var(--color-accent-primary)]" : "text-[var(--color-text-muted)]"
                    }`}
                  />
                  {!sidebarCollapsed ? <span className="truncate">{item.label}</span> : null}
                </Link>
              );
            })}
          </nav>

          {!sidebarCollapsed ? (
            <div className="border-t border-[var(--color-border-subtle)] p-3.5 text-xs">
              <p className="truncate font-medium text-[var(--color-text-secondary)]">
                {workspaceSubtitle}
              </p>
              <p className="mt-1 text-[var(--color-text-muted)]">
                BFF Same-Origin • Local Dev Mode
              </p>
            </div>
          ) : null}
        </aside>

        {/* Mobile / Tablet Navigation Drawer */}
        {mobileNavOpen ? (
          <div
            className="fixed inset-0 z-40 flex bg-black/65 lg:hidden"
            onClick={(event) => {
              if (event.target === event.currentTarget) {
                setMobileNavOpen(false);
              }
            }}
          >
            <aside
              id="mobile-navigation-drawer"
              role="dialog"
              aria-modal="true"
              aria-label="Mobile navigation drawer"
              className="flex h-full w-64 flex-col justify-between border-r border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] p-3 shadow-2xl"
            >
              <div>
                <div className="mb-3 flex items-center justify-between border-b border-[var(--color-border-subtle)] pb-2.5">
                  <span className="text-sm font-semibold text-[var(--color-text-primary)]">
                    Navigation
                  </span>
                  <button
                    ref={mobileCloseRef}
                    type="button"
                    aria-label="Close navigation drawer"
                    onClick={() => setMobileNavOpen(false)}
                    className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[var(--color-text-secondary)] transition-colors hover:bg-[var(--color-interactive-hover)] hover:text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-focus-ring)]"
                  >
                    <X aria-hidden="true" className="h-4 w-4" />
                  </button>
                </div>

                <nav aria-label="Mobile primary navigation" className="space-y-1">
                  {PRIMARY_NAV_ITEMS.map((item) => {
                    const Icon = item.icon;
                    const active = isNavItemActive(pathname, item);
                    return (
                      <Link
                        key={item.id}
                        href={item.href}
                        aria-current={active ? "page" : undefined}
                        onClick={() => setMobileNavOpen(false)}
                        className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium ${
                          active
                            ? "border border-[var(--color-accent-primary)]/40 bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                            : "text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)]"
                        }`}
                      >
                        <Icon aria-hidden="true" className="h-4 w-4 shrink-0" />
                        <span>{item.label}</span>
                      </Link>
                    );
                  })}
                </nav>
              </div>

              <div className="border-t border-[var(--color-border-subtle)] pt-3 text-xs text-[var(--color-text-muted)]">
                <p className="truncate font-medium text-[var(--color-text-secondary)]">
                  {identityLabel}
                </p>
                <p className="mt-1 truncate">{workspaceSubtitle}</p>
              </div>
            </aside>
          </div>
        ) : null}

        {/* Central Analytical Work Area */}
        <div className="flex min-w-0 flex-1 flex-col">
          <main
            id="main-content"
            className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 lg:px-8"
          >
            {children}
          </main>

          <footer className="border-t border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)]/75 px-4 py-3 text-xs text-[var(--color-text-muted)] sm:px-6">
            <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2">
              <span>
                {appConfig.name} — {appConfig.tagline}
              </span>
              <span>Local BFF Integration • Analytics, Worker & Hosted Auth Pending</span>
            </div>
          </footer>
        </div>

        {/* Collapsible AI Analyst Panel */}
        <AiAnalystPanel open={aiPanelOpen} onClose={() => setAiPanelOpen(false)} />
      </div>
    </div>
  );
}
