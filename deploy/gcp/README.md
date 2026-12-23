# CloudForge on Google Cloud

Everything runs on one Compute Engine VM in Sydney (`australia-southeast1`), deployed only by
GitHub Actions (`.github/workflows/gcp-deploy.yml`). It has been live at
https://cloudforge.georgemridun.dev since 2026-12-21. Accounts and designs are kept in Cloud SQL
for PostgreSQL (`database.tf`). The first release kept them in a SQLite file on the VM's disk
(`/srv/cloudforge/db`); that file is still there, unused.

```
browser ──HTTPS──> Caddy ──> web (Next.js) ──/api/*──> API ──> Cloud SQL (private address), model API
                                                        └──> host Docker: one sandbox per export
                   research worker ──> egress proxy ──> provider documentation pages only
```

| Part | Image | Notes |
|---|---|---|
| Caddy | `caddy:2.11.9` | the only service open to the internet (80, 443); gets the certificate |
| Web | `apps/web/Dockerfile` | Next.js standalone server |
| API | `apps/api/Dockerfile` | starts export sandboxes on the host's Docker |
| Research worker and egress proxy | `apps/workers/Dockerfile.research` | no route out except the proxy |
| Sandbox | `sandbox/Dockerfile` | pulled and tagged `cloudforge-sandbox:dev`; one container per export |

VM: `e2-standard-2` (2 vCPU, 8 GB), Debian 12, 50 GB disk, Shielded VM, OS Login, SSH only through
Identity-Aware Proxy. Check the monthly price in Google's pricing calculator before enabling.

## What Terraform creates (`deploy/gcp/terraform`)

| Service | Use |
|---|---|
| Compute Engine | the VM, a static address, a network of its own with only web and IAP SSH open |
| Artifact Registry | the images; old versions are deleted after 30 days, the newest 10 of each kept |
| Cloud SQL for PostgreSQL | accounts and designs: `db-f1-micro`, private address only, TLS required, daily backups kept 14 days, any minute of the last 7 days |
| Private services access | the peering that gives Cloud SQL an address the VM can reach |
| Secret Manager | stored in Sydney: `cloudforge-app-env`, which you fill in, and `cloudforge-database`, which Terraform fills with a password it never keeps |
| IAM and workload identity federation | three service accounts; GitHub signs in from `main` only |
| Cloud Logging and Monitoring | container logs kept 365 days, the Ops Agent's VM metrics, an uptime check on `/api/health` |
| Disk snapshots | a daily snapshot of the VM disk, kept 30 days in Sydney |
| Alerting | an email when the uptime check fails, the VM disk passes 80% or memory 90%, or Cloud SQL disk passes 80% or its processor 90% for 15 minutes |
| Billing budget | email at 50, 90 and 100% of the monthly amount, counted before credits |
| Cloud DNS (optional) | the domain's zone, when `GCP_MANAGE_DNS` is `true` |

## One-time setup

1. **Google Cloud project with billing.** Note the project id, and the billing account id
   (Billing > Account management) if you want the budget.
2. **First apply, in Cloud Shell** (the terminal icon in the console). Cloud Shell has Terraform
   and gcloud already:

   ```
   git clone https://github.com/mridungeorge/Cloudforge.git && cd Cloudforge
   bash deploy/gcp/bootstrap.sh <project-id> <domain> <alert-email> [billing-account-id]
   ```

   Read the plan before typing `yes`. It creates the VM, so billing starts. Confirm the email
   Google sends to the alert address.
3. **Domain.** Point an A record at the printed address. Caddy cannot get a certificate until it
   resolves.
4. **Settings.** Write `app.env` in Cloud Shell (not in the repository) and store it:
   `gcloud secrets versions add cloudforge-app-env --data-file=app.env`, then delete the file.

   ```
   NVIDIA_API_KEY=...
   CLOUDFORGE_LLM_PROVIDER=nvidia
   CLOUDFORGE_INVITED=you@example.com,tester@example.com
   ```

   The site is invite-only: nobody can create an account until `CLOUDFORGE_INVITED` lists them.
   Add any other setting from `docs/CONFIG.md` the same way (`CLOUDFORGE_OPERATORS`,
   `CLOUDFORGE_REVIEWERS`, ...). The research worker receives only the
   model lines. Password reset mail needs the `CLOUDFORGE_SMTP_*` settings. Email addresses are not
   verified at sign-up, so create your own account before adding its address to
   `CLOUDFORGE_OPERATORS` or `CLOUDFORGE_REVIEWERS`.

   To keep data and sign-in in Supabase instead, add `SUPABASE_URL`, `SUPABASE_ANON_KEY` and
   `SUPABASE_SERVICE_ROLE_KEY`, set the domain in its Auth settings and run the `Database deploy`
   workflow.
5. **GitHub.** Add the printed variables under Settings > Secrets and variables > Actions >
   Variables, and the printed secrets (alert email, billing account) under Secrets: the
   repository is public, and Actions logs show variables but mask secrets. Create an environment named `production` (Settings > Environments) and add yourself
   as a required reviewer, so every apply and release waits for you. Set `GCP_DEPLOY_ENABLED` to
   `true` last.

## Deploys

- **Automatic:** every push to `main` whose CI passes builds the four images, tagged with the
  commit SHA, and releases them. Only main's newest commit is released this way: a CI run that
  finishes for an older commit (re-run, or out of order) releases nothing.
- **Infrastructure changes:** a push to `main` that changes `deploy/gcp/terraform` or
  `vm-startup.sh` runs `terraform plan` from GitHub, then waits. Read the `plan` job's log, then
  approve `apply`, which plans again and applies. When one push changes both, approve the
  infrastructure first and the release after it. An apply that adds a role to GitHub's own
  Terraform account can fail while the role takes effect; run it again. CI checks the Terraform's format
  and validity on every push.
- **Back to an earlier release:** Actions > Deploy to Google Cloud > Run workflow, with the full
  SHA of a commit that was deployed before (its images are still in the registry). The release
  scripts always come from `main`; a commit from before Cloud SQL (`d572f60`) is refused.
- **Disk space:** before downloading, `release.sh` removes every release's images but the live
  one; after a healthy release it keeps that one and the one before, so going back needs no
  download. Older ones are pulled again from the registry when needed. The export sandbox image is
  kept by its release tag (pruning every unused image would delete it).
- **Downtime:** the new images are downloaded while the old release keeps serving; the site is
  down only while the containers restart.
- **Failed release:** `release.sh` checks that the web app reaches the API and the API reaches the
  database (`/api/health` answers 503 without it); if not, it starts the previous release again
  and the workflow fails. Only container states are printed: the Actions log is public, and the
  containers' logs are in Cloud Logging.
- **Settings change:** add a new secret version, then re-run the last deploy.
- **First release after Cloud SQL exists:** `release.sh` stops the API, copies the SQLite file into
  the empty database and starts the API on it. The file is kept, unused. If that release fails and
  people save work on the old one, the next release stops and says the file changed after it was
  copied: a person has to decide which data to keep. Releases from before Cloud SQL cannot be put
  back once it is in use; the deploy workflow refuses them. Later releases keep the API running
  while the tables are checked (`/var/lib/cloudforge/sqlite-copied` records the copy).
- **Get data back (Cloud SQL):** `gcloud sql instances clone cloudforge cloudforge-restored
  --point-in-time <UTC time>` makes a second instance as it was at that time, billed until it is
  deleted. Check it, then point `cloudforge-database` at it. This has not been rehearsed.
- **New database password:** raise `database_password_version` in `variables.tf` by one, apply,
  then release. Chat and sign-in fail between the two.
- **Get data back (VM disk, before Cloud SQL):** make a disk from the newest snapshot (`cloudforge-daily-snapshot`), attach it
  to the VM, stop the API container and copy `/srv/cloudforge/db/cloudforge.db` back. Up to a day
  of changes is lost. This has not been rehearsed.
- **Stop paying:** this deletes every account and design. Turn `GCP_DEPLOY_ENABLED` off, set
  `deletion_protection = false` in `vm.tf`, and both deletion settings in `database.tf`, and apply
  it, then in Cloud Shell run
  `terraform destroy` in `deploy/gcp/terraform`. Snapshots are kept until they expire or are deleted.

## Security notes

- The API holds the host's Docker socket so it can start export sandboxes. Anyone who takes over
  the API process controls the VM. The sandboxes themselves have no network, a read-only root,
  dropped capabilities and memory, CPU and process limits (`generate/pipeline.py`).
- No keys are stored in GitHub: Actions signs in with OpenID Connect, trusted for this
  repository's `main` branch only, and only from `gcp-deploy.yml` (as the release account) and
  `gcp-terraform.yml` (as the Terraform account). A job in any other workflow gets no token, even
  on `main`. Every action in every workflow is pinned to a commit. The VM reads its two secrets with its own service account.
- GitHub's Terraform account can change almost anything in the project, including IAM. That is
  why it runs only on `main` and only after approval in the `production` environment.
- The database has no public address, refuses unencrypted connections, and the API checks its
  certificate. The API's database user owns the tables, so the rules that make versions and the
  audit log unchangeable stop mistakes, not someone who has taken over the API.
- NVIDIA's API Trial Terms (19 September 2025) allow "internal testing and evaluation purposes,
  not in production" (1.4), bar personal and confidential data (2.6, 4.3) and let NVIDIA use
  content to improve its products, including AI models (3.3). The app shows a notice beside every
  box that sends text. Before opening the site to the public, set `NVIDIA_BASE_URL` to a
  licensed endpoint or use `ANTHROPIC_API_KEY`.
