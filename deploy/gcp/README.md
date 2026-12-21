# CloudForge on Google Cloud

Everything runs on one Compute Engine VM in Sydney (`australia-southeast1`), deployed only by
GitHub Actions (`.github/workflows/gcp-deploy.yml`). Accounts and designs are kept in a
SQLite file on the VM's disk (`/srv/cloudforge/db`), which is snapshotted daily; Cloud SQL is the
planned next step. The first Terraform apply ran on 2026-12-21; no release has been deployed yet.

```
browser ──HTTPS──> Caddy ──> web (Next.js) ──/api/*──> API ──> SQLite on the VM disk, model API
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
| Secret Manager | `cloudforge-app-env`, stored in Sydney; Terraform creates it, you add its value |
| IAM and workload identity federation | three service accounts; GitHub signs in from `main` only |
| Cloud Logging and Monitoring | container logs kept 365 days, the Ops Agent's VM metrics, an uptime check on `/api/health` |
| Disk snapshots | a daily snapshot of the VM disk, kept 30 days in Sydney |
| Alerting | an email when the uptime check fails |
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
   ```

   Add any other setting from `docs/CONFIG.md` the same way (`CLOUDFORGE_OPERATORS`,
   `CLOUDFORGE_REVIEWERS`, `OPS_ALERT_WEBHOOK_URL`, ...). The research worker receives only the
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
  commit SHA, and releases them.
- **Infrastructure changes:** a push to `main` that changes `deploy/gcp/terraform` or
  `vm-startup.sh` runs `terraform plan` and `apply` from GitHub. CI checks the Terraform's format
  and validity on every push.
- **Back to an earlier release:** Actions > Deploy to Google Cloud > Run workflow, with the full
  SHA of a commit that was deployed before (its images are still in the registry).
- **Failed release:** `release.sh` checks that the web app reaches the API; if not, it starts the
  previous release again and the workflow fails.
- **Settings change:** add a new secret version, then re-run the last deploy.
- **Get data back:** make a disk from the newest snapshot (`cloudforge-daily-snapshot`), attach it
  to the VM, stop the API container and copy `/srv/cloudforge/db/cloudforge.db` back. Up to a day
  of changes is lost. This has not been rehearsed.
- **Stop paying:** this deletes every account and design. Turn `GCP_DEPLOY_ENABLED` off, set
  `deletion_protection = false` in `vm.tf` and apply it, then in Cloud Shell run
  `terraform destroy` in `deploy/gcp/terraform`. Snapshots are kept until they expire or are deleted.

## Security notes

- The API holds the host's Docker socket so it can start export sandboxes. Anyone who takes over
  the API process controls the VM. The sandboxes themselves have no network, a read-only root,
  dropped capabilities and memory, CPU and process limits (`generate/pipeline.py`).
- No keys are stored in GitHub: Actions signs in with OpenID Connect, trusted for this
  repository's `main` branch only. The VM reads its one secret with its own service account.
- GitHub's Terraform account can change almost anything in the project, including IAM. That is
  why it runs only on `main` and only after approval in the `production` environment.
- The NVIDIA hosted API is licensed for trials. For production, set `NVIDIA_BASE_URL` to a
  licensed endpoint or use `ANTHROPIC_API_KEY`.
