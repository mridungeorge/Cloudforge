# Configuration

Every setting CloudForge reads, all from environment variables of the process named. Nothing is
read from a `.env` file, and no key belongs in this repository. Model settings (models, budgets,
token prices) are in `config/llm.yaml`, not here.

With nothing set, `python tasks.py dev` gives a working API on a local SQLite file: sign-in,
projects, the canvas, estimates for AWS and Azure, review and the library. Chat, export, mail and
GitHub push each need the settings below.

## What each feature needs

| Feature | Needs |
|---|---|
| Web app from `tasks.py dev`, web check in `tasks.py lint`, browser tests | `pnpm` on the PATH (`corepack enable`) and `pnpm install` in `apps/web`. Without pnpm, `dev` starts the API only and `lint` skips the web type check. |
| Export (zip or GitHub) | Docker running and the sandbox image (`python tasks.py sandbox-build`). Without them an export ends as failed. |
| Chat, assistant, critique, deep review, written blueprint intros | `ANTHROPIC_API_KEY` or `NVIDIA_API_KEY` |
| Password reset mail on local accounts | `CLOUDFORGE_SMTP_HOST`, or `CLOUDFORGE_MAIL=log` in development |
| GitHub push | `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`, `GITHUB_APP_SLUG` |
| Operations page `/ops` | `CLOUDFORGE_OPERATORS` |
| Research review queue | `CLOUDFORGE_REVIEWERS` |
| Supabase database and sign-in | `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` |
| Infracost cross-check | `INFRACOST_API_KEY`, Docker |

## API

### Model provider

| Setting | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Key for Anthropic. `ANTHROPIC_AUTH_TOKEN` or `ANTHROPIC_PROFILE` also count as Anthropic credentials. |
| `NVIDIA_API_KEY` | none | Key for NVIDIA's OpenAI-compatible API. The hosted API is licensed for trials only. |
| `NVIDIA_BASE_URL` | `https://integrate.api.nvidia.com/v1` | A licensed endpoint (self-hosted NIM or a partner) for production. |
| `CLOUDFORGE_LLM_PROVIDER` | `auto` (from `config/llm.yaml`) | `anthropic` or `nvidia`. `auto` uses Anthropic when it has credentials, otherwise NVIDIA when its key is set. |
| `CLOUDFORGE_LLM_CONFIG` | `config/llm.yaml` | Path to another model settings file. |

### Storage and sign-in

| Setting | Default | Meaning |
|---|---|---|
| `SUPABASE_URL` | none | When set, Supabase holds the data and sign-in; both keys below are then required or the API will not start. |
| `SUPABASE_ANON_KEY` | none | Supabase anonymous key. |
| `SUPABASE_SERVICE_ROLE_KEY` | none | Supabase service key. Server side only. |
| `CLOUDFORGE_DATABASE_URL` | none | PostgreSQL address, such as `postgresql://user:password@host/db?sslmode=verify-ca&sslrootcert=ca.pem`. Used when `SUPABASE_URL` is not set; the tables are made at start. |
| `CLOUDFORGE_DB` | `.data/cloudforge.db` | SQLite file used when neither of the above is set. |
| `CLOUDFORGE_SECURE_COOKIES` | off | `1` marks the session cookie secure when the API itself is reached over plain HTTP behind an HTTPS proxy. |
| `CLOUDFORGE_WEB_URL` | `http://127.0.0.1:3000` | Public address of the web app, used in password reset links. |

### Mail (local accounts only; Supabase sends its own)

| Setting | Default | Meaning |
|---|---|---|
| `CLOUDFORGE_SMTP_HOST` | none | SMTP server, used with STARTTLS. |
| `CLOUDFORGE_SMTP_PORT` | `587` | |
| `CLOUDFORGE_SMTP_USER`, `CLOUDFORGE_SMTP_PASSWORD` | none | Sign-in for the SMTP server, when it needs one. |
| `CLOUDFORGE_MAIL_FROM` | `CloudForge <no-reply@localhost>` | Sender. |
| `CLOUDFORGE_MAIL` | none | `log` writes each message to the API log. Development only: the log then holds a working reset link. `tasks.py dev` sets it. |

With neither `CLOUDFORGE_SMTP_HOST` nor `CLOUDFORGE_MAIL=log`, no mail is sent and a warning is logged.

### People and limits

| Setting | Default | Meaning |
|---|---|---|
| `CLOUDFORGE_INVITE_ONLY` | off | `1` lets only the addresses in `CLOUDFORGE_INVITED` create an account; with no list, nobody can. Existing accounts still sign in. The Google Cloud VM sets it. |
| `CLOUDFORGE_INVITED` | none | Comma-separated emails. Addresses are not verified, so ask each person to sign up promptly. |
| `CLOUDFORGE_OPERATORS` | none | Comma-separated emails that may open `/ops`. |
| `CLOUDFORGE_REVIEWERS` | none | Comma-separated emails that may see and decide research review items. |
| `CLOUDFORGE_EXPORTS_PER_HOUR` | `20` | Per person. |
| `CLOUDFORGE_CHAT_PER_HOUR` | `120` | Per person. |
| `CLOUDFORGE_LOGINS_PER_HOUR` | `30` | By address and email. |
| `CLOUDFORGE_ASSIST_PER_HOUR` | `30` | Per person. |
| `CLOUDFORGE_LAB_PASTES_PER_HOUR` | `30` | Per person. |
| `CLOUDFORGE_ENGINE_RUNS_PER_HOUR` | `1200` | Per person. Cost, availability and review runs; suggestions, design options, environments, the code preview and bundle comparison count as 10, previews of priorities and library entries as 2. |
| `CLOUDFORGE_EDITS_PER_HOUR` | `1200` | Per person. Design edits, templates, patterns, undo and redo; each stores a full copy of the design. |
| `CLOUDFORGE_NEW_DESIGNS_PER_HOUR` | `60` | Per person. New cloud and AI designs, including hosting designs made from an AI design. |
| `CLOUDFORGE_API_DOCS` | `1` | `0` turns off the API's `/docs`, `/redoc` and `/openapi.json`. The Google Cloud VM sets `0`. |
| `CLOUDFORGE_MAX_SANDBOXES` | `2` | Export sandboxes running at once on this machine, cloud and AI together, with at most one per person. Each may use 4 GB of memory. The Google Cloud VM sets `1`. |
| `CLOUDFORGE_RETAIN_CHAT_DAYS` | `365` | Applied by `python tasks.py purge`. |
| `CLOUDFORGE_RETAIN_CALL_DAYS` | `400` | Model call records; applied by `python tasks.py purge`. |

### Other

| Setting | Default | Meaning |
|---|---|---|
| `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET` | none | The GitHub App for pushing bundles. It needs Contents and Pull requests: read and write. |
| `GITHUB_APP_SLUG` | none | The app's slug, for the install link. |
| `INFRACOST_API_KEY` | none | Turns on the cost cross-check step. |
| `CLOUD_BILLING_API_KEY` | none | Reads Google Cloud prices in `price_sync.py`. Without it, those prices are left as they are. Restrict the key to the Cloud Billing API. |
| `CLOUDFORGE_CATALOG_DIR` | `packages/catalog` | Another catalog folder. |
| `CLOUDFORGE_RESEARCH_DB` | `.data/research.db` | The research review queue. |

## Web

| Setting | Default | Meaning |
|---|---|---|
| `CLOUDFORGE_API_URL` | `http://127.0.0.1:8000` | Where `/api/*` is forwarded. Read when the web app is built and started. |

## Workers

| Setting | Used by | Meaning |
|---|---|---|
| `CLOUDFORGE_RESEARCH_DB` | research worker | The queue it writes; put it on a mounted volume. |
| `CLOUDFORGE_EGRESS_PROXY` | research worker | Proxy its fetches go through. |
| `OPS_ALERT_WEBHOOK_URL` | `ops_alerts.py` | An https webhook that accepts `{"text": ...}` (Slack, Teams). |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` | `ops_alerts.py` | Where it reads the metrics. |

## MCP server

| Setting | Default | Meaning |
|---|---|---|
| `CLOUDFORGE_URL` | `http://localhost:8000` | The API it talks to. |
| `CLOUDFORGE_EMAIL`, `CLOUDFORGE_PASSWORD` | none | The account it signs in as. Required. |

## Tests and tasks

| Setting | Meaning |
|---|---|
| `CLOUDFORGE_REQUIRE_SANDBOX` | `1` makes the sandbox tests fail instead of skip when the image is missing. `tasks.py golden` sets it. |
| `CLOUDFORGE_REQUIRE_WEB` | Makes `tasks.py lint` fail instead of skip when the web app's packages are missing. |
| `CLOUDFORGE_SUPABASE_TEST` | Runs the tests that need a local Supabase. `tasks.py supabase-test` sets it. |
| `E2E_API_PORT`, `E2E_WEB_PORT` | Ports for the browser tests (8821 and 8822). |

## GitHub Actions

Secrets: `ANTHROPIC_API_KEY`, `NVIDIA_API_KEY`, `INFRACOST_API_KEY`, `CLOUD_BILLING_API_KEY`, `SUPABASE_URL`,
`SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_ACCESS_TOKEN`, `SUPABASE_DB_PASSWORD`,
`SUPABASE_PROJECT_REF`, `OPS_ALERT_WEBHOOK_URL`.

Variables: `CLOUDFORGE_LLM_PROVIDER`, `OPS_ALERTS_ENABLED`, `DEPLOY_PROOF_ENABLED`,
`DEPLOY_PROOF_ALERT_EMAIL`, `AWS_DEPLOY_PROOF_ROLE_ARN`, `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`,
`AZURE_SUBSCRIPTION_ID`, `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_SERVICE_ACCOUNT`, `GCP_PROJECT_ID`.

Hosting settings for Vercel and Railway are in [`deploy/README.md`](../deploy/README.md).
