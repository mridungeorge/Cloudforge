# Decisions

Choices made where `docs/BUILD_PROMPT.md` is silent or ambiguous.

## Phase 0

| # | Decision | Why |
|---|----------|-----|
| 1 | `internet` is a reserved edge source meaning a public client. It cannot be a node id, and every edge from it is public. | The IR has edges only between nodes, so public entry could not be expressed. |
| 2 | The section 4 example is treated as a fragment. It must parse and round-trip, and graph validation must report its gaps. | It points at nodes it never defines (`alb`, `private_subnets`). |
| 3 | The first five kinds are network, subnet_tier, load_balancer_http, vm_group, sql_database. | Enough to draw a three-tier design by hand in Phase 1. |
| 4 | Catalog YAML is the single source for props and usage. A strict Pydantic model per kind is built from it at load time. | No second copy of defaults and bounds to drift. |
| 5 | The IR stores only the props a user set. Defaults are applied when read. | Round-trips are exact and catalog default changes stay visible. |
| 6 | `budget_monthly_usd` is `Decimal` in Python and a JSON number on the wire. | Matches the contract in section 4 and the "Decimal for money" rule. |
| 7 | Every `requirements` field is optional. `placement.zones` defaults to 2. | The interview fills requirements over several turns. |
| 8 | Values for `workload_type`, `data_classification` and `team_ops_maturity` are closed lists. | Rules and profiles need to match on them. Widen when the interview needs it. |
| 9 | `tasks.py` holds the commands and the Makefile calls it. | `make` is not installed on the Windows development machine. |
| 10 | The frontend schema is committed at `apps/web/schema/ir.schema.json`, and a test fails if it drifts. | The web app does not exist until Phase 1. |
| 11 | Postgres checks use a stub of Supabase's `auth` schema in a throwaway container. | No Supabase project is needed. Run them against real Supabase before Phase 7. |
| 12 | `jobs`, `exports`, `llm_calls` and `audit_log` are written only with the service key. | A member must not be able to forge an export or an audit entry. |
| 13 | `audit_log` has no foreign key to projects. | The trail must survive project deletion. Retention still needs a policy (NFR-16). |
| 14 | Catalog entries have no pricing recipe, size map, SLA key, icon or review rules yet. | They arrive in Phases 1 to 3 with the code that reads them. |
| 15 | Directories for later phases are not created yet. | One phase at a time. |
| 16 | The region map has Sydney and Melbourne only. | Australian regions first; the full map is needed before launch. |

## Phase 1

| # | Decision | Why |
|---|----------|-----|
| 17 | The canvas and the future agent change designs only through `ir/ops.py`. | One path, one set of refusal reasons. |
| 18 | An op is refused only for problems it introduces. | A design with an existing fault must stay editable. |
| 19 | Undo and redo move a head pointer over immutable versions; editing after undo starts a new branch. | History is never rewritten. |
| 20 | Local storage is SQLite. The Postgres schema is the production target and needs `head` and `parent` columns when the store moves (phase 7). | No Supabase project is available. |
| 21 | React Flow 12.12.1, not 13. Next.js 16.4.6, not 16.5.0. TypeScript 5.9, not 7. | 13 changes the API; 16.5.0 was under a day old and pnpm would have exempted it from its release-age check; TS 7 tooling support is unproven here. |
| 22 | shadcn/ui is not added yet; the shell uses plain Tailwind. | A few buttons and fields did not justify it. Revisit in phase 7. |
| 23 | Provider icons are not shipped. | Each provider's icon terms need to be read and accepted by the owner (phase 5). |
| 24 | The diff view is deferred to the agent phase. | It shows "what the last chat turn changed". |

| 25 | AWS modules are fixed HCL with `for_each` over typed maps, not a Jinja template per kind. The generator writes only values and wiring. | User text can only appear as an escaped string value, and the HCL can be linted and reviewed as it is. |
| 26 | Modules are local; no registry modules. | The sandbox has no network. |
| 27 | A node is traced by its `for_each` key (the node id) and a `# ir node:` comment in `locals.tf`. | Brief section 8 traceability. |
| 28 | Checkov OSS reports no severity, so every failure blocks. Each skip is inline with its reason; Trivy blocks HIGH and CRITICAL. | A skipped check stays visible in the generated code. |
| 29 | Several checks are skipped because the value comes from the design (RDS backup days, S3 versioning, DynamoDB recovery, cache failover). | Scanners cannot resolve `for_each` values. Review rules (phase 3) must cover these. |
| 30 | `.terraform.lock.hcl` is not shipped. The user commits the one `terraform init` writes. | A lock made from the sandbox mirror holds linux hashes only and fails on other platforms. |
| 31 | Instance sizes come from a hand-written ladder in `packages/catalog/sizes/`. | No price feed yet (phase 3). |
| 32 | Unsupported shapes raise an error naming the node (two networks, one-zone database or load balancer, several backends per load balancer, WAF on an HTTP API). | Better than generating something that differs from the drawing. |

| 33 | AWS prices come from the public bulk offer files, filtered to the SKUs the recipes use and committed per region under `packages/catalog/prices/`. | No credentials needed, the app works offline, and every figure keeps its SKU id, URL and fetch date. |
| 34 | Commitment columns use No Upfront standard reservations, or Partial Upfront amortised when that is all AWS sells. Lines with no reservation carry the on-demand figure. Savings Plans are not loaded. | Fargate and Lambda commitment totals are therefore not discounted. |
| 35 | Account-wide "Global" free allowances are not applied; tiers inside a SKU are. | The account may already use them elsewhere. |
| 36 | The price database is a JSON file locally and the SLA table a YAML file; `price_sku` and `sla_entry` in migration 0001 are the production target. Migration 0002 lets `sla_entry` hold 100%. | Same reason as the SQLite store (20). |
| 37 | Where an AWS SLA page states no figure in its text, the figure is the top row of its credit table, marked `basis: credit_table`. Route 53 is 100% on that basis. | An SLA is the threshold below which credits start. Confirm these with the owner. |
| 38 | RTO floors per DR strategy (240, 30, 5, 0 minutes) are CloudForge planning thresholds. | The brief gives "hours, tens of minutes, minutes, near zero". |
| 39 | A second region earns no parallel-availability credit. | The generator does not build it, so counting it would overstate the design. |
| 40 | Composite availability is rounded down to three decimals. | A floor must not be overstated. |
| 41 | Review conditions are Python; titles, lenses and severities are catalog YAML. | Conditions need the engines' results; profiles will override severities. |
| 42 | Added `anthropic` and `langgraph`; `jsonschema` moved to a runtime dependency. | The brief names the first two; the third validates tool inputs on the server. |
| 43 | The architect is a manual Messages API loop inside LangGraph, not Managed Agents. | Brief section 17. |
| 44 | `refusal_fallbacks: default` is set for Opus and Fable tasks: a declined request is re-run by the API on the model Anthropic recommends. A refusal that remains is a failed turn. | Anthropic's guidance for these models. Remove the key to turn it off. |
| 45 | One chat turn is one IR version. Reject is undo. If the canvas changed meanwhile, the turn's operations are replayed on the new head, or nothing is saved. | One change set is what the user accepts or rejects. |
| 46 | The output check allows figures from this turn's tool results, the user's message, the design, and the prompt's questionnaire defaults. The brief says tool results only. | Strictly, the architect could not offer "99.9%" as a default or repeat the user's budget. |
| 47 | Reply text is released a sentence at a time after its figures are checked. | An unverified figure is never shown, even briefly. |
| 48 | Across turns only the text of earlier messages is replayed (last 40), never thinking or tool blocks. Summarising at 60,000 tokens waits for phase 11. | The design carries the state, and no thinking block is ever replayed in an edited history. |
| 49 | Tool parameters are all required; empty string, empty list or 0 means "not given". Props and patches travel as key/value strings typed on the server. | Strict schemas allow no free-form objects and limit optional parameters. |
| 50 | The hub-and-spoke pattern builds the hub only and records spokes as an open decision; the data lake is queue-driven. | One network per design (32); the catalog has no peering, and AWS storage events are not generated. |
| 51 | Intent router, critic, requirements extraction, retrieval and dashboards are phase 11. Model calls are logged to SQLite; the SDK's retry count is not captured. | Phase order. |
| 52 | Zip export was pulled forward from phase 7. Jobs are held in memory, two at a time; GitHub export, audit log and rate limits are not built. | Without it no code can leave the app. || 53 | Azure is built for the kinds the three golden designs use; VM single, Kubernetes and static site, and some connections, are refused by name. | A bundle must never silently leave out part of a design. |
| 54 | Azure Cosmos DB continuous backup stops at 30 days, so a longer policy is cut to 30 and the shortfall is written in the bundle README. | The default policy asks 35 days; refusing would block the golden design. |
| 55 | Partly superseded by #152. Key Vault and Service Bus keep public endpoints with Entra ID auth only and Microsoft-managed keys. SQL servers are private through a delegated subnet. Each scanner exemption states this. | Terraform writes database passwords through the vault's data plane, so a private vault would stop `terraform apply` from outside the network; Service Bus private endpoints need the Premium tier. Customer-managed keys add a key per service. Revisit before production use. |
| 56 | Azure API access uses a consumption-tier API Management identity and Entra token check on the function; the user supplies the app registration. | No keys are stored. The consumption tier has no burst limit and no private networking. |
| 57 | Azure gives each placed workload its own subnet and security group, with a deny rule for other traffic inside the network. Container Apps are reached on 443 and one NAT gateway is created. | Subnet delegation is per service, and Azure allows in-network traffic by default. |
| 58 | Azure SQL passwords are ephemeral and written with write-only arguments to the server and Key Vault; a fixed Aa1 prefix meets the character-class rule. | No password in files or state. |
| 59 | Azure cache is Azure Managed Redis with Entra ID access and a private endpoint (the brief names Azure Cache for Redis, which Microsoft is retiring). | Build on the service that has a future. Confirm with the owner. |
| 60 | On Azure a CDN-backed load balancer accepts only Front Door traffic with this profile's id, the default Front Door host name is not routed, and CDN cache time follows the application's headers. | The default name is outside the firewall policy. |
| 61 | Azure prices come from the public Retail Prices API (no key), kept as a dated file per region like AWS. Front Door is priced in billing zone 4 (Australia). | Same refresh and source rules for every cloud. |
| 62 | Azure SLA figures were read from the December 1, 2026 Microsoft SLA document. Serverless Cosmos DB and a cache without high availability have no figure there, so a path through them shows unknown. | Never state an availability the provider does not. |
| 63 | A high-availability database standby and the second cache node are priced like the primary. No Microsoft page read confirms this, and each line says it is assumed. | Overstating is safer than understating. Check against the Azure calculator. |
| 64 | The agent still estimates on AWS only; the lens, compare view and export cover AWS and Azure. Google Cloud shows as not available. | Changing tool schemas needs live evals, which need an API key. |
| 65 | Official cloud icon sets are not bundled yet; the lens changes service names only. | Adding third-party assets and their terms needs the owner's approval. |
| 66 | Google Cloud uses the `google-beta` provider for API Gateway only | Those resources are not in the stable provider. |
| 67 | A queue on Google Cloud is a Pub/Sub topic that pushes to its one consumer; no Cloud Tasks | Simplest mapping that keeps dead-lettering. More than one consumer is refused. |
| 68 | Google runtime ids, queue limits, the 98-day backup limit and the API gateway region were not checked against Google's documentation (web access was denied in the build session) | Terraform is checked against the provider schema and mocked plans only. Confirm before first apply. |
| 69 | Cloud Run behind a load balancer has the invoker check turned off, with ingress limited to the load balancer and internal traffic | The alternative is granting access to allUsers, which the policy rules forbid. |
| 70 | Cloud Armor is a backend security policy; cached CDN responses bypass it | Matches the designs' WAF placement with the fewest resources. Stated in the export README. |
| 71 | Cloud SQL uses custom machine tiers; machine, tier and Cloud Run size rules are hand-written | Not checked against Google's documentation: web access was denied. Confirm before first apply. |
| 72 | Checkov database-flag and versioning checks are skipped with reasons where Checkov cannot evaluate the expression; a unit test guards the flags | Keeps one resource per database instead of one per engine. |
| 73 | One application role per virtual machine node installs nginx and answers the health check | Machines pass health checks before the real application exists; the brief does not say what the app role installs. |
| 74 | No log shipping agent in the baseline role | Cloud agents need vendor downloads that are not pinned or verified yet. Gap stated in the exported README; the brief asks for it. |
| 75 | Google machines get an SSH rule for the Identity-Aware Proxy range only; Azure gets no Bastion; AWS uses Session Manager and an owner-supplied S3 bucket | No port 22 to the internet, and no extra billed resources the design did not draw. |
| 76 | Idempotence was checked by running the Molecule converge playbook twice in a plain Ubuntu 24.04 container, not through Molecule | Molecule is not installed here. Service tasks and handlers are skipped without a service manager and remain unexercised. |
| 77 | Rate limits are in memory and keyed by client address: 20 exports and 120 chat messages an hour | No users until sign-in. A restart resets them and they are not shared between processes. |
| 78 | Local audit entries have no actor yet | Sign-in does not exist; the Supabase schema already records the actor. |
| 79 | Sign-in is local accounts (scrypt, server-side sessions) in SQLite, not yet Supabase Auth | No Supabase project is available. Departs from the brief: no MFA, email verification or password reset. Replace before external users. |
| 80 | Roles are enforced by the API; the Supabase row security policies are not used by the running app yet | The app still stores data in SQLite. |
| 81 | Rate limits are per user, and per address and email for sign-in | The web app proxies requests, so address alone would be shared by everyone. Replaces the earlier per-address rule. |
| 82 | A ranking proposes property changes that the user accepts; it can only raise review severities | Brief section 13. Settings the user chose are changed only through the previewed diff. |
| 83 | What the design model cannot express (cross-region and immutable backups, read replicas, pooling, WAF wiring, right-sizing) is listed in the preview as not done | Changing wiring or sizes automatically risks breaking a design without load data. |
| 84 | A DR region is only picked from the same country as the primary region | Data residency. |
| 85 | Profile blockers stop export with the findings listed; a cloud without figures gets design-rule checks only | Google Cloud has no prices or SLA figures, so budget and availability blockers cannot be checked there. |
| 86 | Supabase is used when configured; SQLite stays for running without Docker and for unit tests | Replaces the earlier decision that sign-in is local only. The two stores share one interface. |
| 87 | The API reaches Supabase over its HTTP APIs with the standard library, not a client package or database driver | No new dependency, and user requests carry the user's token so row level security applies. |
| 88 | Operations that must be atomic are SQL functions that check the role themselves | Saving, undo, redo and member changes. |
| 89 | Supabase tokens are kept in HTTP-only cookies set by the API; the browser never talks to Supabase | One origin, and no tokens readable by scripts. |
| 90 | The API confirms each token with Supabase Auth on every request | Simple and immediate on sign-out; costs one extra call. Revisit if latency matters. |
| 91 | The server database is changed only by a hand-run workflow, after the same migrations pass in a throwaway database | A push must not alter production. |
| 92 | Lab: the stub image also stands in for load balancers, API gateways, CDNs and WAFs, instead of an ingress or Gateway API controller | Departs from brief section 15. One NodePort per public entry gives the same request path with less memory and nothing extra to install; a controller would only re-route what the stubs already forward. |
| 93 | Lab: PostgreSQL stands in for MySQL and for NoSQL databases; the README names each substitution | One database image and one failover script. The brief allows MySQL; cloud NoSQL emulators differ per lens and are part of the optional emulation, not built yet. |
| 94 | Lab: a multi-zone database is a primary and a standby with a small watchdog that promotes the standby after 6 s without a writable peer; storage is emptyDir | Gives real failover in a zone drain without an operator. Data does not survive losing every copy, which the README says. |
| 95 | Lab: Valkey for caches, queues and topics; topics deliver to their queues through the publisher | Redis-compatible, BSD licensed. The lab has no broker-side subscriptions. |
| 96 | Lab: object storage is an in-memory mode of the stub (create bucket, put, get; no signing) | MinIO's image is no longer published and SeaweedFS needed about 1 GB and failed object writes when run non-root with a read-only root. |
| 97 | Lab passwords are made by `lab.sh up` into the bundle's `.env` and a Kubernetes Secret; the bundle holds none | Brief: random per bundle and lab-only. Compose refuses to start without them. |
| 98 | Lab replicas follow the design (min_instances, one per zone for managed edge services) up to 6 per component | Keeps the default profile within 8 GB. |
| 99 | The sandbox runs kubeconform with strict offline schemas instead of `kubectl apply --dry-run=client` | Departs from brief section 15: client dry-run still asks a cluster for resource types, and the sandbox has no network or cluster. kubeconform checks the same schemas. |
| 100 | kind loads only the locally built stub image; nodes pull the pinned public images | kind cannot load multi-platform images from Docker's containerd image store. |
| 101 | The optional cloud emulators (LocalStack, Azurite, Google's emulators) and pasting lab results back as blueprint evidence are not built yet | Evidence needs the blueprint export (Phase 8, not built). Emulator coverage and licence terms have to be checked when they are added. |
| 102 | Research: the model only chooses the quote; code reads the figure from it (one percentage for stated figures, the "less than" value for credit tables) and the quote must be on the page | CLAUDE.md: the model never produces SLA figures. A wrong pick becomes a review item a person rejects. |
| 103 | Research: Scrapling's `fetchers` extra is installed because its plain `Fetcher` imports Patchright, but `scrapling install` is never run and the code never imports the browser or stealth fetchers; a test checks that | Brief section 16. No browsers are downloaded. Impersonation and generated browser headers are turned off. |
| 104 | Research: robots.txt is read with Protego per host; a host whose robots.txt cannot be read counts as blocked | The worker fetches a fixed list of pages, not a crawl, so Scrapling's spider is not used. Failing closed keeps it polite. |
| 105 | Research: the review queue is a SQLite file shared by the worker and the API, separate from project data | Reviews are global, not per project, and the worker runs outside the API. Move it to Supabase when the worker runs on a server. |
| 106 | Research: approval records a decision; `research_worker.py apply` writes approved SLA figures, each line keeping the review id, and refuses if the file changed since the item opened | The catalog is versioned with golden tests, so a person commits the change and bumps the version. |
| 107 | Research: watched documentation pages (frameworks, release notes, recovery figures) only open a "page changed" item after the first fetch sets a baseline | Nothing is extracted from them automatically. |
| 108 | Research: the container's egress allowlist is a small CONNECT-only proxy on the only network with a route out | Brief section 16 asks for an allowlist of provider documentation domains. Only port 443 to listed hosts is tunnelled. |
| 109 | `research(question)` for chat is not built yet; it belongs with the agent's tools in Phase 11 | Superseded by 123. |
| 110 | Library: 39 entries in one YAML file, written in our own words, each linking the AWS, Azure or Google framework pages it draws on; links outside those three sites are refused | Brief section 13 asks for about 30 entries with sources and no copied text. One file keeps the entries reviewable together. |
| 111 | Library: applying an entry uses the priority profiles' change format (placement floors, `set`, `at_least`, missing components) and always records a decision; it never lowers a value or turns a protection off | One planner shape for profiles and entries. Entries the design model cannot express (circuit breakers, outbox) still leave a record and their "in practice" note. |
| 112 | Library: a component that must sit in a subnet goes in the data tier for data kinds, else a private tier; with no subnet it is listed as not done instead of forcing a network in | Adding a whole network is a design choice for the user, not a side effect of one click. |
| 113 | The research worker also watches every page the library cites | A changed framework page may mean an entry needs rewording; a person reads it. |
| 114 | Blueprint diagrams: an architecture diagram, plus a request sequence and a data flow per entry point; an entry point is the first component after DNS on the availability engine's request paths | Brief section 14. Reusing the engine's paths keeps the diagrams and the availability report about the same requests. |
| 115 | Archify lays out the architecture (`layout: auto`); data flows use its `showcase` profile so it places labels, and columns follow the kind of component (edge, compute, messaging and security, data) because it allows five stages | Hand-computed label positions failed its overlap checks. A small search gives each node a row so no line crosses an unrelated node; a path too large for five rows fails the export rather than drawing something wrong. |
| 116 | Archify's four schemas are copied into the catalog so unit tests check every diagram offline; the sandbox runs the CLI from the same release, which decides | The tests run without Node. Both are updated together. |
| 117 | The sandbox gets a writable `/out` folder of its own per job; Archify delivers to tmpfs and the pipeline copies only the finished pages there, and the export adds them to the zip only when every step passed | Archify's publishing journal fails on a Windows bind mount. The rest of the sandbox stays read-only. |
| 118 | Blueprint text is built from the IR and the engines, not written by a model; the `blueprint_section` model task (prose per section) comes with Phase 11 | CLAUDE.md: figures come from engines. The document is complete without prose. |
| 119 | An accepted risk is a recorded decision whose topic starts with "Accepted risk"; the blueprint lists them with their reasons | The IR has no other place for it; decisions already carry a written reason. |
| 120 | Superseded by #151. Blueprint PDF was not built: the HTML page had a print stylesheet | A PDF renderer would have meant a headless browser in the sandbox. |
| 121 | Requirement ids corrected: the local lab is FR-16 (its commit said FR-15) and the research worker FR-18 (its commit said FR-16) | Found while labelling the blueprint (FR-15). The tests now name the right ids; history is not rewritten. |
| 122 | Retrieval is BM25 over passages from the library (one per section), the reference patterns and the kinds' notes, built in memory per catalog version; `catalog_search` returns the best four with their source links | Brief section 17 asks for pgvector plus BM25 with reranking. Anthropic has no embeddings model, so the vector half needs a new provider and dependency; ask first. Lexical search finds the right entry on the test questions. |
| 123 | `research(question)` is served by `catalog_search`: the library cites provider pages the research worker watches, and the passages carry those links | The brief keeps fetched text in a review queue only (section 16). A live fetch from chat would put unreviewed page text in front of the architect. |
| 124 | `intent_router` runs before every chat turn; off-topic and policy requests get a fixed refusal and never reach the architect. If the router call fails, the turn goes ahead as a design question | Guardrail 1 in section 18. The architect has its own hard rules, so a small model being down should not stop chat. |
| 125 | `design_critic` has no tools: its inputs are fixed (the design summary, engine results and rule findings) so they are sent in the prompt, and `tool_set` is `none` in config/llm.yaml | A fixed workflow per Building effective agents; the brief listed `read_only` tools. Structured output plus tools is not needed for a fixed input. |
| 126 | Critic loop: findings naming nodes that do not exist, stating a figure, or using an unknown lens are sent back once; still-bad findings are dropped. One critique is kept per design version | "At most 2 loops per design" (section 17). The critic never edits the design. |
| 127 | `requirements_extract` reads briefs in parts of 12,000 characters (at most 8), and keeps a field only when its quoted sentence is in the brief and any number in it appears in the quote; conflicts keep the first value and are listed. The user ticks which fields to apply | A prompt chain over long briefs. The quote check is the same idea as research_extract: nothing the brief does not say. |
| 128 | `blueprint_section` prose is opt-in (`narrate=true` on export), labelled as written by the assistant, and dropped for any section where it quotes a figure the section does not contain | Exports stay deterministic and free unless the user asks. |
| 129 | `deep_review` runs on request with the engine and catalog tools only (up to 8 rounds, USD 2.00 per review from config); a call to a design tool gets an error result. Unsupported figures are regenerated once, then shown to the user as unverified | FR-21. The per-turn budget of USD 0.50 is below one Fable review with 16,000 output tokens. |
| 130 | The operations view (`GET /v1/ops/metrics`, `/ops` page) is for emails listed in `CLOUDFORGE_OPERATORS`; it reads every project's llm_calls, with the service key on Supabase | Brief section 18 dashboards and alerts. Alerts: tool errors above 5%, cache hits below 50% on architect turns after the first call of a turn, a turn costing USD 5 or more, and a live eval run below its target. |
| 131 | Fifty adversarial inputs in `evals/adversarial.yaml`; offline they check the harness (data tags hold, refusals fire), live they check router intents, hard rules on the resulting design, and eval_judge for leaked prompts or followed injections | Brief section 18. Live runs cost money and need the key. |
| 132 | Every bundle carries `cloudforge.json`: catalog and template versions (one shared number), the design's digest and a `sha256:` digest per generated file; rendered diagram pages are left out because the sandbox makes them | FR-20. The `sha256:` prefix (as in OCI digests) stops the secret scanner reading a hash next to a path such as `.../secrets/main.tf` as a secret, without weakening the scan. |
| 133 | Upgrade notes live in `packages/catalog/upgrades.yaml`, one entry per catalog version with an optional action; a test requires an entry for the current version | One place, versioned with the catalog. Notes for 0.1.0 to 0.16.0 were written from the commits that bumped each version. |
| 134 | Version diff: `POST /v1/projects/{id}/bundle/diff` takes the `cloudforge.json` of a bundle the user already has and compares it with what the design would build now; the export panel reads the file in the browser | Exports are not kept on the server, so the user's own copy is the record of what they applied. |
| 135 | Deploy proof is a weekly workflow that renders each golden design, applies, checks a second plan is empty, and destroys, one cloud and design at a time. It signs in with OpenID Connect only and does nothing until `DEPLOY_PROOF_ENABLED` is true | NFR-08 needs capped throwaway accounts with a nuke job, which cost money; the owner sets them up. The action versions are unchecked until its first run. |
| 136 | The MCP server is a small stdio JSON-RPC program (`python -m cloudforge.mcp_server`) that calls the HTTP API as a signed-in person, with no MCP SDK | Seven tools need only `initialize`, `tools/list` and `tools/call`; going through the API keeps row level security, rate limits and the audit log in force. Plain http is refused except to localhost. |
| 137 | Simulate panel runs on the engines (`POST /v1/engines/simulate`): paths and SLAs from the availability engine, a zone failure takes down zonal kinds in a one-zone design or the engine's single points of failure otherwise, and the load slider scales the same usage the low and high estimates scale | Nothing new to keep in step with; every figure has its existing source. The lab runs real drills. |
| 138 | Account deletion deletes projects the person alone owns, removes their other memberships and then the account; it needs the email typed back. Export is one JSON file | The Privacy Act asks for access and deletion; a project with another owner belongs to them too. |
| 139 | Price freshness is measured on the oldest SKU in a book; the estimate carries `prices_fetched_at` and `prices_stale`, the header strip shows the date, and `price_sync.py --freshness` fails the daily job when a book passes 8 days | NFR-09 says no SKU older than 8 days. |
| 140 | Every service-key request writes a line to the `cloudforge.service_key` logger with method and path only | NFR-12 asks for every use to be logged; values could hold personal data. |
| 141 | NFR-03 and NFR-04 are measured in-process in CI; NFR-06 by panning a 200-node design in the browser test; NFR-05 by `seconds` on each export job and a 240-second limit per golden case | These run on every change. Production telemetry is still needed once deployed. |
| 142 | Requirements a CI test cannot settle have a record in `docs/signoff.yaml`; `python tasks.py trace` writes `docs/TRACEABILITY.md` and a test keeps it current | The Phase 13 check accepts a passing test or a signed-off record; the records stay unsigned until a person checks them. |
| 143 | Releases get an SBOM (Syft through `anchore/sbom-action`) and a keyless Cosign signature on the sandbox image | No signing key to store. Not run until the repository is on GitHub. |
| 144 | Password reset and MFA use Supabase Auth's own recover and TOTP factor APIs; the API passes the person's token through. Local accounts get the same routes on SQLite: a one-hour single-use reset token stored as a hash, and RFC 6238 TOTP written with the standard library, with the last used time step stored so a code works once | Brief section 12 asks for MFA through Supabase Auth; local mode keeps the same flows for development and tests without a dependency. |
| 145 | A session with MFA on is "aal1" after the password and "aal2" after the code; every route needs aal2 for such an account, except `POST /v1/auth/mfa/verify`. Switching MFA off needs an aal2 session and a fresh code | The names follow Supabase's assurance levels. The API is the only Supabase client, so it enforces this; row level security does not check aal. |
| 146 | MFA setup shows the key and an `otpauth:` link instead of a QR code | No QR library; authenticator apps accept the key, and phones open the link. |
| 147 | Local reset mail goes through SMTP when `CLOUDFORGE_SMTP_HOST` is set; `make dev` writes it to the console instead (`CLOUDFORGE_MAIL=log`). The recover route answers 202 for any address | No mail dependency; the same answer either way means nobody can find out who has an account. |
| 148 | GitHub push signs the person in through the GitHub App's OAuth flow and pushes with that user token, which GitHub limits to repositories where the app is installed and the person has access. The token lives only in an HTTP-only, strict cookie for its eight hours; nothing is stored | Per-repository permission as section 12 asks, no stored credentials, and no JWT signing library. A state cookie (lax, ten minutes) protects the callback, because the strict session cookie is not sent on GitHub's redirect. |
| 149 | A push is one commit on a new branch from the default branch, built with the Git Data API on top of the existing tree, and opens a pull request by default. An existing branch name is refused | Nothing is overwritten and the change is reviewed in GitHub. Files the bundle no longer has are left in place; the version diff names them. |
| 150 | Accessibility checks without a new package: named controls, image alt text, page language, unique ids, one h1 and the keyboard path, on the sign-in, account, home and editor pages | Installing axe was not approved in this session. It found the editor had no h1. A full WCAG 2.2 AA audit stays on the sign-off list. |
| 151 | The blueprint PDF is written directly by `blueprint/pdf.py`: PDF 1.4, standard Helvetica, uncompressed ASCII, A4 text pages and a landscape page per diagram drawn from the Archify documents. Non-Latin-1 characters become `?` | No new dependency and no browser in the sandbox; the same design gives the same bytes, so the file is diffable and safe in a text bundle. The interactive diagrams stay in the HTML pages. |
| 152 | On Azure, a Cosmos DB or storage account that only workloads inside the network reach gets a private endpoint in its own `private-endpoints` subnet, with a private DNS zone linked to the network, and its public endpoint is closed. A store reached by a function, the CDN or a design with no network keeps its public endpoint with Entra ID roles only, and the bundle says which client keeps it public | The brief allows no public database endpoints. Functions on the consumption plan run outside the network, so closing the endpoint would cut them off; on AWS, DynamoDB and S3 are reached the same way, over their IAM-checked public APIs. |

## Open questions

- Phase 5 Google Cloud prices need a Cloud Billing API key, which only the owner can create.

- Phase 3 cross-check against Infracost needs an Infracost API key, which only the owner can create.

- Phase 4's done-when check (18 of 20 golden interviews) needs `ANTHROPIC_API_KEY` and has not run.
  Run `python evals/run.py --live`. It calls the model, so it costs money.

- Before the first external user, confirm the provider's data retention terms and inference region
  (brief section 17).

- `audit_log` rows keep project, user and record ids after a project or account is deleted. Set
  their retention period in the privacy policy (docs/COMPLIANCE.md).

- Requirements awaiting sign-off are listed at the end of docs/TRACEABILITY.md, each with what it
  needs in docs/signoff.yaml.
