/**
 * Typed frontend contracts aligned strictly with backend `domain/workspace_project.py`.
 *
 * Phase 3.8 defines these types without live backend API transport or synthetic data caches.
 */

export const PROJECT_DOMAINS = [
  { value: "general", label: "General Analytics", description: "Cross-functional exploratory and descriptive analytics." },
  { value: "sales", label: "Sales Performance", description: "Revenue, conversion, funnel, and channel tracking." },
  { value: "profitability", label: "Profitability & Margin", description: "Cost drivers, unit economics, and margin analysis." },
  { value: "finance", label: "Financial Reporting", description: "Cash flow, expense structure, and fiscal trends." },
  { value: "survey", label: "Survey & Research", description: "Respondent breakdown and structured questionnaire metrics." },
  { value: "churn", label: "Customer Churn", description: "Retention cohorts and attrition risk indicators." },
  { value: "segmentation", label: "Segmentation", description: "Cohort grouping and customer attribute profiles." },
  { value: "forecasting", label: "Forecasting", description: "Time-horizon planning and baseline demand views." },
  { value: "inventory", label: "Inventory Operations", description: "Stock levels, turnover velocity, and replenishment signals." },
] as const;

export type ProjectDomain = (typeof PROJECT_DOMAINS)[number]["value"];
export type ProjectStatus = "draft" | "active" | "deleted";

export const PROJECT_NAME_MAX_LENGTH = 160;
export const PROJECT_OBJECTIVE_MAX_LENGTH = 2000;
export const PROJECT_DESCRIPTION_MAX_LENGTH = 4000;

export interface ProjectRecord {
  readonly id: string;
  readonly workspace_id: string;
  readonly name: string;
  readonly business_objective: string;
  readonly description: string | null;
  readonly domain: ProjectDomain;
  readonly status: ProjectStatus;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface ProjectCreatePayload {
  readonly name: string;
  readonly business_objective: string;
  readonly description: string | null;
  readonly domain: ProjectDomain;
}

export type BackendViewState = "not-connected" | "loading" | "empty" | "populated" | "error";

export interface ProjectSectionDefinition {
  readonly slug: "analyst" | "dataset" | "analysis" | "workflow" | "validation" | "insights" | "history";
  readonly label: string;
  readonly summary: string;
}

export const PROJECT_SECTIONS: readonly ProjectSectionDefinition[] = [
  {
    slug: "analyst",
    label: "AI Analyst",
    summary: "Objective interpretation and governed analytical plan proposals.",
  },
  {
    slug: "dataset",
    label: "Dataset",
    summary: "Immutable V0 uploads, XLSX worksheet selection, profiling, and V1+ lineage.",
  },
  {
    slug: "analysis",
    label: "Analysis",
    summary: "Deterministic execution through versioned, allowlisted analytical tools.",
  },
  {
    slug: "workflow",
    label: "Workflow",
    summary: "Backend-owned durable run states, durable jobs, and safe controls.",
  },
  {
    slug: "validation",
    label: "Validation",
    summary: "Data quality, numerical checks, non-waivable critical gates, and caveats.",
  },
  {
    slug: "insights",
    label: "Insights",
    summary: "Evidence-linked findings, structured metrics, and accessible chart alternatives.",
  },
  {
    slug: "history",
    label: "History",
    summary: "Append-oriented project audit trail, gate decisions, and version lineage.",
  },
] as const;

export type ProjectSectionSlug = ProjectSectionDefinition["slug"];

export function isValidProjectSectionSlug(value: string): value is ProjectSectionSlug {
  return PROJECT_SECTIONS.some((section) => section.slug === value);
}

export function getProjectDomainLabel(domain: ProjectDomain): string {
  return PROJECT_DOMAINS.find((item) => item.value === domain)?.label ?? domain;
}
