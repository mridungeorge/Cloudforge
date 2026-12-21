# Threat model: CloudForge trial on Google Cloud

STRIDE over the running app (`deploy/gcp`), written 2026-12-21. Each threat names the control
that exists, with the file that implements it, or the gap that remains.

## What is protected

- Users' designs and accounts (Cloud SQL, on a private address; its password is in Secret Manager)
- The app's settings secret: model API key (Secret Manager)
- The VM, which can start containers through the Docker socket
- The Google Cloud project, which GitHub Actions can change through workload identity
- The catalogue's prices and SLA figures, which users rely on

## Trust boundaries

1. Browser to Caddy on the VM (internet, TLS)
2. Web app to API inside the VM's Docker network
3. API to the sandbox containers it starts (untrusted generated code)
4. Agent to the model provider (user text and untrusted documents leave the boundary)
5. Research worker to provider documentation sites (untrusted web content comes in)
6. GitHub Actions to Google Cloud (workload identity federation)
7. API to its database file on the VM disk (other containers cannot reach it)

## Threats

| Id | STRIDE | Threat | Control | Gap |
|---|---|---|---|---|
| T-01 | Spoofing | Someone uses another person's session | Passwords hashed with scrypt, sessions stored as hashes; cookies `HttpOnly`, `SameSite=Strict`, `Secure` (`auth.py`, `CLOUDFORGE_SECURE_COOKIES`); optional MFA with one-time codes (`totp.py`) | Email addresses are not verified at sign-up, so someone can register an address they do not own. Create the owner's account before listing it in `CLOUDFORGE_OPERATORS` |
| T-02 | Spoofing | A fork or another branch deploys to production | The workload identity provider accepts only this repository's id and `refs/heads/main` (`terraform/iam.tf`); the `production` environment can require approval | Approval is optional until the owner turns it on |
| T-03 | Tampering | A user reads or changes another user's project | Every project route checks membership and role in the API (`auth.py::require`), tested in `test_auth.py` | The database has no second check of its own, as row-level security gave with Supabase. Accepted for the trial: only the API holds the password, and the address is private |
| T-04 | Elevation | Code in an export check escapes to the VM | Sandbox runs with no network, read-only root, all capabilities dropped, no new privileges, memory, CPU and process limits (`generate/pipeline.py`) | The API holds the Docker socket, so a flaw in the API is root on the VM. Close with a separate runner service or a rootless container runtime |
| T-05 | Tampering | Prompt injection makes the agent change a design against the rules | Untrusted text kept in data tags; the model edits designs only through strict tool schemas validated against the catalogue (`agent/tools.py`); engines re-check every design; 50 adversarial inputs (`evals/adversarial.py`) | The adversarial suite has only run offline; run it live |
| T-06 | Tampering | The model invents a price or SLA figure | Output check: every amount and percentage must come from the turn's sources (`agent/guard.py`); prices and SLAs come only from engines | None known |
| T-07 | Tampering | Injected web content changes catalogue SLA figures | Research worker reaches only listed hosts through the egress proxy (`apps/workers/egress_proxy.py`); proposed changes wait in a review queue and are applied only after a person approves (`research/apply.py`) | None known |
| T-08 | Information disclosure | Users' text sent to the model provider | Secrets are never put in prompts (project rule); a notice beside every box that sends text names the provider and what it may do with the text (`llm/client.py::data_notice`); sign-up is by invitation (`CLOUDFORGE_INVITE_ONLY`) | A notice is not a control: someone can still paste personal data, which NVIDIA's trial terms bar (2.6, 4.3) and may use to improve its models (3.3). The same terms allow only internal testing and evaluation (1.4), so move to a licensed endpoint before opening the site to the public |
| T-09 | Information disclosure | Settings secret leaks | Secret Manager, read at release into a root-only file (`release.sh`); never in images, Terraform state or the repository | Anyone with root on the VM reads it, and the database; see T-04 |
| T-10 | Information disclosure | The system prompt leaks | Adversarial inputs check for prompt leaks | Live run pending (T-05) |
| T-11 | Denial of service | Floods of model or export requests | Per-user and per-address rate limits on model and generation routes (`ratelimit.py`); sandbox time limit | No Cloud Armor or edge rate limit; limits are in memory on one VM |
| T-12 | Denial of service | Cost runaway on the cloud or model bill | Billing budget alerts counted before credits; model routes rate-limited | Budgets alert, they do not stop spending |
| T-13 | Tampering | Supply chain: a compromised action, image or package | Lockfiles (`pnpm install --frozen-lockfile`), pinned image tags, Docker from Docker's signed repository | Actions in CI pinned by tag (the Google Cloud workflows pin commits); no Dependabot; base images pinned by tag, not digest; no automated secret scan |
| T-14 | Repudiation | A change to infrastructure or prices cannot be traced | Every infrastructure change is a commit applied by GitHub; Cloud Audit Logs; research approvals record the reviewer | None known |
| T-15 | Elevation | The GitHub Terraform identity is misused | Limited to `main` and the `production` environment; each job checks its commit is on `main` before it signs in, and only the newest commit is planned | It is near-owner on the project; a malicious merge to `main` could change IAM. Require reviews on `main` |

## Top risks to act on first

1. **T-04 Docker socket.** The largest blast radius. Accepted for the trial (decision 225); close it
   before real customer data.
2. **T-08 model provider.** The app now tells people who receives their text. NVIDIA's trial terms
   allow internal testing only, so use a licensed endpoint before opening sign-up to the public.
3. **T-13 and T-15 supply chain and `main`.** Pin CI's actions to commit SHAs, turn on Dependabot, add a
   secret scan to CI, and require a review on `main`.
