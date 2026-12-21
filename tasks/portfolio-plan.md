# Plan: CloudForge as a cloud and AI architecture portfolio

Kept apart from `tasks/plan.md` (AI domain, still has open items). Tasks: `tasks/portfolio-todo.md`.

## Overview

Turn the project into evidence of architecture judgement: its own infrastructure as code, a
design of its own deployment made in CloudForge, measured AI and cost results, an honest threat
model and architecture review, and a case study that ties them together. Only measured figures
are claimed; anything waiting on a live run says so.

## Decisions

- **Terraform replaces `deploy/gcp/bootstrap.sh`**, before the owner first runs it. A short
  `bootstrap.sh` remains for what Terraform cannot do for itself: the state bucket and the first
  apply, run once in Cloud Shell. Every later change runs from GitHub (plan on pull requests,
  apply on main), signing in with the same workload identity federation.
- **Added Google Cloud services**, each because the deployment uses it: Ops Agent (logs and
  metrics), an uptime check with an email alert, Cloud DNS (optional, when the domain is moved to
  Google), a billing budget with alerts at 25, 50, 75 and 90%, and an Artifact Registry cleanup
  policy. Cloud Armor is left out: it needs a load balancer, which would use much of the credit.
- **Terraform is checked in CI** (`fmt`, `validate`, TFLint with the Google ruleset), at the
  versions the sandbox pins. Terraform is not installed on this machine, and installing it needs
  the owner's approval.
- **The self-design** is a cloud IR of the Google Cloud deployment, kept under `docs/case-study/`,
  with its blueprint, availability and review from the engines. Google prices need a Cloud
  Billing API key; until the owner adds one, the estimate shows Google as unpriced.
- **Reports are generated, not written by hand**: the eval report reads `evals/results`, the
  estimate-versus-bill comparison reads a billing export the owner downloads.

## Phases

1. Infrastructure as code: Terraform, CI check, README (tasks 1 to 3)
2. Evidence that needs no accounts: self-design, threat model, architecture review (tasks 4 to 6)
3. Evidence that needs the owner: AI eval report, estimate versus bill (tasks 7 and 8)
4. Case study page and demo script (task 9)

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Terraform cannot run here | Medium | CI validates it; the first real apply is in Cloud Shell, watched |
| Owner runs the old bootstrap script first | Low | Terraform imports or recreates the same names; the README says which to use |
| Free trial ends at 90 days | Medium | Budget alerts; designs live in Supabase, the VM can be rebuilt |
| Overclaiming in the case study | High | Every figure links to its source file or run; unmeasured items are labelled |

## Needs the owner

- Google Cloud project and the first apply in Cloud Shell
- `NVIDIA_API_KEY` (and an Anthropic key, if comparing) for the live evals
- A Cloud Billing API key for Google prices; a billing export after a month
- Recording the demo video; the certification
