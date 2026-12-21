# Compliance record

This covers data residency (NFR-13), privileged access (NFR-12) and privacy (NFR-16). Items marked
**owner** need a person with the accounts to confirm them. `docs/signoff.yaml` records who
confirmed what, and when.

## Where data is stored (NFR-13)

| Data | Where | Notes |
|---|---|---|
| Projects, versions, layouts, chat, members, audit log, model-call log | Supabase Postgres | Create the server project in **ap-southeast-2 (Sydney)**. **Owner:** confirm the region in the Supabase dashboard. |
| Accounts and sessions | Supabase Auth, same project | Same region as the database. |
| Google Cloud trial (`deploy/gcp`) | Cloud SQL for PostgreSQL in **australia-southeast1 (Sydney)** with backups in the same region. The first release's SQLite file stays on the VM disk there, unused, and in its daily snapshots for 30 days | Replaces the two Supabase rows above while the trial runs without Supabase. |
| Local development | SQLite file `.data/cloudforge.db`, or the local Supabase in Docker | Stays on the developer's machine. |
| GitHub sign-in | A user token in the person's HTTP-only cookie, for at most eight hours | Never stored on the server. |
| Generated bundles | Kept in API memory for the last 20 jobs, then dropped | Not written to disk outside the sandbox job folder, which is deleted after each job. |
| Price books, catalog | The repository | Public price data only. |
| Model calls | Anthropic API | The design, chat text and engine results for the turn are sent. Secrets, account ids and credentials are never sent (guard in `cloudforge/assist`). **Owner:** before the first external user, confirm in writing the retention terms, whether zero data retention applies to the plan, and where inference runs (brief section 17). If Australian inference is required, check whether the same models are offered through a cloud platform in an Australian region. |

Designs default to Australian regions (`ap-southeast-2`, `australiaeast`, `australia-southeast1`),
and a recovery region is only chosen within the same country (DECISIONS.md #84).

## Service key (NFR-12)

- Held only by the API and the workers, read from `SUPABASE_SERVICE_KEY`. The web app never
  holds it; `test_the_web_app_never_holds_the_service_key` checks every web source file.
- Used only for rows the server alone writes (assistant messages, model calls, export audit
  entries), the operator metrics query, and account deletion through the Auth admin API.
- Every use writes a line to the `cloudforge.service_key` logger with the method and path, never
  values (`test_every_service_key_use_is_logged`). Review these with the audit log.
- **Rotate every 90 days**: in the Supabase dashboard, generate a new secret key, put it in the
  API's and workers' secret stores, restart them, then revoke the old key. Record the date in
  `docs/signoff.yaml` under NFR-12.

## Privacy Act 1988 and the Australian Privacy Principles (NFR-16)

| Principle | How CloudForge meets it |
|---|---|
| APP 1 Open and transparent management | This record and the README say what is stored and where. **Owner:** publish a privacy policy before the first external user. |
| APP 3 Collection | Only an email address, a password hash (held by Supabase Auth) and what the person types into projects. No other personal information is asked for. |
| APP 5 Notification | The sign-up page should link the privacy policy. **Owner:** add the link once the policy exists. |
| APP 6 Use and disclosure | Project content goes to the model provider only to answer that person's request. Nothing is sold or shared. |
| APP 8 Cross-border disclosure | Model calls may leave Australia (see above). The privacy policy must say so. |
| APP 11 Security | Optional two-step sign-in (TOTP), single-use one-hour reset links, row level security per project, an append-only audit log, rate limits, a sandbox with no network for generated code, no stored cloud credentials, TLS. |
| APP 12 Access | **Account → Download my data** (`GET /v1/auth/me/export`) returns every project the person can open, with versions, members and chat history. |
| APP 13 Correction | People edit their own projects. Email changes go through Supabase Auth. |
| Deletion | **Account → Delete my account** (`DELETE /v1/auth/me`, confirmed by typing the email). It deletes every project the person alone owns, removes their memberships and then the account. Audit log rows keep ids only, with no content; set their retention period with the privacy policy. |

## Notifiable Data Breaches scheme

If there are reasonable grounds to believe an eligible data breach has happened:

1. Contain it. Revoke the service key and any session tokens, and stop the affected service.
2. Assess within 30 days whether serious harm is likely. Use the audit log and the service-key
   log to find which projects and accounts were touched.
3. If it is notifiable, tell the OAIC through its online form and tell the affected people, with
   what happened, what data was involved and what they should do.
4. Record the breach and the decision in this repository.

**Owner:** name the person responsible for steps 1 to 4.
