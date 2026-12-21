# Contributing to AnalystFlow AI

Thank you for your interest in **AnalystFlow AI** (`analystflow-ai`). This project is currently in active early development (pre-release local foundation and Phase 4 analytical/data-foundation work) and is **not yet production-ready**.

> **Status & Licensing Notice:** This project is licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Sagir Yasin Ahmed`). See [Third-Party Notices](THIRD_PARTY_NOTICES.md) for upstream dependency attributions. Note that this repository is still being prepared for public release and remains **private** until owner review is complete. Do not submit confidential, proprietary, or personal customer data in issues, discussions, or pull requests.

Please read the [Code of Conduct](CODE_OF_CONDUCT.md) and [Security Policy](SECURITY.md) before participating.

---

## 1. Guiding Principles & Protected Baselines

All contributions must respect the project's approved documentation and architectural boundaries:

1. **Approved baselines are authoritative:**
   - Phase 1 product baseline: [`docs/product/`](docs/product/PRD.md) (`PRD.md`, `MVP_SCOPE.md`, `REQUIREMENTS_REGISTER.md`, `ACCEPTANCE_CRITERIA.md`, `TRACEABILITY_MATRIX.md`).
   - Phase 2 technical architecture baseline: [`docs/architecture/`](docs/architecture/SYSTEM_ARCHITECTURE.md), [`docs/development/`](docs/development/DEVELOPMENT_GUIDELINES.md), and [`docs/decisions/`](docs/decisions/ARCHITECTURE_DECISIONS.md).
   - Do not silently edit, override, or weaken these `21` baseline documents in feature or fix pull requests. Raise conflicts or proposed changes in an issue first.
2. **Modular monolith boundaries:** Keep backend code under `backend/src/analystflow/` and frontend code under `frontend/src/`. Dependencies flow inward through typed interfaces and port/adapter boundaries.
3. **Deterministic computation & human governance:**
   - All analytical numbers and outputs must come from registered, typed, versioned backend tools (`namespace:tool_name`). Never permit arbitrary LLM-generated code execution, arbitrary SQL, shell access, or outbound network access from analytical workers.
   - Human-in-the-loop approval gates (`G1`–`G4`), backend ownership checks, and validation rules must never be weakened or bypassed. No AI self-approval or timeout auto-approval.
   - Uploaded original datasets (`V0`) are immutable; transformations and restorations must create new versioned artifacts.
4. **Honest status reporting:** Never present mocked endpoints, stubbed approvals, planned tests, or unverified features as working production capabilities. Reference exact requirement IDs (`FR-*`, `NFR-*`, `AI-*`, `HITL-*`, `ANA-*`, `UI-*`, `DEV-*`) and verification IDs (`UAT-*`, `BENCH-*`) without inventing IDs.

---

## 2. Local Development Setup

### Prerequisites
- **Python 3.13** with [`uv`](https://docs.astral.sh/uv/)
- **Node.js 24** with `npm`
- **Git**
- At least `10 GB` free disk space (lightweight local development requires **no** Docker, Redis, local PostgreSQL server, or local LLM)

### Backend Setup (`backend/`)
```powershell
cd backend
uv sync --locked
uv run --locked --no-python-downloads alembic upgrade head
uv run --locked --no-python-downloads python -m analystflow provision-dev-identity
uv run --locked --no-python-downloads python -m analystflow provision-dev-workspace
uv run --locked --no-python-downloads python -m analystflow
```

The backend runs on `http://127.0.0.1:8000` using a local development SQLite database outside Git (`%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db` on Windows).

### Frontend Setup (`frontend/`)
```powershell
cd frontend
npm ci
npm run dev
```

*(On Windows, set `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1` before `npm ci` if you want to reuse system Chrome/Edge instead of downloading Playwright's Chromium bundle.)*

The frontend runs on `http://127.0.0.1:3000`.

### Environment Configuration
Copy `.env.example` to an untracked `.env` only when custom local settings are needed. Never commit `.env` files, API keys, tokens, private keys, database files, or customer datasets. Keep mock AI (`AI_PROVIDER=mock`) as the default for local development and automated tests.

---

## 3. Making Changes

1. **Scope tightly:** Implement one focused change per pull request. Do not enable `Conditional V1` or `Later` features (such as predictive ML models or deferred analytical tools) without explicit maintainer approval.
2. **Branching:** Fork or create a short-lived feature branch from `main` (for example, `feat/short-description`, `fix/short-description`, or `docs/short-description`). Keep `main` stable.
3. **Commit hygiene:**
   - Use clear [Conventional Commits](https://www.conventionalcommits.org/) subjects (e.g., `feat:`, `fix:`, `test:`, `docs:`, `chore:`).
   - Consider configuring a GitHub noreply email (`git config user.email "<id>+<username>@users.noreply.github.com"`) if you prefer not to publish a personal email address in Git history.
4. **Dependencies:**
   - Add dependencies only when justified and compatible with the [MIT License](LICENSE) (permissive licenses preferred; disclose weak-copyleft licenses for review and update [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)).
   - Keep `backend/uv.lock` and `frontend/package-lock.json` deterministic and updated together with manifests.
   - Do not add heavy local-only downloads or infrastructure requirements.
5. **Data privacy & tests:**
   - Use only **synthetic, non-confidential datasets** in tests and fixtures (`benchmarks/`).
   - Every bug fix or critical edge case must include a regression test (`@pytest.mark.regression` on the backend where appropriate).
   - Never commit generated runtime files, SQLite databases, logs, or screenshots containing personal information.

---

## 4. Required Verification Before Opening a Pull Request

Run the applicable checks and include the exact observed commands and results in your PR description (do not claim tests passed if they were not run).

### Repository-Wide Hygiene & OpenAPI Contract (from repo root)
```powershell
python scripts/check_secrets.py
python scripts/export_openapi.py --check
git diff --check
```

### Backend Checks (from `backend/`)
```powershell
uv lock --check
uv run --locked --no-python-downloads ruff check . ../scripts
uv run --locked --no-python-downloads ruff format --check . ../scripts
uv run --locked --no-python-downloads pyright
uv run --locked --no-python-downloads pytest -v -m "not e2e" --cov=src/analystflow
uv run --locked --no-python-downloads pytest -m regression
uv run --no-sync python -m pip_audit --local --progress-spinner off
```

*(Backend coverage enforces a `>= 80%` branch coverage threshold via `backend/pyproject.toml`.)*

### Frontend Checks (from `frontend/`)
```powershell
npm run typecheck
npm run lint
npm run test
npm audit --audit-level=moderate
npm run build
npm run test:e2e
```

---

## 5. Pull Request Checklist

In your pull request description, please include:
- A concise summary of what changed and why.
- Relevant approved requirement IDs (`FR-*`, `NFR-*`, etc.) and verification IDs (`UAT-*`, `BENCH-*`), if applicable.
- Exact verification commands run, exit codes, and test counts.
- Confirmation that no secrets, credentials, personal data, or customer datasets were included.
- Any known limitations, deferred items, or follow-up work.
- Confirmation that no protected baseline documents (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`) were altered without explicit approval.

---

## 6. Reporting Bugs & Proposing Features

- **Bugs:** Open an issue with reproduction steps, environment details (OS, Python/Node versions), expected vs. actual behavior, and sanitized logs only.
- **Security vulnerabilities:** Do **not** open a public issue. Follow [`SECURITY.md`](SECURITY.md).
- **Feature proposals:** Check [`docs/product/MVP_SCOPE.md`](docs/product/MVP_SCOPE.md) first to see whether the capability is `Core MVP`, `Conditional V1`, or `Later`, then open an issue describing the use case and trade-offs.

For full engineering rules and testing standards, see [`docs/development/DEVELOPMENT_GUIDELINES.md`](docs/development/DEVELOPMENT_GUIDELINES.md) and [`docs/development/TESTING_STRATEGY.md`](docs/development/TESTING_STRATEGY.md).
