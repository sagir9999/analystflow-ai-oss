# Security Policy

## Project Security Status

> **Important:** **AnalystFlow AI is currently in early pre-release development and is NOT ready for production deployment or untrusted multi-tenant exposure.**
>
> - Production and staging startup **intentionally fails closed** when local development authentication (`development_loopback`) or local SQLite storage is configured.
> - Hosted OIDC authentication, session revocation, hosted PostgreSQL/object storage, encryption at rest for local SQLite, and OS-level worker isolation (`SEC-OS-01`) are **not yet implemented**.
> - Do not upload confidential, regulated, or real customer datasets to local development instances unless you understand and accept those limitations.

For the full planned security architecture, see [`docs/architecture/SECURITY_ARCHITECTURE.md`](docs/architecture/SECURITY_ARCHITECTURE.md).

---

## Supported Versions

Because AnalystFlow AI has not yet published a stable release (`V1.0`), only the latest commit on the `main` branch receives security fixes.

| Version / Branch | Supported |
| --- | --- |
| `main` (pre-release development, package `0.1.0`) | Yes (best effort) |
| Older commits / archived snapshots | No |

---

## Reporting a Vulnerability

**Please do NOT report security vulnerabilities through public GitHub issues, discussions, or pull requests.**

Report suspected vulnerabilities privately using either:

1. **GitHub Private Vulnerability Reporting** *(preferred disclosure channel)*:
   `https://github.com/sagir9999/analystflow-ai-oss/security/advisories/new`
2. **Project Security Email** *(fallback if Private Vulnerability Reporting is unavailable)*:
   `analystflowai@gmail.com`

### What to Include
To help us assess and reproduce the issue safely, please include:
- A clear description of the vulnerability and potential impact.
- Affected files, endpoints, or commit SHA.
- Minimal reproduction steps using **synthetic, non-confidential data only**.
- Any suggested remediation or mitigation, if known.

### Disclosure & Response Expectations
Because this is currently an independently maintained pre-release project, response times are **best-effort targets, not contractual SLAs**:
- **Initial acknowledgment:** target within `7` days.
- **Triage & assessment:** target within `14` days.
- **Coordinated disclosure:** please allow reasonable time for a fix and verification before publishing vulnerability details.

We do not currently operate a paid bug bounty program.

---

## Security Scope & Out-of-Scope Notes

### In Scope
- Authentication/authorization bypasses, tenant or workspace isolation flaws, or SSRF/CSRF vulnerabilities in the FastAPI backend or Next.js BFF (`/api/bff/*`).
- Path traversal, symlink/reparse-point escapes, or file-overwrite vulnerabilities in local filesystem storage (`analystflow.storage`) or dataset ingestion (`analystflow.services.tabular_ingestion`).
- ZIP-bomb, XML/XXE, macro (`vbaProject`), or resource-exhaustion issues in CSV/XLSX ingestion or DuckDB profiling.
- Accidental leakage of secrets, credentials, raw dataset rows, or sensitive PII indicators in logs, API responses, or error payloads (`ProblemDetails`).
- Any path that permits arbitrary code execution, arbitrary SQL execution, shell access, or outbound network access from analytical components.
- Dependency vulnerabilities with demonstrated exploitability in this codebase.

### Generally Out of Scope (Known Pre-Release Limitations)
- Absence of hosted OIDC/Auth0 login, session revocation, TLS termination, or production PostgreSQL RLS (documented as not yet implemented; production startup fails closed).
- Lack of encryption at rest in the local development SQLite file (`%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db`).
- Local loopback trust boundaries against other privileged processes running on the same developer workstation.
- Missing OS-level cgroup / Windows Job Object worker sandboxing (`SEC-OS-01`, tracked as deferred work).
- Theoretical vulnerabilities requiring physical access to an unlocked developer machine.

---

## Security Design Guardrails

- **No arbitrary code execution:** Analytical operations execute strictly through registered, typed, versioned tools (`namespace:tool_name`).
- **Fail-closed production posture:** Hosted/production settings reject `development_loopback` authentication and local SQLite storage at startup.
- **Deny-by-default tenant isolation:** Ownership is enforced server-side against persisted workspace and project rows; cross-tenant lookups return `404`.
- **BFF & loopback protections:** Next.js BFF routes validate loopback backend origins, enforce `Origin`/`Referer`/`Sec-Fetch-Site` checks, strip untrusted identity headers (`Authorization`, `Cookie`, `X-User-ID`, `X-Workspace-ID`, `X-Role`, `X-Forwarded-*`), and set `Cache-Control: no-store`.
- **Immutable originals & secret hygiene:** Uploaded `V0` datasets are preserved immutably; structured logs redact sensitive keys; `scripts/check_secrets.py`, `pip-audit`, and `npm audit` run in CI.

---

## Handling Sensitive Data & Credentials

- Never commit `.env` files, private keys, tokens, credentials, local SQLite databases, or real customer datasets.
- Run `python scripts/check_secrets.py` before committing.
- If a credential is accidentally committed, **revoke and rotate it immediately** at the provider before rewriting history or opening a remediation issue.
