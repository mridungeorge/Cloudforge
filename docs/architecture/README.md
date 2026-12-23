# Architecture and deployment review

CloudForge has run on Google Cloud in Sydney since 2026-12-21, for a 90-day trial, at
https://cloudforge.georgemridun.dev. Before running it, I described that
deployment to CloudForge as a design and let its own engines review it, the same way a user's
design is reviewed. This folder holds the design, what the engines said, and what changed because
of it.

| File | What it is |
|---|---|
| [self-design.json](self-design.json) | The design, in CloudForge's own design format |
| [figures.json](figures.json) | Engine output: validation, availability, review findings, comparison prices |
| [blueprint/README.md](blueprint/README.md) | The blueprint CloudForge generates for the design |
| [threat-model.md](threat-model.md) | STRIDE threat model of the running app |
| [architecture-review.md](architecture-review.md) | Review against Google Cloud's Well-Architected Framework |
| [`deploy/gcp/terraform`](../../deploy/gcp/terraform) | The Terraform that builds the trial, run from GitHub Actions |

Every figure below is copied from `figures.json`, and `apps/api/tests/test_deployment_review.py` fails if
the two disagree or if the engines' output changes without the files being regenerated
(`python tasks.py snapshots`).

## What the engines said

**The first version was rejected.** I first described the trial exactly as built: Caddy on a VM
with a public address. CloudForge's validator refused it (`public_edge_to_private_kind`: a VM is
private only; the internet may reach a load balancer, gateway, CDN, WAF, DNS or static site). It
also refused 30-day log retention, because the catalogue's minimum is 365 days.

So the design in this folder is the one CloudForge accepts: Cloud Armor and an HTTPS load balancer
in front, the VM in a private subnet, Cloud NAT for its outbound calls. The trial deliberately
differs from it in the ways listed under "Where the trial differs" below.

**Availability.** Unknown, against a 99.0% target. Google's Cloud SQL SLA covers only instances with
high availability, and this design's database runs in one zone, so the engine gives no composite
rather than guess one. It names the single points of failure: everything runs in one zone, on one
VM and one database.

**Cost.** On demand, Google Cloud australia-southeast1 US$190.41 a month. The same design priced on
the other two clouds, as a comparison: AWS ap-southeast-2 US$248.52 a month, Azure australiaeast US$817.65 a
month. The Google bill will be compared with this estimate once a month of billing data exists
(portfolio task 8).

## Findings and answers

| Rule | Severity | Finding | Answer |
|---|---|---|---|
| CO02 | high | Load balancer to VM traffic is plain HTTP | Accepted for the target design: the hop stays inside Google's network. Close it with an HTTPS backend service and a certificate on Caddy. The trial has no such hop: Caddy ends TLS on the VM itself. |
| CO04 | high | No customer-managed encryption key | Accepted. Data is encrypted at rest with Google-managed keys; that includes the VM disk and its snapshots. Cloud KMS keys add rotation and access work for one operator. Revisit if a customer's contract asks for it. |
| CS01 | high | The estimate is over budget: US$190.41 a month against US$70 | Open. The budget was set before Google Cloud had prices here. The design's load balancer, Cloud Armor and NAT, which the trial does not run, are about US$36 of it, and its database is a dedicated-core size while the trial runs a smaller shared-core one. The month-end comparison with the real bill decides whether the budget or the design changes. |
| CS04 | medium | A one-year commitment would save more than ten percent | Not taken: a 90-day trial cannot use a one-year commitment. Look again once the VM has run at a steady size after the trial. |
| AV07 | medium | A single VM is on the request path | Accepted for the trial: one machine is enough for a few invited testers. Close it with a managed instance group of two behind the load balancer, keeping the research worker as a single instance. |
| AV11 | medium | Availability is unknown because a component has no published SLA | Accepted for the trial: high availability for Cloud SQL roughly doubles its cost. Close it by making the database regional (`availability_type` in `database.tf`) on a dedicated-core size, which the SLA also needs. |
| ID02 | medium | The application behind the load balancer must authenticate callers | Already met: every project route needs a signed-in session (`apps/api/cloudforge/auth.py`), cookies are `HttpOnly` and `SameSite=Strict`, and model and export routes are rate-limited (`ratelimit.py`). |
| OP02 | medium | Alerts go to a placeholder address | On purpose: this file is public. The real address comes from the GitHub secret `CLOUDFORGE_ALERT_EMAIL` into Terraform, marked sensitive so plan output hides it. |
| OP06 | medium | VMs add patching work for a solo operator | Reduced: security updates install daily (`deploy/gcp/vm-startup.sh`) and the VM can be rebuilt from Terraform. Remaining gap: nothing reboots the VM for kernel updates. |
| RE04 | low | Database backups are kept for less than 30 days | Accepted: 14 daily backups, plus any minute of the last 7 days, fit a 90-day trial. Raise `retained_backups` in `database.tf` to close it. |

## What changed in the real deployment

The review led to two changes in the Terraform that runs the trial. The test above checks that the
Terraform keeps both values the design states:

- Logs are kept 365 days (`google_logging_project_bucket_config` in `observability.tf`); Google
  keeps 30 unless told otherwise.
- The VM disk gets a daily snapshot kept 30 days in Sydney (`google_compute_resource_policy` in
  `vm.tf`). The disk held the accounts and designs until Cloud SQL took over, and
  still holds the research review queue. The first draft had no backup at all, which the engine flagged as two high findings
  (RE01, RE05).

The four-hour recovery time target replaced a first guess of 60 minutes, which the engine showed
backup-and-restore cannot meet (RE06).

## Where the trial differs from the design

| Design | Trial | Why | To close |
|---|---|---|---|
| Cloud Armor and an HTTPS load balancer face the internet | Caddy on the VM faces the internet on 80 and 443 | A load balancer and Cloud Armor would use much of the free credit for one VM | Add the load balancer, Cloud Armor and Cloud NAT in Terraform; remove the VM's public address |
| VM in a private subnet with Cloud NAT | VM has a static public address | Follows from the row above | As above |
| Database with 1 vCPU, 1 GB and 20 GB, the smallest the catalogue describes | `db-f1-micro`: a shared core, 0.6 GB, and 10 GB that can grow to 20 GB | The smallest size costs about a fifth of a dedicated core | Change `database_tier` |
| Health check on the load balancer | Uptime check from Google's probes, email alert | No load balancer | The load balancer's health check replaces neither: keep both |

## What this shows

- The tool's rules applied to its author: the first design was rejected, and the deployment changed
  because of the review.
- Each deviation from the accepted design is written down with its reason and how to close it.
- Prices, SLA figures and Terraform come from engines and templates; the model produces none of
  them.
