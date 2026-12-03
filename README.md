# CloudForge

Guided architecture interview to reviewed design, estimate and Terraform / Ansible bundle.
The brief is in [`docs/BUILD_PROMPT.md`](docs/BUILD_PROMPT.md).

**Status:** Phases 0, 1 and 2 of 14 pass their checks. Phase 3 (cost, availability and review engines, AWS only) is built, but its Infracost cross-check has not been run. The Phase 4 architect agent and chat are built and tested against a scripted model; its done-when check has not run against a real model. Terraform can be exported as a zip once it passes the validation pipeline (pulled forward from Phase 7). Phase 5: the three golden designs generate and pass the pipeline on AWS, Azure and Google Cloud; Google Cloud has no prices or SLA figures yet. Phase 6: designs with virtual machines also get an Ansible project that passes lint, and whose roles changed nothing on a second run in a test container (service tasks skipped there). Phase 7 is partly built: local sign-in, project members with owner, editor and viewer roles, an append-only audit log and rate limits. There is no Supabase sign-in, MFA, password reset or GitHub export yet. Phase 8 is partly built: six priority profiles with a preview before accepting; no principles library or blueprint export. Phases 9 to 13 are not built. The Terraform has passed static checks and mocked plans; it has never been applied to a real account.

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pre-commit install
```

## Run the app

```powershell
python tasks.py dev                      # API on :8000
cd apps/web; pnpm install; pnpm dev      # UI on http://localhost:3000
```

Web checks, from `apps/web`: `pnpm typecheck`, `pnpm test`, `pnpm e2e`.

## Chat

Set `ANTHROPIC_API_KEY` in the shell that runs the API. Without it the chat panel says it is
unavailable and everything else works. Model settings and budgets are in `config/llm.yaml`;
prompts are in `prompts/`.

`python tasks.py evals` runs the golden interviews: live when credentials are set (this costs
money), otherwise an offline replay that tests the harness and says nothing about the model.

## Commands

`make <target>` and `python tasks.py <target>` do the same thing.

| Target | Does |
|--------|------|
| `dev` | API on http://127.0.0.1:8000 (docs at `/docs`) |
| `test` | Unit and API tests |
| `lint` | ruff and mypy |
| `schemas` | Regenerate the committed JSON Schemas |
| `sandbox-build` | Build the toolchain image (needs Docker and network) |
| `golden` | Generate the golden designs and validate them in the sandbox |
| `snapshots` | Rewrite the generated-file snapshots |
| `evals` | Golden interviews (see Chat) |
| `db-test` | Apply migrations and RLS checks in a throwaway Postgres (needs Docker) |

## API

| Route | Does |
|-------|------|
| `GET /health` | Liveness |
| `GET /v1/ir/schema` | JSON Schema of the IR |
| `POST /v1/ir/normalize` | Parse an IR and return it in canonical form |
| `POST /v1/ir/validate` | Graph and catalog rules, with the node behind each issue |
| `GET /v1/catalog` | Kinds, regions and catalog version |
| `POST /v1/engines/evaluate` | Cost estimate, availability and design review for an IR |
| `/v1/auth/signup`, `login`, `logout`, `me` | Local accounts and sessions |
| `/v1/projects/...` | Create, edit by operations, undo, redo, layouts, members, audit log |
| `POST /v1/projects/{id}/export` | Start validating a bundle (needs Docker and the sandbox image) |
| `GET /v1/exports/{job}`, `.../download` | Result, and the zip if every step passed |
| `POST /v1/projects/{id}/priorities/preview`, `apply` | What a priority ranking would change, then accept it |
| `GET /v1/chat/status` | Whether chat is available |
| `GET, POST /v1/projects/{id}/chat` | History; one streamed architect turn |

Every route that touches a design needs a signed-in session, and other people's projects answer
"not found". Sign in at `/signin`. The first account also becomes owner of designs made before
sign-in existed.

Sign-in is local and interim: there is no email verification, password reset or MFA. Before putting
it anywhere others can reach, serve it over HTTPS, set `CLOUDFORGE_SECURE_COOKIES=1` and decide who
may create accounts: anyone who can reach the app can sign up.

## Prices

`python apps/workers/price_sync.py` refreshes AWS prices from the public bulk files (no credentials).
`--check` reports newer files and recipes that no longer match. Totals are list-price estimates in
USD, excluding tax, support plans and negotiated discounts.

## Layout

```
apps/api            IR models, validator, catalog loader, API, tests
apps/web            Next.js canvas; schema/ holds the IR JSON Schema
apps/workers        price sync
packages/catalog    kinds, regions, sizes, Terraform modules, policies, patterns, prices, rules
config, prompts     model settings and versioned prompts
evals               golden interviews, graders, scripted model
sandbox             toolchain image and pipeline script
supabase            migrations and database tests
```
