# Versions

Recorded 2026-12-03. Python packages are pinned in `pyproject.toml`; transitive packages are not
locked yet (needed for NFR-17).

| Tool | Version | Note |
|------|---------|------|
| Python | 3.12 | |
| FastAPI | 0.165.0 | |
| Pydantic | 2.14.4 | |
| PyYAML | 6.0.4 | |
| Uvicorn | 0.55.0 | |
| pytest | 9.2.0 | |
| ruff | 0.17.6 | |
| mypy | 2.4.1 | |
| jsonschema | 4.26.0 | dev only |
| httpx | 0.29.0 | dev only; Starlette's test client warns that it wants `httpx2` |
| pre-commit | 4.7.0 | |
| PostgreSQL image | `postgres:17-alpine` | tag only, not pinned by digest |
| actions/checkout | v7 | |
| actions/setup-python | v7 | |
| Node.js | 24 | |
| pnpm | 11.25.0 | |
| Next.js / React | 16.4.6 / 19.3.1 | |
| @xyflow/react | 12.12.1 | |
| elkjs / html-to-image | 0.12.2 / 1.11.13 | |
| TypeScript / Tailwind | 5.9.3 / 4.3.5 | |
| Vitest / Playwright | 5.1.2 / 1.65.2 | |
| actions/setup-node | v7 | |
| Catalog | 0.1.0 | `packages/catalog/VERSION` |

Terraform, OpenTofu, scanners and Ansible are pinned when the sandbox image is built (Phase 2).
