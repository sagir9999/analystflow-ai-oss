import type { LucideIcon } from "lucide-react";
import {
  FileSpreadsheet,
  FolderKanban,
  LayoutDashboard,
  Settings,
  ShieldCheck,
} from "lucide-react";

export interface PrimaryNavItem {
  readonly id: "overview" | "projects" | "reviews" | "reports" | "settings";
  readonly label: string;
  readonly href: string;
  readonly icon: LucideIcon;
  readonly description: string;
}

export const PRIMARY_NAV_ITEMS: readonly PrimaryNavItem[] = [
  {
    id: "overview",
    label: "Overview",
    href: "/overview",
    icon: LayoutDashboard,
    description: "Workspace entry and module readiness",
  },
  {
    id: "projects",
    label: "Projects",
    href: "/projects",
    icon: FolderKanban,
    description: "Analytical project scopes and objectives",
  },
  {
    id: "reviews",
    label: "Review Center",
    href: "/reviews",
    icon: ShieldCheck,
    description: "Mandatory human approval gates (G1–G4)",
  },
  {
    id: "reports",
    label: "Reports",
    href: "/reports",
    icon: FileSpreadsheet,
    description: "Evidence-linked reports and Analysis Passports",
  },
  {
    id: "settings",
    label: "Settings",
    href: "/settings",
    icon: Settings,
    description: "Development context and runtime boundaries",
  },
] as const;

export function isNavItemActive(pathname: string, item: PrimaryNavItem): boolean {
  if (item.href === "/overview") {
    return pathname === "/" || pathname === "/overview";
  }
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}

export function getRouteHeading(pathname: string): string {
  if (pathname === "/" || pathname === "/overview") return "Overview";
  if (pathname === "/projects/new") return "New Project";
  if (pathname.startsWith("/projects/")) return "Project Workspace";
  const matched = PRIMARY_NAV_ITEMS.find((item) => isNavItemActive(pathname, item));
  return matched?.label ?? "Workspace Shell";
}
