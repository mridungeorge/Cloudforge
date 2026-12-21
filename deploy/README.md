# Deploying CloudForge

**Google Cloud (one VM in Sydney, deployed from GitHub Actions) is in [`gcp/README.md`](gcp/README.md).**
It runs export validation and keeps compute in Australia; the Vercel and Railway setup below does neither.

Configuration only. Nothing here has been deployed: creating the Vercel and Railway projects,
their accounts and their bills is the owner's decision (brief section 3, DECISIONS.md 202).

| Part | Where | Config |
|---|---|---|
| Web (Next.js) | Vercel, region `syd1`, root directory `apps/web` | `apps/web/vercel.json` |
| API (FastAPI) | Railway, config path `deploy/railway/api.json` | `apps/api/Dockerfile` |
| Research worker | Railway, config path `deploy/railway/research.json` | `apps/workers/Dockerfile.research` |
| Database and sign-in | Supabase, Sydney (`ap-southeast-2`) | `supabase/migrations` |

## Settings

Web (Vercel): `CLOUDFORGE_API_URL`, the API's Railway URL. The browser only talks to the web
origin; `/api/*` is rewritten to the API, so the API needs no CORS.

API (Railway): `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, the model key
(`ANTHROPIC_API_KEY` or `NVIDIA_API_KEY` with `CLOUDFORGE_LLM_PROVIDER`), and optionally
`OPS_ALERT_WEBHOOK_URL`, `INFRACOST_API_KEY`, `CLOUDFORGE_RETAIN_CHAT_DAYS`,
`CLOUDFORGE_RETAIN_CALL_DAYS`. Set them in Railway's variables, never in these files.

Research worker (Railway): `CLOUDFORGE_RESEARCH_DB` on a mounted volume, and a model key if
changed SLA pages should be read.

## Limits to know before deploying

- Export validation runs the toolchain sandbox with `docker run`. Railway services have no Docker
  daemon, so on Railway every export stops with "validation could not run". Validation needs a
  host with Docker (a small VM) running the API, or a separate job runner; see DECISIONS.md 202.
- The research worker's egress allowlist is enforced by the internal network in
  `apps/workers/research.compose.yaml`. Railway has no internal-only network, so there the
  worker relies on its own host check (`research/fetch.py`) and nothing below it.
- Railway has no Australian region. Customer data is stored in Supabase Sydney; API and worker
  compute in another region handles it in transit (NFR-13 asks for storage in Australia).
- Run `python tasks.py purge` on a schedule to apply the retention settings.
