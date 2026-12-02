# CloudForge

Guided architecture interview to reviewed design, estimate and Terraform / Ansible bundle.
The brief is in [`docs/BUILD_PROMPT.md`](docs/BUILD_PROMPT.md).

**Status:** Phase 0 (skeleton) of 14. There is no UI, storage, pricing, agent or code generation yet.

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pre-commit install
```

## Commands

`make <target>` and `python tasks.py <target>` do the same thing.

| Target | Does |
|--------|------|
| `dev` | API on http://127.0.0.1:8000 (docs at `/docs`) |
| `test` | Unit and API tests |
| `lint` | ruff and mypy |
| `schemas` | Regenerate the committed JSON Schemas |
| `db-test` | Apply migrations and RLS checks in a throwaway Postgres (needs Docker) |

## API

| Route | Does |
|-------|------|
| `GET /health` | Liveness |
| `GET /v1/ir/schema` | JSON Schema of the IR |
| `POST /v1/ir/normalize` | Parse an IR and return it in canonical form |
| `POST /v1/ir/validate` | Graph and catalog rules, with the node behind each issue |
| `GET /v1/catalog` | Kinds, regions and catalog version |

The API has no authentication yet (Phase 7). Run it locally only.

## Layout

```
apps/api            IR models, validator, catalog loader, API, tests
apps/web/schema     IR JSON Schema for the frontend
packages/catalog    kinds, regions and their schemas
supabase            migrations and database tests
```
