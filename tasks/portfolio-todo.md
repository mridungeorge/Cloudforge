# Tasks: portfolio (plan in `tasks/portfolio-plan.md`)

## Phase 1: Infrastructure as code
- [x] **1. Terraform for the Google Cloud project** (M)
  - Accept: registry with cleanup policy, network and firewall, static address, secret, two
    service accounts, workload identity provider for this repository's main branch, VM, Ops Agent,
    uptime check with email alert, budget with alerts, optional Cloud DNS zone
  - Verify: CI `terraform fmt -check` and `validate` (TFLint left out: it would need its own install step)
- [x] **2. GitHub runs Terraform** (S) — depends on 1
  - Accept: plan on pull requests, apply on main after CI, VM creation moves out of
    `gcp-deploy.yml`; still off until `GCP_DEPLOY_ENABLED`
  - Verify: workflow YAML parses; deploy workflow skips while disabled
- [x] **3. Bootstrap and README** (S) — depends on 1, 2
  - Accept: `bootstrap.sh` only makes the state bucket and runs the first apply; README steps
    match; decision recorded
  - Verify: `bash -n`; README commands match variable names in Terraform

### Checkpoint: Phase 1
- [x] API tests, lint, types pass (884 passed); CI Terraform check runs on push; owner review pending

## Phase 2: Evidence without accounts
- [x] **4. Self-design** (M): CloudForge's own deployment as a cloud IR, validated, with engine
  availability, review and blueprint under `docs/architecture/`; test that it stays valid
- [x] **5. Threat model** (S): `docs/architecture/threat-model.md`, STRIDE over the agent, sandbox,
  Docker socket, model provider, sign-in, supply chain; each threat names its control or gap
- [x] **6. Architecture review** (S): `docs/architecture/architecture-review.md` against Google's
  Architecture Framework pillars, with known gaps and what would close them

## Phase 3: Evidence that needs the owner
- [x] **7. AI eval report** (S) — script and CI summary done; live run waits for the `NVIDIA_API_KEY` secret: script that turns `evals/results` into a report (quality,
  hard-rule violations, latency, cost per session per model); run after the live evals
- [x] **8. Estimate versus bill** (S) — `cloudforge.bill` done; waits for a Google price book and a month of billing export: script that compares the self-design's estimate with a
  billing export; run after a month

## Phase 4: Showcase
- [x] **9. Case study and demo script** (S) — page created privately for the owner; `docs/architecture/demo-script.md`: one page linking every claim to its evidence;
  published as a private page for the owner to share; a 3-minute demo script
