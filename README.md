# CloudForge

Guided architecture interview to reviewed design, estimate and Terraform / Ansible bundle.
The brief is in [`docs/BUILD_PROMPT.md`](docs/BUILD_PROMPT.md).

**Status:** all fourteen phases are built, and CI on GitHub passes every job ([Actions](https://github.com/mridungeorge/Cloudforge/actions)): lint and types, unit and API tests, the web app's type check, unit and browser tests, every golden design generated and validated in the sandbox on all three clouds, sign-up to a validated export, the Ansible roles converging twice with no change on the second run, the lab on kind, database migrations with row-level security, and the local Supabase tests. Three CI jobs pass without measuring anything until their secrets exist: `evals` replays offline without `NVIDIA_API_KEY` or `ANTHROPIC_API_KEY`, `infracost` skips without `INFRACOST_API_KEY`, and the weekly deploy proof is off until `DEPLOY_PROOF_ENABLED` and cloud accounts are set. Not yet passed: Phase 3's Infracost cross-check, Phase 4's live interviews and Phase 11's live AI targets, Phase 12's two weeks of real deployments and Phase 13's sign-offs (`docs/signoff.yaml`). No Terraform that CloudForge generates for a design has been applied to a real account. CloudForge itself runs on Google Cloud at https://cloudforge.georgemridun.dev (invite-only), deployed by [`deploy/gcp`](deploy/gcp/README.md): every push to `main` whose CI passes goes live. Every setting is listed in [`docs/CONFIG.md`](docs/CONFIG.md); open items are in `DECISIONS.md` and `docs/OPEN_ITEMS.md`.

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,research]"   # research: the worker's fetch library
pre-commit install
```

## Run the app

```powershell
python tasks.py dev                      # API on :8000
cd apps/web; pnpm install; pnpm dev      # UI on http://localhost:3000
# / is the landing page; /projects lists your designs
```

Web checks, from `apps/web`: `pnpm typecheck`, `pnpm test`, `pnpm e2e`.

## Chat

Set `ANTHROPIC_API_KEY` or `NVIDIA_API_KEY` in the shell that runs the API. Without either the chat
panel says it is unavailable and everything else works. With both, Anthropic is used; set
`CLOUDFORGE_LLM_PROVIDER=nvidia` (or `anthropic`) to choose. Model settings and budgets are in
`config/llm.yaml`; prompts are in `prompts/`.

NVIDIA's hosted API at build.nvidia.com is licensed for trials only. For production, run the same
models on a licensed endpoint (a self-hosted NIM or a partner) and set `NVIDIA_BASE_URL` to its
OpenAI-compatible address, for example `http://nim:8000/v1`, and enter that contract's token rates
under `prices` in `config/llm.yaml` so budgets work.

```powershell
# Set the key for your user once; open a new terminal afterwards. Never put it in a file here.
[Environment]::SetEnvironmentVariable("NVIDIA_API_KEY", "<your key>", "User")
```

`python tasks.py evals` runs the golden interviews and the fifty adversarial inputs: live when
credentials are set (this costs money), otherwise an offline replay that tests the harness and says
nothing about the model.

Every chat turn is first sorted by `intent_router`; off-topic and policy requests get a short
refusal without reaching the architect. The editor's **Assistant** button reads a pasted brief into
proposed requirements (each backed by a quoted sentence), runs an independent critique, or writes a
deep review on request. None of them changes the design until you accept a proposal.

The operations page at `/ops` shows cost per day, task and project, cache hit rate, tool error and
refusal rates, latency and alerts. Only emails listed in `CLOUDFORGE_OPERATORS` (comma separated)
can open it. `CLOUDFORGE_ASSIST_PER_HOUR` limits assistant calls per person (default 30).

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
| `db-rehearsal` | Back up, migrate, then restore and roll back in a throwaway Postgres (needs Docker) |
| `trace` | Write docs/TRACEABILITY.md from the tests and docs/signoff.yaml |
| `supabase-start`, `supabase-stop`, `supabase-test`, `dev-supabase` | Local Supabase (see Database and sign-in) |
| `lab-test` | Run each golden design's lab on kind: probe, zone drain, probe (see Local lab) |

## Blueprint

Every exported bundle has a `blueprint/` folder: `README.md` and `index.html` with ten sections
(context, diagrams, components, decisions, review, cost, availability, security, runbook, bundle),
built from the design and the engines. The diagrams are Archify JSON in `blueprint/diagrams/`;
the sandbox validates and renders each one, and a diagram that fails blocks the export like a
failed Terraform check. The rendered pages are added to the zip only after every step passed.
`blueprint/blueprint.pdf` holds the same document with the diagrams drawn on landscape pages.

## AI designs

A project can be a cloud design or an **AI design** (choose when creating it on `/projects`).
An AI design is drawn and edited at `/ai/<id>`: the same guided chat, then a canvas of AI
components (endpoints, models, retrievers, vector indexes, tools, agent loops, guardrails, eval
suites and others, 26 kinds) checked by its own engines. The brief is
[`docs/BUILD_PROMPT_AI.md`](docs/BUILD_PROMPT_AI.md) (requirements AFR-01 to AFR-16, ANFR-01 to
ANFR-06).

- **Lenses:** direct (Anthropic API), AWS, Azure and Google Cloud. Each gives a list-price cost
  estimate with a source per figure, context and latency budgets, and availability. A model with
  no published price shows as unpriced. Answer quality is not predicted: it comes from the
  design's eval suite, and a live run's result line can be pasted in as evidence.
- **Review and guidance:** 55 review rules with fixes; eight starting patterns; six priority
  profiles (which can raise severities but never switch a protection off); a library of design
  principles; and a learning path of lessons for the design.
- **Export:** a starter Python project (prompts, guardrails, evals, Anthropic SDK) and a
  blueprint, checked in the sandbox (`sandbox/ai_pipeline.sh`). Export is refused while high
  safety findings remain.
- **Hosting:** for an AWS, Azure or Google Cloud lens, **Host on the cloud** creates a linked
  cloud design to run the app.
- **MCP:** `get_ai_design`, `get_ai_evaluation` and `get_ai_learning_path`.

Offline checks: `python evals/ai_run.py` replays the AI interviews and adversarial cases.

Credits: the topic map and lesson links come from
[AI Engineering from Scratch](https://github.com/rohitg00/ai-engineering-from-scratch) (MIT).
The Agent team workspace pattern takes its idea from
[OpenBot](https://github.com/openbot-hub/openbot); OpenBot is under the PolyForm Noncommercial
licence, so none of its code or text is used here.

## Bundle versions

Every bundle has a `cloudforge.json` with the catalog and template versions it was built from and
a digest of each file. Keep it with the bundle. Later, **Compare with an earlier bundle** in the
export panel reads it and lists the upgrade notes between the two versions and the files that were
added, removed or changed. Notes per version are in `packages/catalog/upgrades.yaml`.

`python tasks.py render <design> <aws|azure|gcp> <folder>` writes a golden design's bundle to disk.
`.github/workflows/deploy-proof.yml` applies and destroys each golden design weekly once
`DEPLOY_PROOF_ENABLED` is set and capped sandbox accounts are connected (NFR-08; costs money).

## MCP server

Lets an MCP client such as Claude Code read projects and start generation. It signs in to a
running CloudForge API as you:

```
CLOUDFORGE_URL=http://127.0.0.1:8000 CLOUDFORGE_EMAIL=you@example.com CLOUDFORGE_PASSWORD=... \
  python -m cloudforge.mcp_server
```

Tools: `list_projects`, `get_design`, `get_cost`, `get_availability`, `get_findings` (read only),
`start_generation` and `generation_status`. Add it to a client as a stdio server with that command
and those variables. Plain http is refused except to localhost.

## Requirements and compliance

- docs/TRACEABILITY.md: each requirement in section 19 with the tests that cover it.
- docs/signoff.yaml: what a person still has to confirm, and what each item needs.
- docs/COMPLIANCE.md: where data is stored, the service key, and the Privacy Act mapping.

## Local lab

Every exported bundle has a `lab/` folder that runs the design on the user's machine with
Docker Compose or Kubernetes on kind. `lab/README.md` in a bundle explains it to the user;
CloudForge's servers never run it. In short:

- Compute and edge components run the stub image in `packages/catalog/lab/stub/`. Its `/probe`
  calls every dependency for real (a database row, a cache key, a queued message, an object)
  and returns the whole request path, nested.
- SQL and NoSQL run as PostgreSQL, with a primary and a standby that promotes itself when the
  design is multi-zone. Caches, queues and topics run as Valkey.
- kind gets one worker per zone, labelled `topology.kubernetes.io/zone`. Each edge in the design
  becomes a NetworkPolicy on top of a default deny.
- `lab.sh` runs the drills: `drain-zone`, `kill-instance`, `stop-db`, `block-edge`,
  `backup-drill`, and `load` (k6 at the design's peak rate).
- Passwords are made at `lab.sh up` and kept in the bundle's `.env`; none are in the bundle.
- Every probe, drill and load test adds a line to `lab-results.txt`. `./lab.sh results` prints
  them; paste them into the editor's Lab evidence panel and the next export adds a Lab evidence
  section to the blueprint. Only well-formed lines about the design are kept.

`make lab-test` needs Docker, [kind](https://kind.sigs.k8s.io/), kubectl and bash (Git Bash on
Windows). It runs one design at a time with `LAB_PROFILE=small` and takes about ten minutes.
The sandbox checks every lab with yamllint, `docker compose config`, kubeconform and `bash -n`.

## API

| Route | Does |
|-------|------|
| `GET /health` | Liveness |
| `GET /v1/ir/schema` | JSON Schema of the IR |
| `POST /v1/ir/normalize` | Parse an IR and return it in canonical form |
| `POST /v1/ir/validate` | Graph and catalog rules, with the node behind each issue |
| `GET /v1/catalog` | Kinds, regions and catalog version |
| `POST /v1/engines/evaluate` | Cost estimate, availability and design review for an IR |
| `POST /v1/engines/preview?node=ID` | The generated code entries for one node, for the inspector |
| `POST /v1/engines/simulate` | Path trace, failure drill and load scaling for the simulate panel |
| `/v1/auth/signup`, `login`, `logout`, `me` | Local accounts and sessions |
| `GET /v1/auth/options` | Whether sign-up is by invitation and password reset is offered (no sign-in) |
| `GET /v1/auth/me/export`, `DELETE /v1/auth/me` | Download all your data; delete your account |
| `POST /v1/auth/recover`, `reset` | Mail a reset link; set a new password from it |
| `/v1/auth/mfa`, `mfa/enroll`, `mfa/confirm`, `mfa/verify` | Two-step sign-in: status, set up, confirm, sign-in code; `DELETE` switches it off |
| `/v1/github/status`, `login`, `callback`, `repos` | Connect GitHub and list repositories the app can write to |
| `POST /v1/exports/{job}/github` | Push a validated bundle to a new branch, with a pull request |
| `/v1/projects/...` | Create, edit by operations, undo, redo, layouts, members, audit log |
| `POST /v1/projects/{id}/export` | Start validating a bundle (needs Docker and the sandbox image); `narrate=true` adds written section introductions |
| `GET /v1/exports/{job}`, `.../download` | Result, and the zip if every step passed |
| `GET, POST, DELETE /v1/projects/{id}/lab-evidence` | Lab results pasted back for the blueprint |
| `POST /v1/projects/{id}/bundle/diff` | Upgrade notes and changed files since an earlier bundle's `cloudforge.json` |
| `POST /v1/projects/{id}/priorities/preview`, `apply` | What a priority ranking would change, then accept it |
| `GET /v1/library` | The principles library |
| `POST /v1/projects/{id}/library/{entry}/preview`, `apply` | What one principle would change in a design, then apply it |
| `GET /v1/chat/status` | Whether chat is available |
| `GET, POST /v1/projects/{id}/chat` | History; one streamed architect turn |
| `POST /v1/projects/{id}/requirements/extract` | Proposed requirements from a pasted brief, with quotes |
| `POST /v1/projects/{id}/critique` | Independent critique of the current version |
| `POST /v1/projects/{id}/deep-review` | Written in-depth review on request |
| `GET /v1/ops/metrics` | Model cost, cache, errors, latency and alerts (operators only) |

Every route that touches a design needs a signed-in session, and other people's projects answer
"not found". Sign in at `/signin`. The first account also becomes owner of designs made before
sign-in existed.

Password reset is on the sign-in page and two-step sign-in (TOTP) on the Account page. With
Supabase, Supabase Auth sends the reset mail and runs the factors. With local accounts, set
`CLOUDFORGE_SMTP_HOST` (and `_PORT`, `_USER`, `_PASSWORD`, `CLOUDFORGE_MAIL_FROM`) to send reset
mail; `make dev` prints reset links to its console instead. `CLOUDFORGE_WEB_URL` is the address in
the links (default http://127.0.0.1:3000).

There is no email verification screen. Before putting it anywhere others can reach, serve it over
HTTPS, set `CLOUDFORGE_SECURE_COOKIES=1` and decide who may create accounts: anyone who can reach
the app can sign up.

### GitHub push

A bundle that passed validation can be pushed to a new branch with a pull request. Create a GitHub
App with Contents and Pull requests set to read and write, a callback URL of
`<CLOUDFORGE_WEB_URL>/api/v1/github/callback`, and "Expire user authorization tokens" on. Then set
`GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET` and `GITHUB_APP_SLUG` for the API. Install the
app on the repositories it may write to. People connect GitHub from the export panel; their token
stays in an HTTP-only cookie and is not stored.

## Database and sign-in

The API uses Supabase when `SUPABASE_URL`, `SUPABASE_ANON_KEY` and `SUPABASE_SERVICE_ROLE_KEY`
are set, a PostgreSQL database with the app's own accounts when `CLOUDFORGE_DATABASE_URL` is set
(Google Cloud uses this), and a local SQLite file with the app's own accounts otherwise. They do
not share data or accounts. The service key bypasses row level security: give it to the API only, never to
the web app, and never commit it.

### Local Supabase (Docker and Node.js)

```powershell
python tasks.py supabase-start   # start the stack and apply new migrations
python tasks.py dev-supabase     # API on :8000 using it
python tasks.py supabase-test    # API tests against it
python tasks.py supabase-stop    # stop it; data is kept
```

The keys are read from the running stack each time and written nowhere. Only Postgres, Auth, REST
and the gateway run, on ports 57321 (API) and 57322 (database); set `studio.enabled` in
`supabase/config.jsonc` for the dashboard (port 57323, more memory). The ports listen on all of
this machine's addresses, not only localhost, and local keys are not secrets, so stop the stack on
a network you do not trust.

### Server project (later)

1. Create the project in the Supabase dashboard. In Auth settings set a minimum password length of
   12 and choose whether sign-ups and email confirmation are on. All sign-in calls come from the
   API's address, so raise the per-address sign-in limit to suit.
2. In GitHub, create an environment `production-db` with a required reviewer and the secrets
   `SUPABASE_ACCESS_TOKEN`, `SUPABASE_PROJECT_REF` and `SUPABASE_DB_PASSWORD`.
3. Run the **Database deploy** workflow with *apply* unticked, read the list of migrations, then
   run it again ticked. It copies the schema only, not local data or accounts.
4. Give the deployed API the project's URL, anon key and service role key.

## Research worker

Reads provider pages and proposes changes; it never writes a price or SLA figure by itself.

```bash
python apps/workers/research_worker.py run     # fetch, compare, open review items
python apps/workers/research_worker.py list    # what is waiting
python apps/workers/research_worker.py apply   # write approved SLA changes, then bump the catalog
```

- It reads every SLA page cited in `packages/catalog/sla/`, plus the pages in
  `packages/catalog/research/sources.yaml`. Prices are never scraped.
- It fetches with Scrapling's plain HTTP fetcher from the allowed hosts only, obeys robots.txt,
  waits 10 s between requests to a host, says who it is, and never uses the browser or stealth
  fetchers. A page that blocks it becomes an "unreachable" item for a person to check.
- A changed SLA page goes to the `research_extract` model, which only picks the line that states
  each figure. The code reads the figure from that line, and the line must be on the page. The
  page text is data in the user message; the model has no tools.
- Reviewers named in `CLOUDFORGE_REVIEWERS` (emails, comma-separated) approve or reject items at
  `/v1/research/reviews`, or with `research_worker.py decide`. The queue is
  `CLOUDFORGE_RESEARCH_DB` (default `.data/research.db`).
- `docker compose -f apps/workers/research.compose.yaml up --build` runs it in a container with no
  route out except a proxy that only opens HTTPS tunnels to the allowed hosts.

## Prices

`python apps/workers/price_sync.py` refreshes AWS prices from the public bulk files (no credentials).
`--check` reports newer files and recipes that no longer match. Totals are list-price estimates in
USD, excluding tax, support plans and negotiated discounts.

`python apps/workers/price_sync.py --fx` fetches the European Central Bank's daily reference rates
and writes `packages/catalog/fx/usd.json`. With that file present, totals are also shown in AUD with
the rate, its date and its source; without it, only USD is shown. Use `--fx-file` for a downloaded
copy of the rate file.

On GitHub, `.github/workflows/price-sync.yml` does this every day. When prices changed, or the
committed ones are over 4 days old, it runs the tests and golden checks and opens one pull request
that lists what moved and what the reference designs cost before and after. Nothing is merged
automatically. Turn on "Allow GitHub Actions to create and approve pull requests" in the
repository settings. Google Cloud prices are refreshed only when the repository secret
`CLOUD_BILLING_API_KEY` is set.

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
