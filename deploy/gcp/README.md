# CloudForge on Google Cloud

Everything runs on one Compute Engine VM in Sydney (`australia-southeast1`), deployed only by
GitHub Actions (`.github/workflows/gcp-deploy.yml`). Supabase Sydney keeps the data and sign-in.
Nothing here has been run yet: the project, its bill and each step below are the owner's.

```
browser ──HTTPS──> Caddy ──> web (Next.js) ──/api/*──> API ──> Supabase Sydney, model API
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

## One-time setup

1. **Google Cloud project with billing.** In Cloud Shell (the terminal icon in the console), clone
   the repository and run `bash deploy/gcp/bootstrap.sh <project-id>`. It prints the static
   address and the GitHub variables. It creates no VM.
2. **Domain.** Point an A record at the printed address. Caddy cannot get a certificate until it
   resolves.
3. **Supabase.** In the Supabase project's Auth settings, set the site URL and redirect URLs to
   `https://<your domain>`. Apply the migrations with the existing `Database deploy` workflow.
4. **Settings.** Write `app.env` in Cloud Shell (not in the repository) and store it:
   `gcloud secrets versions add cloudforge-app-env --data-file=app.env`, then delete the file.

   ```
   SUPABASE_URL=https://<ref>.supabase.co
   SUPABASE_ANON_KEY=...
   SUPABASE_SERVICE_ROLE_KEY=...
   NVIDIA_API_KEY=...
   CLOUDFORGE_LLM_PROVIDER=nvidia
   ```

   Add any other setting from `docs/CONFIG.md` the same way (`CLOUDFORGE_OPERATORS`,
   `CLOUDFORGE_REVIEWERS`, `OPS_ALERT_WEBHOOK_URL`, ...). The research worker receives only the
   model lines.
5. **GitHub.** Add the printed variables under Settings > Secrets and variables > Actions >
   Variables. Create an environment named `production` (Settings > Environments); add yourself
   as a required reviewer there if each deploy should wait for your approval. Set
   `GCP_DEPLOY_ENABLED` to `true` last.

## Deploys

- **Automatic:** every push to `main` whose CI passes builds the four images, tagged with the
  commit SHA, and releases them. The first run also creates the VM.
- **Back to an earlier release:** Actions > Deploy to Google Cloud > Run workflow, with the full
  SHA of a commit that was deployed before (its images are still in the registry).
- **Failed release:** `release.sh` checks that the web app reaches the API; if not, it starts the
  previous release again and the workflow fails.
- **Settings change:** add a new secret version, then re-run the last deploy.
- **Stop paying:** delete the VM (`gcloud compute instances delete cloudforge --zone
  australia-southeast1-b`) and release the static address. Turn `GCP_DEPLOY_ENABLED` off first.

## Security notes

- The API holds the host's Docker socket so it can start export sandboxes. Anyone who takes over
  the API process controls the VM. The sandboxes themselves have no network, a read-only root,
  dropped capabilities and memory, CPU and process limits (`generate/pipeline.py`).
- No keys are stored in GitHub: Actions signs in with OpenID Connect, trusted for this
  repository's `main` branch only. The VM reads its one secret with its own service account.
- The NVIDIA hosted API is licensed for trials. For production, set `NVIDIA_BASE_URL` to a
  licensed endpoint or use `ANTHROPIC_API_KEY`.
