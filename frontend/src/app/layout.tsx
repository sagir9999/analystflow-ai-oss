import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AppProviders } from "@/components/providers/app-providers";
import { AppShell } from "@/components/shell/app-shell";
import { appConfig } from "@/config/app";
import "./globals.css";

export const metadata: Metadata = {
  title: `${appConfig.name} — ${appConfig.tagline}`,
  description:
    "AnalystFlow AI governed analytical workspace shell for deterministic analytics with human-in-the-loop governance.",
};

interface RootLayoutProps {
  readonly children: ReactNode;
}

export default function RootLayout({ children }: RootLayoutProps) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-[var(--color-bg-primary)] text-[var(--color-text-primary)] antialiased">
        <a href="#main-content" className="skip-link">
          Skip to main content
        </a>
        <AppProviders>
          <AppShell>{children}</AppShell>
        </AppProviders>
      </body>
    </html>
  );
}
