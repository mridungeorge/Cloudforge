# Architecture review: CloudForge trial on Google Cloud

Reviewed against the six pillars of the
[Google Cloud Well-Architected Framework](https://docs.cloud.google.com/architecture/framework)
and its [AI and ML perspective](https://docs.cloud.google.com/architecture/framework/perspectives/ai-ml)
(pillar list checked 2026-12-21). Scope: the trial deployment in `deploy/gcp`, one VM in
australia-southeast1-b with accounts and designs in Cloud SQL for PostgreSQL. Findings from CloudForge's own
engine review are in [README.md](README.md); this review covers what those rules do not.

Status: **Met**, **Partly met** (with the gap named), or **Gap** (with what would close it).

## Operational excellence

| Practice | Status | Evidence or gap |
|---|---|---|
| Infrastructure as code | Met | Every resource is in `deploy/gcp/terraform`; GitHub applies it from `main` only, after CI checks format and validity |
| Automated, reversible releases | Met | `gcp-deploy.yml` builds images per commit, `release.sh` health-checks and rolls back to the previous tag; a manual run takes a tag to roll back to |
| Monitoring and alerting | Partly met | Uptime check on `/api/health` with an email alert, container logs and Ops Agent metrics. Gap: no alert on error rate, latency or disk use |
| Runbooks | Partly met | `deploy/gcp/README.md` covers setup, changes and shutdown. Gap: the restore steps there have not been rehearsed |
| Change approval | Met | Deploy and Terraform jobs run in the `production` environment, where the owner can require approval |

## Security, privacy and compliance

| Practice | Status | Evidence or gap |
|---|---|---|
| No long-lived credentials | Met | Workload identity federation, limited to this repository's id and `refs/heads/main`; no service account keys |
| Least privilege | Partly met | The VM and deploy accounts hold only what they use. Gap: the Terraform account is near-owner, because it manages IAM itself |
| Secrets | Met | One Secret Manager secret stored in Sydney, read by the VM at release; never in Terraform state or images |
| Network exposure | Partly met | Only 80 and 443 are open; SSH only through IAP with OS Login. Gap: no Cloud Armor or load balancer in front (see README, "Where the trial differs") |
| Data residency | Partly met | Compute, the secret, the database and its snapshots are in Australia. Gap: the `_Default` log bucket is global, and model calls go to the model provider outside Australia |
| Host hardening | Partly met | Shielded VM, daily security updates. Gap: no automatic reboot for kernel updates |
| Isolation of untrusted work | Partly met | Export checks run with no network, read-only, all capabilities dropped. Gap: the API holds the Docker socket, which is root on the VM (threat model T-04) |

## Reliability

| Practice | Status | Evidence or gap |
|---|---|---|
| Availability target | Gap | Unknown against a 99.0% target: Google's Cloud SQL SLA covers only instances with high availability (engine finding AV11). Close with a regional database on a dedicated-core size |
| Redundancy | Gap | One VM in one zone. Close with a managed instance group of two behind a load balancer |
| Backups | Partly met | Cloud SQL keeps 14 daily backups and can restore any minute of the last 7 days; daily disk snapshots cover the research queue; the Terraform state bucket is versioned. Gap: a restore has not been rehearsed |
| Recovery | Partly met | Four-hour rebuild target from Terraform, a Cloud SQL restore and a snapshot. Gap: never rehearsed |
| Graceful degradation | Met | Release fails closed and rolls back; the app shows prices as unavailable rather than guessed when a price book is missing |

## Cost optimization

| Practice | Status | Evidence or gap |
|---|---|---|
| Budget and alerts | Met | Billing budget emails at 50, 90 and 100%, counted before trial credits so the real run rate shows |
| Right-sizing | Partly met | e2-standard-2 chosen by hand. Gap: no measured utilisation yet; check the Ops Agent metrics after a month |
| Storage lifecycle | Met | Registry keeps the newest 10 images and deletes the rest after 30 days; snapshots expire after 30 days |
| Estimate versus bill | Gap | Google Cloud has no price book in CloudForge yet. Close with a Cloud Billing API key and the month-end comparison (portfolio task 8) |

## Performance optimization

| Practice | Status | Evidence or gap |
|---|---|---|
| Region close to users | Met | Sydney, for Australian users |
| Compression and caching | Partly met | Caddy compresses responses. Gap: no CDN for the web app's static files |
| Measured performance | Gap | No latency target or load test. Close with an uptime-check latency alert and a short load test before inviting more testers |

## Sustainability

| Practice | Status | Evidence or gap |
|---|---|---|
| Use only what runs | Partly met | One small VM, no idle replicas. Gap: it runs around the clock; testers are few |
| Region choice | Not assessed | Google publishes carbon-free energy figures per region; Sydney was chosen for residency, not carbon |

## AI and ML perspective

| Practice | Status | Evidence or gap |
|---|---|---|
| Deterministic parts stay deterministic | Met | The model never produces prices, SLA figures or Terraform; engines and templates do, and an output check rejects figures the turn's sources do not contain (`agent/guard.py`) |
| Evaluation before release | Partly met | Offline evals run in CI on every push. Gap: live evals on the NVIDIA model are not yet run; they run in CI once the `NVIDIA_API_KEY` secret is set (portfolio task 7) |
| Prompt injection | Partly met | 50 adversarial inputs, untrusted text kept inside data tags, the research worker can reach only listed documentation hosts through an egress proxy. Gap: the adversarial suite has only run offline |
| Model provider risk | Partly met | A second NVIDIA model answers when the first is overloaded or withdrawn, and Anthropic can replace NVIDIA by changing settings. Gap: no automatic switch to another provider |
