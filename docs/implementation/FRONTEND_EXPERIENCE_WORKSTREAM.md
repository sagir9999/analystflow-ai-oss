# AnalystFlow AI — Frontend Experience Enhancement Workstream (Phase A Registered)

> **Document Classification:** Non-baseline Frontend Experience Enhancement track registration (separate from the `21` approved Phase 1/2 baseline documents, formally approved Phase 3 closure records, and numbered Core MVP backend/analytical implementation phases).
> **Approval Status:** **Approved in principle (`2026-12-16`) — Execution Deferred** (no frontend files modified and no dependencies installed during Phase 4.2).

---

## 1. Authorized Scope & Architectural Constraints

1. **Zero-Dependency First Approach (`0 B` added to `package.json`):**
   - Approve selective zero-dependency React Bits-inspired TypeScript + Tailwind v4 UI patterns (`SpotlightCard` radial pointer hover using CSS custom properties, static-first bounded ambient grid/dot hero backdrop on `/` entry only).
   - Approve lightweight CSS/Tailwind transitions (`150–200 ms`) for the existing three-panel `AppShell` sidebar collapse, tablet drawer, and collapsible `AiAnalystPanel`.
   - Approve explicit JavaScript `useReducedMotion` support alongside existing `@media (prefers-reduced-motion: reduce)` rules in `frontend/src/app/globals.css`, plus `IntersectionObserver` and `document.visibilityState` offscreen canvas pausing and static CSS fallbacks.
2. **Deferred & Rejected Technologies:**
   - **Deferred:** `gsap` (`@gsap/react`) and `lenis` are deferred until a dedicated public-facing marketing landing page is explicitly planned outside the analytical workspace shell.
   - **Rejected:** `vanta`, `three` (`@types/three`), `motion` / `framer-motion` (duplicate engine), `SplitText`/`BlurText` kinetic text fragmentation on operational text, and `CountUp` on numerical/statistical outputs are rejected for the core analytical workspace (`16 GB RAM`, WCAG 2.2 AA `NFR-UX-005`/`006`, `ANA-013`, `UI-016` protection).
3. **Preserved Boundaries & Sequencing Priority:**
   - Completing, validating, and finalizing **Phase 4.2** (and proceeding through authorized numbered phases) takes strict priority.
   - No `frontend/` files, BFF routes, backend API schemas, or `package.json`/`package-lock.json` dependencies are modified at this stage.
   - All existing `#0B1120` dark-first semantic tokens, WCAG 2.2 AA contrast targets, `NFR-UX-003` honest loading states, and `NFR-UX-009` visible warning rules remain mandatory.

---

## 2. Registered Candidate File Targets (Pending Explicit Execution Authorization)

When explicitly scheduled and authorized in a dedicated future frontend workstream increment:
- **New files:** `frontend/src/lib/motion/use-reduced-motion.ts`, `frontend/src/components/overview/entry-ambient-grid.tsx` (lazy-loaded via `next/dynamic(..., { ssr: false })` on `/` entry hero only), `frontend/tests/motion-accessibility.test.tsx`.
- **Target updates:** `frontend/src/app/globals.css`, `frontend/src/components/ui/card.tsx`, `frontend/src/components/overview/overview-view.tsx`, `frontend/src/components/shell/app-shell.tsx`, `frontend/src/components/shell/ai-analyst-panel.tsx`.
- **Entry gates:** Must pass `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build`, Playwright responsive/reduced-motion E2E (`1440×900`, `768×1024`, `375×812`), `npm audit --audit-level=moderate`, and `scripts/check_secrets.py`.
