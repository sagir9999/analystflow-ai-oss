# Third-Party Notices & License Attributions

**AnalystFlow AI** (`analystflow-ai`) is licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Sagir Yasin Ahmed`).

This repository distributes source code only and does **not** vendor Python virtual environments (`.venv/`) or Node.js packages (`node_modules/`). All third-party dependencies are installed from locked manifests (`backend/uv.lock` and `frontend/package-lock.json`) and remain subject to their respective upstream licenses and copyright notices.

> **Audit Scope:** Versions and licenses below reflect the locked local environment updated on `2027-01-02` (`100` third-party Python distributions including Phase 5.3 LangGraph, Phase 6.3 `scipy==1.18.1`, and Phase 6.5a `scikit-learn==1.10.0` with its `4` transitive dependencies; and `544` locked npm entries). Zero strong-copyleft (`GPL`/`AGPL`), source-available (`SSPL`/`BUSL`), non-commercial, or unknown licenses were found. Remaining future dependencies (`statsmodels`, etc.) must be audited before addition.

---

## 1. Notable Attribution & Weak-Copyleft Notices

| Ecosystem | Package | Locked Version | License | Scope | Compliance & Attribution Notes |
| --- | --- | --- | --- | --- | --- |
| **Python** | `certifi` | `2026.11.20` | `MPL-2.0` | Transitive runtime (`httpcore`, `httpx`, `requests`) | File-level weak copyleft. Compatible with MIT when used unmodified as a separate dependency. Upstream source and license text are available via PyPI / `certifi`. |
| **Python** | `meteorjson` | `3.13.0` | `MPL-2.0 AND (Apache-2.0 OR MIT)` | Transitive runtime (`langgraph-checkpoint-sqlite`) | File-level weak copyleft option alongside permissive terms. Compatible with MIT when used unmodified as a separate dependency. |
| **Node.js** | `caniuse-lite` | `1.0.30001832` | `CC-BY-4.0` | Transitive runtime (`next` toolchain) | Attribution required for redistributed bundles: data sourced from [Can I Use](https://caniuse.com/) (`caniuse-lite` by Andrey Sitnik / Fyrd). |
| **Node.js** | `axe-core` | `4.14.1` | `MPL-2.0` | Transitive dev-only (`eslint-plugin-jsx-a11y`) | File-level weak copyleft; development linting only. Not bundled in production runtime output. |
| **Node.js** | `lightningcss` *(+ 11 platform binaries)* | `1.33.0` | `MPL-2.0` | Transitive dev-only (`@tailwindcss/node`, `vite`) | File-level weak copyleft; build/dev tooling only. Compatible with MIT when unmodified. |
| **Node.js** | `@img/sharp-libvips-*` *(10 platform pkgs)*, `@img/sharp-win32-*` *(3 pkgs)*, `@img/sharp-wasm32` | `1.3.5` / `0.35.6` | `LGPL-3.0-or-later` *(compound with `Apache-2.0` / `MIT`)* | Optional transitive (`next` → `sharp`) | Source-only GitHub distribution does **not** ship `sharp` or `libvips` binaries. If future Docker images, installers, or redistributed binaries bundle `sharp`/`libvips`, LGPL-3.0 notice, dynamic-linking/relinking, and source-availability obligations apply. |

---

## 2. Direct Python Backend Dependencies (`backend/pyproject.toml`, `backend/uv.lock`)

| Package | Version | License |
| --- | --- | --- |
| `alembic` | `1.20.1` | MIT |
| `defusedxml` | `0.7.1` | Python Software Foundation License (`PSF`) |
| `duckdb` | `2.0.1` | MIT |
| `fastapi` | `0.165.2` | MIT |
| `httpx` | `0.29.0` | BSD-3-Clause |
| `langgraph` | `1.3.6` | MIT |
| `langgraph-checkpoint-sqlite` | `3.2.0` | MIT |
| `numpy` | `2.5.5` | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` |
| `openpyxl` | `3.1.5` | MIT |
| `pandas` | `3.1.2` | BSD-3-Clause |
| `pydantic` | `2.14.4` | MIT |
| `pydantic-settings` | `2.16.4` | MIT |
| `python-multipart` | `0.0.34` | Apache-2.0 |
| `scikit-learn` | `1.10.0` | BSD-3-Clause |
| `scipy` | `1.18.1` | BSD-3-Clause |
| `sqlalchemy` | `2.1.10` | MIT |
| `structlog` | `26.1.0` | `MIT OR Apache-2.0` |
| `uvicorn` | `0.56.0` | BSD-3-Clause |

*Development-only Python dependencies (`pip-audit==2.10.1`, `pyright==1.1.414`, `pytest==9.2.0`, `pytest-cov==7.1.0`, `ruff==0.17.6`) are licensed under `Apache-2.0` or `MIT`.*

*Transitive Python summary (`100` third-party packages total): `98` permissive (`MIT`, `BSD-2-Clause`, `BSD-3-Clause`, `Apache-2.0`, `PSF-2.0`, `0BSD`, `CC0-1.0`, `Zlib`) and `2` weak-copyleft (`certifi` `MPL-2.0`, `meteorjson` `MPL-2.0 AND (Apache-2.0 OR MIT)`). `scipy==1.18.1` (`BSD-3-Clause`) introduces zero additional transitive dependencies beyond `numpy==2.5.5`. `scikit-learn==1.10.0` (`BSD-3-Clause`) adds `4` permissive transitive dependencies: `joblib==1.6.0` (`BSD-3-Clause`), `cloudpickle==3.1.3` (`BSD-3-Clause`, via `joblib`), `narwhals==2.31.0` (`MIT`), and `threadpoolctl==3.8.0` (`BSD-3-Clause`); `pickle`/`cloudpickle`/`joblib` model serialization is strictly disabled in AnalystFlow AI. `sqlite-vec==0.1.9` (`MIT OR Apache-2.0`) is installed solely as an unavoidable transitive dependency of `langgraph-checkpoint-sqlite==3.2.0`; vector storage, similarity search, embeddings, and SQLite vector extensions are NOT initialized or used.*

---

## 3. Direct Frontend Dependencies (`frontend/package.json`, `frontend/package-lock.json`)

### Runtime / Production-Listed Direct Dependencies
| Package | Version | License |
| --- | --- | --- |
| `@playwright/test` *(test runner; listed in `dependencies`)* | `1.65.2` | Apache-2.0 |
| `@tanstack/react-query` | `5.108.7` | MIT |
| `@types/react` | `19.3.3` | MIT |
| `lucide-react` | `1.89.0` | ISC |
| `next` | `16.5.1` | MIT |
| `react` | `19.3.1` | MIT |
| `react-dom` | `19.3.1` | MIT |

### Development Direct Dependencies
| Package | Version | License |
| --- | --- | --- |
| `@tailwindcss/postcss` | `4.3.5` | MIT |
| `@testing-library/dom` | `10.4.2` | MIT |
| `@testing-library/jest-dom` | `8.0.0` | MIT |
| `@testing-library/react` | `16.3.3` | MIT |
| `@types/node` | `24.19.4` | MIT |
| `@types/react-dom` | `19.3.0` | MIT |
| `@vitejs/plugin-react` | `6.3.1` | MIT |
| `eslint` | `9.39.5` | MIT |
| `eslint-config-next` | `16.5.1` | MIT |
| `jsdom` | `31.0.1` | MIT |
| `tailwindcss` | `4.3.5` | MIT |
| `typescript` | `5.9.3` | Apache-2.0 |
| `vite` | `8.4.2` | MIT |
| `vitest` | `5.1.2` | MIT |

*Transitive npm license distribution (`544` locked entries total): `MIT` (`438`), `Apache-2.0` (`40`), `ISC` (`18`), `MPL-2.0` (`13`, dev-only), `LGPL-3.0-or-later` (`10`, optional `sharp-libvips`), `BSD-2-Clause` (`9`), `BlueOak-1.0.0` (`4` — `@isaacs/nonrecursive-glob-match`, `graceful-fs`, `lru-cache`, `minimatch`), `Apache-2.0 AND LGPL-3.0-or-later` (`3`, optional `sharp-win32`), `BSD-3-Clause` (`3`), `0BSD` (`2` — `tslib`), `Apache-2.0 AND LGPL-3.0-or-later AND MIT` (`1`, optional `sharp-wasm32`), `Python-2.0` (`1` — `argparse`), `CC-BY-4.0` (`1` — `caniuse-lite`), `CC0-1.0` (`1` — `language-subtag-registry`).*

---

## 4. Non-Code Attributions

- [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) is adapted from the [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct.html), version 2.1.

---

## 5. Notice Maintenance

Whenever dependencies are added or upgraded in `backend/uv.lock` or `frontend/package-lock.json`, re-verify licenses before release and update this file accordingly.
