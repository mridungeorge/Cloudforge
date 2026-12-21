# Versions

Recorded 2026-12-03. Python packages are pinned in `pyproject.toml`; transitive packages are not
locked yet (needed for NFR-17).

| Tool | Version | Note |
|------|---------|------|
| Python | 3.12 | |
| FastAPI | 0.165.0 | |
| anthropic | 2.16.0 | |
| LangGraph | 1.2.25 | |
| Pydantic | 2.14.4 | |
| PyYAML | 6.0.4 | |
| Uvicorn | 0.55.0 | |
| psycopg, with its binary and pool extras | 3.3.10 | PostgreSQL store; pool 3.3.4 when installed |
| pytest | 9.2.0 | |
| ruff | 0.17.6 | |
| mypy | 2.4.1 | |
| jsonschema | 4.26.0 | |
| httpx | 0.29.0 | dev only; Starlette's test client warns that it wants `httpx2` |
| pre-commit | 4.7.0 | |
| PostgreSQL image | `postgres:17-alpine` | tag only, not pinned by digest |
| actions/checkout | v7 | |
| actions/setup-python | v7 | |
| Node.js | 24 | |
| pnpm | 11.25.0 | |
| Next.js / React | 16.4.6 / 19.3.1 | |
| @xyflow/react | 12.12.1 | |
| gsap | 3.15.1 | landing page scroll story; standard no-charge licence |
| elkjs / html-to-image | 0.12.2 / 1.11.13 | |
| three / @react-three/fiber / @react-three/drei | 0.187.0 / 9.8.2 / 10.7.9 | 3D view; @types/three 0.187.0 |
| TypeScript / Tailwind | 5.9.3 / 4.3.5 | |
| Vitest / Playwright | 5.1.2 / 1.65.2 | |
| actions/setup-node | v7 | |
| Catalog | 0.32.0 | `packages/catalog/VERSION` (AI domain added at 0.32.0) |
| Sandbox `/opt/aitools` | ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, PyYAML 6.0.4, types-PyYAML 6.0.12.20261122 | checks generated AI projects; image not rebuilt in this session |
| Docker CLI in the API image | 29.10.2 | `docker:29.10.2-cli`, for export validation on the VM |
| Caddy | 2.11.9 | HTTPS on the Google Cloud VM |
| Web image base | `node:24-bookworm-slim` | tag only, not pinned by digest |
| Docker Engine on the VM | latest from Docker's apt repository | not pinned; security updates install automatically |
| google-github-actions/auth | v3 | |
| actions/upload-artifact | v7 | eval results from CI |
| Terraform (Google Cloud project) | 1.17.3 in CI; 1.9 or later accepted in Cloud Shell | `deploy/gcp/terraform` |
| Terraform provider hashicorp/google | ~> 8.12 | latest 8.12.0 on 2026-12-21 |
| Terraform provider hashicorp/random | ~> 3.9 | makes the database password; latest 3.9.1 on 2026-12-21 |
| Cloud SQL | PostgreSQL 17 | same major version as the test image |
| anthropic (generated AI starter) | 2.16.0 | pinned in `packages/templates/ai/project` |

## Models (`config/llm.yaml`)

`claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, `claude-fable-5-2`. Prompts: `architect_turn.v2`, `ai_architect_turn.v2`, `intent_router.v3`.
Not yet confirmed against the Models API: no credentials here.

## Sandbox image (`sandbox/Dockerfile`)

| Tool | Version | Note |
|------|---------|------|
| Terraform | 1.17.3 | current line at build time; the brief names 1.16 |
| OpenTofu | 1.13.11 | |
| TFLint / aws / azurerm / google rulesets | 0.66.0 / 0.50.0 / 0.33.0 / 0.41.0 | |
| Checkov | 3.4.14 | |
| Trivy | 0.77.0 | embedded checks only (no network in the sandbox) |
| Conftest | 0.71.1 | |
| Infracost CLI | image `infracost/infracost:ci-0.10` | Apache-2.0 CLI. Prices come from Infracost's Cloud Pricing API (free key, or self-hosted); confirm its terms before production use |
| Gitleaks | 8.30.1 | |
| Providers aws / azurerm / google / google-beta / random / archive | 6.74.0 / 5.15.0 / 8.12.0 / 8.12.0 / 3.9.1 / 2.8.1 | resolved from the mirror at build time |
| Base image | `python:3.12-slim-bookworm` | tag only, not pinned by digest |

| Tool | Version | Note |
|------|---------|------|
| ansible-core / ansible-lint / yamllint | 2.21.7 / 26.11.1 / 1.38.0 | own virtual environment in the sandbox |
| ansible.posix / community.general | 2.2.2 / 14.1.0 | in the sandbox |
| amazon.aws / azure.azcollection / google.cloud | 12.1.0 / 4.3.0 / 1.16.0 | pinned in exported `requirements.yml`; not installed or exercised here |
| Docker Compose (standalone) / kubeconform | 2.39.2 / 0.7.0 | in the sandbox, checked against the release checksums |
| Kubernetes JSON schemas | v1.35.0 standalone-strict | yannh/kubernetes-json-schema at commit e62c03bd, nine kinds baked into the sandbox |
| Node.js | 26.14.0 (LTS) | in the sandbox for Archify, checked against the release's SHASUMS256.txt; needs libatomic1 |
| Archify | 3.3.4 | tt-a1i/archify release archive, SHA-256 9ac25e8c0ba117020df18227cdece47050c71cc63e1af3a11eaba4ec0f47ca87 (commit 0bca221f); four schemas copied into `packages/catalog/archify` |

## Research worker

| Package | Version | Note |
|------|---------|------|
| scrapling[fetchers] | 0.5.2 | BSD-3-Clause; plain HTTP fetcher only, `scrapling install` not run |
| curl_cffi / protego | 0.17.0 / 0.7.0 | installed with Scrapling; robots.txt parsing |
| Worker image base | `python:3.12.12-slim-bookworm` | |

## Local lab

| Image or tool | Version | Note |
|------|---------|------|
| Converge test machine | `ubuntu:24.04` with systemd, ansible-core 2.21.7 | sandbox/converge/Dockerfile; same collections as the sandbox |
| kind / node image | 0.33.0 / `kindest/node:v1.35.0` | kind is installed by the user; CI checks its sha256 |
| Stub base image | `python:3.12.12-slim-bookworm` | with psycopg[binary] 3.3.9 and redis 8.2.0 |
| PostgreSQL / Valkey | `postgres:17.7-alpine` / `valkey/valkey:8.1.4-alpine` | stand-ins for databases, caches, queues and topics |
| Prometheus / Grafana / k6 | `prom/prometheus:v3.8.0` / `grafana/grafana:12.3.0` / `grafana/k6:1.4.2` | full profile and load test |

Image tags are pinned but not by digest.

## Local Supabase

Supabase CLI 3.5.0 (run with npx, pinned in tasks.py and the deploy workflow), Postgres 17.
