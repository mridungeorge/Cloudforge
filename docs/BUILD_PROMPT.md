CloudForge — Master Build Prompt
3 Dec 2026 · @George
1. How to use this prompt
Paste this whole doc into Claude Code as the project brief, then build one phase from section 22 at a time. CloudForge is a working title; rename freely.
You are acting as a principal solutions architect and staff engineer. Build exactly what is specified. Where this brief is silent, choose the simplest option and record it in DECISIONS.md.
Three corrections to the original idea are built into this spec. Do not undo them.
1.  Cost is a list-price estimate, not an exact bill. No public API returns a customer's real bill. AWS states its price list files are informational and the pricing page wins on conflict. Azure prices in USD and treats other currencies as reference only. Usage items such as egress and requests depend on assumptions. The product shows a deterministic estimate, the assumptions behind it, and a low to high range.
2.  The "local view" per provider is a lens, not an emulator. One design is rendered three ways, with each cloud's service names, icons, generated code, price and SLA. Nothing is deployed to a real cloud in v1. The local lab in section 15 runs open-source stand-ins on the user's own machine.
3.  The LLM designs; deterministic code generates. The model never writes HCL, YAML, prices or SLA figures. It only edits a typed architecture graph through tools. Templates, the price database and the SLA table produce every file and number.
"AAA" is read two ways and both are enforced: the review lenses Availability, Reliability and Confidentiality, and the identity controls Authentication, Authorization and Accounting. Cost, performance and operations are reviewed as well, following the AWS, Azure and Google well-architected frameworks.
2. Product definition
CloudForge turns a guided architecture interview into a reviewed design, a per-cloud cost and availability estimate, and a downloadable Terraform and Ansible project for AWS, Azure or GCP.
User journey:
1.  Interview. The user describes the workload. The architect agent asks a structured questionnaire (section 5) and stops asking once it can design.
2.  Proposal. The agent produces an architecture graph with a written rationale and the trade-offs it made.
3.  Canvas. The user sees the design on a canvas, drags components from a palette, rewires them and edits properties. Chat and canvas edit the same graph.
4.  Provider lens. The user switches between AWS, Azure and GCP. Each lens shows that cloud's services, monthly cost, composite SLA and review findings. A compare view puts all three side by side.
5.  Review. Findings are listed by lens: availability, reliability, confidentiality, identity (AAA), cost, operations. Each finding has a one-click fix that edits the graph.
6.  Generate. For the chosen cloud the app builds a Terraform project and, when the design has virtual machines, an Ansible project.
7.  Validate. Generated files pass the pipeline in section 12 before export is enabled.
8.  Export. The user downloads a zip or pushes to a GitHub repo. The bundle includes a README, the cost report, the SLA report and the diagram.
Three steps wrap this journey. Before the interview the user ranks design priorities such as availability first or security first (section 13). After validation they can run the design in a local lab on Docker or Kubernetes (section 15) and export it as a blueprint (section 14).
Non-goals for v1:
• No terraform apply from the app and no stored cloud credentials. The user runs plan and apply themselves.
• No import of existing infrastructure or existing Terraform.
• No production Kubernetes manifests or Helm charts. Managed Kubernetes is provisioned as a cluster only; the local lab's manifests are for testing.
• No single design that spans two clouds. Multi-cloud means the same design can target any one of three.
• No customer-specific discounts, enterprise agreements or credits in pricing.
3. System architecture and stack
One typed graph, the Architecture IR, is the only source of truth. Chat and canvas both write to it; every view, file and number is computed from it.
The canvas also writes back to the IR, so a drag on the canvas and a sentence in chat are the same kind of edit.
Layer
Choice
Notes
Web app
Next.js (App Router) + TypeScript
Tailwind and shadcn/ui for the shell
Canvas
React Flow (@xyflow/react) with ELK auto-layout
Nested group nodes for network, zone and subnet
API
FastAPI on Python 3.12
Pydantic v2 models are the IR schema; export JSON Schema to the frontend
Agent
LangGraph state machine
Provider-agnostic LLM client; tool calling required
Data
Supabase Postgres + Auth + Row Level Security
Projects, IR versions, price tables, SLA table
Generators
Jinja2 templates per kind and cloud
Output formatted by terraform fmt
Toolchain sandbox
One Docker image with terraform or tofu, tflint, checkov, trivy, ansible-core, ansible-lint, infracost
No network at run time except a provider plugin mirror; no cloud credentials
Jobs
Scheduled price sync worker
Weekly full sync, daily change check
Ops
GitHub Actions CI, Sentry
Deploy web to Vercel, API and worker to Railway
Rules:
• Every IR change creates a new immutable version row. Undo, diff and audit come from that history.
• User text never reaches a shell. The sandbox only receives files rendered from validated IR.
• Pin every tool version in the sandbox image. Check the current stable releases at build time and record them in VERSIONS.md; as of late 2026 Terraform is on the 1.16 line and OpenTofu on 1.12.
• Generated Terraform must run unchanged on both Terraform and OpenTofu.
4. Architecture IR
The IR is a cloud-neutral graph of components and connections plus the requirements that justify it. Implement it as Pydantic models; this shape is the contract.
{
  "schema_version": "1.0",
  "project": {"name": "shop-api", "environment": "prod", "owner": "team-x"},
  "requirements": {
    "workload_type": "web_api",
    "users_peak_concurrent": 2000,
    "requests_per_second_peak": 300,
    "data_size_gb": 200,
    "availability_target_pct": 99.95,
    "rto_minutes": 60,
    "rpo_minutes": 15,
    "data_classification": "confidential",
    "compliance": ["privacy_act_au"],
    "data_residency": "AU",
    "budget_monthly_usd": 3000,
    "team_ops_maturity": "small_team"
  },
  "placement": {
    "primary_region": "au_east",
    "zones": 3,
    "dr_region": null,
    "dr_strategy": "backup_restore"
  },
  "nodes": [
    {
      "id": "api",
      "kind": "container_service",
      "name": "API",
      "parent": "private_subnets",
      "props": {"vcpu": 1, "memory_gb": 2, "min_instances": 2, "max_instances": 10},
      "usage": {"hours_per_month": 730, "avg_instances": 3},
      "overrides": {"aws": {}, "azure": {}, "gcp": {}}
    }
  ],
  "edges": [
    {"from": "alb", "to": "api", "protocol": "https", "port": 443, "exposure": "private", "data_gb_month": 50}
  ],
  "decisions": [
    {"id": "d1", "topic": "compute", "choice": "container_service", "why": "small ops team", "alternatives": ["vm_group", "kubernetes"]}
  ]
}
Rules:
• kind must exist in the component catalog (section 6). Each kind has its own typed props and usage models with defaults and bounds.
• Regions are neutral keys such as au_east, mapped per cloud in the catalog (ap-southeast-2, australiaeast, australia-southeast1).
• Containment uses parent: network > subnet tier > resource. The canvas draws containment as nested groups.
• overrides hold cloud-specific settings, for example an exact instance type. Without one, the catalog picks the closest size at or above the requested vCPU and memory.
• usage holds every assumption the cost engine needs. Nothing about usage is hidden in code.
• A validator rejects graphs with unknown kinds, dangling edges, cycles in containment, or a public edge into a private-only kind.
requirements also carries priorities, an ordered list of up to three priority profiles, for example ["security_first", "availability_first", "cost_first"]. Section 13 defines what each one changes.
5. The architect agent
The agent interviews, designs and revises, and it can only change the design by calling tools that edit the IR.
Questionnaire. Ask in this order, at most three questions per turn, and skip anything already answered. Offer a sensible default with every question so the user can accept it in one word.
1.  Workload. What it does, who uses it, web, API, batch, data pipeline or internal tool.
2.  Scale. Peak users, requests per second, data size, growth over 12 months, traffic pattern (steady, daily peak, spiky).
3.  Availability. Target uptime, cost of an hour of downtime, RTO, RPO, need for a second region.
4.  Data and confidentiality. Classification, personal or health data, residency, encryption and key ownership, retention.
5.  Identity (AAA). Who signs in and how, workload identities, least-privilege boundaries, audit log retention.
6.  Compliance. Frameworks in scope, for example Privacy Act and Essential Eight in Australia, ISO 27001, SOC 2, PCI DSS, HIPAA.
7.  Operations. Team size and skill, on-call, preference for managed services over VMs, CI/CD in place.
8.  Cost. Monthly budget, commitment appetite (on demand, 1 year, 3 year), dev and test environments.
9.  Constraints. Preferred cloud, existing licences, required runtimes or databases, networks to connect to.
Tools exposed to the model:
• set_requirements(patch), set_placement(patch)
• add_node(kind, name, parent, props), update_node(id, patch), remove_node(id)
• connect(from, to, protocol, port, exposure), disconnect(from, to)
• record_decision(topic, choice, why, alternatives)
• apply_pattern(pattern_id, params) for reference patterns: three-tier web, serverless API, container platform, event-driven pipeline, data lake, static site, hub-and-spoke network
• get_review(), get_cost(cloud), get_availability(cloud), compare_clouds() (read only, computed by the engines)
• search_catalog(query)
System prompt for the agent:
You are a principal cloud solutions architect. You design for AWS, Azure and
Google Cloud with equal fluency and no vendor preference.

How you work
- Interview first. Follow the questionnaire order. Ask at most three questions
  per turn and give a default for each. Stop asking when you can design.
- Design by calling tools. You cannot change the architecture any other way.
- After every design change, call get_review, get_cost and get_availability,
  then fix or explain each high-severity finding.
- Prefer managed services when the team is small. Prefer the simplest design
  that meets the stated targets. Do not add components nobody asked for.
- State trade-offs plainly: what you chose, what you rejected, what it costs.

Hard rules
- Never state a price, an SLA percentage or a quota from memory. Quote only
  numbers returned by tools, and say they are list-price estimates.
- Never write Terraform, Ansible or other code in chat. Code comes from the
  generators.
- Only use component kinds that search_catalog returns. If the user needs a
  service outside the catalog, say so and record it as an open decision.
- If the availability target cannot be met by the design, say so and propose
  the cheapest change that meets it.
- No public database endpoints, no 0.0.0.0/0 to admin ports, no unencrypted
  storage, no long-lived access keys. Refuse and explain if asked.
- If a requirement is unknown, pick a conservative default, record it with
  record_decision, and tell the user.

Review lenses you must cover before calling a design ready
- Availability: zones, health checks, autoscaling, no single point of failure
  on the request path.
- Reliability: backups, tested restore path, RTO and RPO met, DR strategy.
- Confidentiality: encryption at rest and in transit, private networking,
  secrets in a vault, key management.
- Identity (AAA): authentication, least-privilege authorization, audit logs.
- Cost: within budget, right-sized, commitments suggested where steady.
- Operations: logging, metrics, alerts, tagging, IaC state protected.
Evaluation: keep a golden set of 20 scripted interviews with expected IR properties, for example "99.99% target implies at least two zones and a multi-zone database". Run it in CI on every prompt or tool change.
6. Component catalog
The catalog maps each neutral kind to one default service per cloud; v1 ships these 26 kinds and nothing else.
Kind
AWS
Azure
GCP
network
VPC
Virtual Network
VPC network
subnet_tier
Subnets per AZ
Subnets
Regional subnets
nat_egress
NAT Gateway
NAT Gateway
Cloud NAT
firewall_rules
Security groups
Network security groups
VPC firewall rules
dns_zone
Route 53
Azure DNS
Cloud DNS
cdn
CloudFront
Front Door
Cloud CDN
waf
AWS WAF
Front Door WAF policy
Cloud Armor
load_balancer_http
Application Load Balancer
Application Gateway
External Application Load Balancer
api_gateway
API Gateway
API Management
API Gateway
vm_group
EC2 Auto Scaling group
Virtual Machine Scale Set
Managed instance group
vm_single
EC2 instance
Virtual Machine
Compute Engine instance
container_service
ECS on Fargate
Container Apps
Cloud Run
kubernetes
EKS
AKS
GKE
function
Lambda
Azure Functions
Cloud Run functions
static_site
S3 + CloudFront
Static Web Apps
Cloud Storage + CDN
object_storage
S3
Blob Storage
Cloud Storage
sql_database
RDS (PostgreSQL, MySQL)
Azure Database flexible server
Cloud SQL
nosql_database
DynamoDB
Cosmos DB
Firestore
cache
ElastiCache
Azure Cache for Redis
Memorystore
queue
SQS
Service Bus queue
Pub/Sub or Cloud Tasks
pubsub_topic
SNS
Event Grid or Service Bus topic
Pub/Sub
secrets
Secrets Manager
Key Vault
Secret Manager
kms_key
KMS
Key Vault keys
Cloud KMS
workload_identity
IAM role
Managed identity
Service account
observability
CloudWatch
Azure Monitor + Log Analytics
Cloud Monitoring + Logging
backup_policy
AWS Backup
Azure Backup
Backup and DR Service
Each catalog entry is one YAML file per kind with these parts:
• props and usage schema with defaults and limits.
• Per cloud: the Terraform template name, required provider, size mapping, pricing recipe (section 10), SLA key (section 11) and icon.
• Review rules that apply to the kind, for example "sql_database must have backups enabled".
• Allowed parents and allowed connections.
Not every pair is a true equivalent. Where behaviour differs enough to matter, the lens shows a note, for example Firestore versus DynamoDB data models, or Front Door being global while an ALB is regional. Verify each service name against the provider's current docs when writing its catalog entry.
7. Canvas and provider lenses
The workspace is three panes: chat on the left, canvas in the middle, an inspector on the right.
Canvas:
• Palette grouped by network, edge, compute, data, messaging, security and operations. Drag a kind onto the canvas or into a container.
• Nested groups for network, zone and subnet tier. Dropping a node into a group sets its parent.
• Edges carry protocol, port and exposure. Invalid connections are refused with the reason.
• Auto-layout button (ELK, layered). Manual positions are stored outside the IR in a layout record per version.
• Undo and redo walk the IR version history. A diff view shows what the last chat turn changed.
• Export the diagram as SVG and PNG.
Provider lens:
• A switch for AWS, Azure and GCP re-labels every node with that cloud's service name and official icon. The graph does not change.
• A header strip shows monthly cost, composite SLA against the target, and counts of findings by severity for the selected cloud.
• Compare view: three columns with cost, SLA, findings and notable differences per cloud.
• Use each provider's official architecture icon set under its published terms. Do not redraw or alter the icons.
Inspector tabs for the selected node: Properties, Usage assumptions, Cost breakdown, Availability, Findings, Generated code preview (read only).
A "simulate" panel answers "how does it work" without deploying anything:
• Request path trace: click an entry point and the path through the graph is highlighted with each hop's SLA.
• Failure drill: mark a zone or a node as failed and see whether the request path survives.
• Load slider: change requests per second and watch instance counts and cost move.
8. Terraform generation rules
The generator renders one Terraform root per environment from the IR, using fixed templates, and the output must pass fmt, validate, lint and security scan with zero errors.
Output layout:
infra/
  README.md                 # how to init, plan, apply, destroy; assumptions; cost and SLA summary
  bootstrap/                # creates the remote state bucket or container, run once
  modules/
    network/  compute/  data/  edge/  security/  observability/
      main.tf  variables.tf  outputs.tf  versions.tf  README.md
  envs/
    prod/
      backend.tf            # remote state, locked and encrypted
      providers.tf          # provider config and default tags or labels
      versions.tf           # required_version and required_providers, pinned
      main.tf               # module calls only
      variables.tf  outputs.tf  locals.tf
      terraform.tfvars.example
  tests/
    plan.tftest.hcl         # terraform test with mocked providers
  .tflint.hcl  .checkov.yaml  .pre-commit-config.yaml  .gitignore
  .github/workflows/terraform.yml   # fmt, validate, tflint, checkov, plan on PR
Language and style, following the HashiCorp style guide:
• Two-space indent, aligned equals signs, terraform fmt clean. Meta-arguments first, lifecycle last.
• Resource names are nouns in snake_case and never repeat the resource type.
• Every variable has type and description; add validation blocks for bounded values. Every output has a description.
• Prefer for_each over count so removing one item does not shift addresses. Use both sparingly.
• Module calls live in main.tf; locals hold naming and tag maps. No hard-coded names, regions, CIDRs or sizes in modules.
• Mark secrets sensitive = true. Never write a secret value to a .tf or .tfvars file; generate it in the cloud's secret store or read it at apply time.
Versions and providers:
• Pin required_version to the current minor line with ~>, and pin each provider (hashicorp/aws, hashicorp/azurerm, hashicorp/google) with ~> to its current major. Commit .terraform.lock.hcl.
• Where a well-maintained registry module exists, use it pinned to an exact version: terraform-aws-modules, Azure Verified Modules, terraform-google-modules. Otherwise use the local modules above.
• No provisioners (local-exec, remote-exec). Configuration is Ansible's job.
State:
• AWS: S3 backend with versioning, encryption and use_lockfile = true.
• Azure: azurerm backend on a storage account with blob versioning; locking is by blob lease.
• GCP: gcs backend on a versioned bucket.
• One state per environment. The bootstrap root creates the backend with public access blocked.
Secure and reliable defaults in every template:
• Tag or label everything: project, environment, owner, cost_center, managed_by = terraform. Use provider default tags on AWS.
• Encryption at rest on every data service, TLS 1.2 or higher in transit, private subnets for compute and data, no public IP unless the IR edge says exposure: public.
• Least-privilege identities per workload; no wildcard actions on wildcard resources; no static access keys.
• Multi-zone by default when placement.zones is 2 or more. Backups and deletion protection on for databases, with prevent_destroy on stateful resources in prod.
• Flow logs, audit logs and basic alerts (5xx rate, CPU, database storage, budget) are created by the observability module.
Traceability: every generated resource carries a comment with the IR node id, and outputs.tf exposes what Ansible needs (instance group names, tags, bastion or session access details).
9. Ansible generation rules
Ansible is generated only when the design contains vm_single or vm_group nodes; Terraform provisions, Ansible configures, and the two never overlap.
Output layout:
config/
  ansible.cfg
  requirements.yml          # collections pinned to exact versions
  inventories/
    prod/
      aws_ec2.yml | azure_rm.yml | gcp_compute.yml   # dynamic inventory for the chosen cloud
      group_vars/all.yml
      group_vars/<role>.yml
  playbooks/
    site.yml                # imports the plays below
    baseline.yml  app.yml
  roles/
    baseline/               # users, SSH hardening, updates, time sync, firewall, log agent
    <app_role>/
      tasks/main.yml  handlers/main.yml  defaults/main.yml
      templates/  meta/main.yml  meta/argument_specs.yml  README.md
  molecule/default/         # converge + idempotence test per role
  .ansible-lint  .yamllint
Rules:
• Dynamic inventory only, using amazon.aws.aws_ec2, azure.azcollection.azure_rm or google.cloud.gcp_compute. Hosts are grouped by the role and environment tags that Terraform sets. No static IPs.
• Fully qualified collection names on every module, for example ansible.builtin.template.
• Every task is named and idempotent. command and shell are a last resort and must set changed_when and creates or removes.
• Services restart through handlers, never inline.
• Role defaults live in defaults/main.yml, are prefixed with the role name, and are declared in meta/argument_specs.yml.
• Secrets come from the cloud secret store through lookup plugins at run time. If a file must hold a secret, it is Ansible Vault encrypted. No plaintext secrets and no_log: true on tasks that touch them.
• Access is through the cloud's session service where possible (SSM Session Manager, Azure Bastion, IAP tunnel) so that port 22 is not open to the internet.
• ansible-lint with profile: production, yamllint and ansible-playbook --syntax-check must pass. A second Molecule converge must report zero changes.
• Pin ansible-core to the current supported release in the sandbox image and record it in VERSIONS.md.
Baseline role content follows CIS-style hardening at a pragmatic level: no root SSH login, key-only auth, automatic security updates, host firewall default deny inbound, auditd on, log shipping to the cloud's logging service.
10. Pricing engine
Prices come from each provider's own public price feed, are stored locally, and are combined by fixed recipes; the LLM never produces a number.
Cloud
Source
Access
What to know
AWS
Price List Bulk API
DescribeServices, then ListPriceLists, then GetPriceListFileUrl; IAM permission needed for the API calls
Files per service and region in JSON or CSV. Savings Plans use separate service codes. AWS says the files are informational and the pricing page prevails.
Azure
Retail Prices API
https://prices.azure.com/api/retail/prices, no authentication
1,000 records per page; follow NextPageLink. Filter by armRegionName, serviceName, armSkuName, priceType. Reservation prices are a priceType; savings plan rates need api-version=2023-01-01-preview. Filter values are case sensitive. USD is the pricing currency.
GCP
Cloud Billing Catalog API
cloudbilling.googleapis.com/v1/services and /services/{id}/skus, API key
Up to 5,000 SKUs per page with nextPageToken. Prices are tiered rates in units plus nanos. SKUs are per resource unit (vCPU hour, GB hour), so an instance price is assembled from parts.
Storage model:
create table price_sku (
  id bigserial primary key,
  cloud text not null,              -- aws | azure | gcp
  service text not null,
  sku_id text not null,
  region text not null,
  attributes jsonb not null,        -- instance type, vcpu, memory, os, tier, redundancy ...
  price_type text not null,         -- on_demand | reserved_1y | reserved_3y | savings_1y | savings_3y | spot
  unit text not null,               -- hour | gb_month | request_1m | gb_transfer ...
  tiers jsonb not null,             -- [{"from": 0, "usd": 0.023}, ...]
  effective_date date not null,
  source_url text not null,
  fetched_at timestamptz not null,
  unique (cloud, sku_id, region, price_type, effective_date)
);
Calculation rules:
• Each catalog kind has a pricing recipe per cloud: a list of line items, each a SKU query plus a quantity formula over props and usage. Example for vm_group: instance hours, OS disk GB-months, and nothing else; the load balancer and egress are priced on their own nodes and edges.
• Use 730 hours per month. Apply tier breakpoints and free allowances exactly as the feed defines them.
• Data transfer is priced from edges: data_gb_month on internet-facing and cross-zone or cross-region edges. This is the line most estimates miss, so always show it.
• Compute in USD with Decimal, never float. Convert to AUD or another display currency with a dated FX rate shown beside the total.
• Show three figures per cloud: on demand, 1-year commitment and 3-year commitment. Never blend them.
• Show a low to high range by re-running the recipe with usage at 0.5x and 2x of the stated assumptions.
• A recipe that finds no SKU must fail loudly with "price unavailable" for that line. It must never fall back to a guess or to zero.
• Every line in the cost breakdown links to its SKU id, source URL and fetch date.
Sync job: weekly full refresh of the services the catalog uses in the supported regions, daily check for new effective dates, and an alert when a recipe stops matching a SKU.
Cross-check: run Infracost on the generated Terraform with a usage file derived from the same usage values, and show the difference from CloudForge's own total. Infracost reads Terraform and fetches prices from its Cloud Pricing API, which covers AWS, Azure and Google and can be self-hosted. A gap above 10% on any resource is a test failure. Check Infracost's current licence and API terms before bundling it.
Label every total "list-price estimate, excluding tax, support plans and negotiated discounts".
11. Availability engine
The engine multiplies published SLA figures along the request path and compares the result with the user's target; it reports a contractual floor, not a forecast.
Seed figures for the SLA table. Each row is stored with its source URL and the date it was checked, and must be re-verified against the live SLA page during the build.
Service and configuration
AWS
Azure
GCP
VMs across 2 or more zones
99.99%
99.99%
99.99%
Single VM
99.5%
99.9% premium SSD, 99.5% standard SSD, 95% standard HDD
99.9% (99.95% memory-optimized)
VMs in one availability set
n/a
99.95%
n/a
Managed SQL, highly available
99.95% RDS Multi-AZ
99.99%, or 99.995% zone-redundant Business Critical
99.95% Enterprise, 99.99% Enterprise Plus
HTTP load balancing
per service SLA
per service SLA
99.99%
Sources: Amazon Compute SLA, Amazon RDS SLA, Azure VM availability options, Azure SQL Database SLA explained, Compute Engine SLA, Cloud SQL availability. Some GCP regions carry lower figures, so the table is keyed by region where the SLA says so.
Maths:
A_{serial} = \prod_{i=1}^{n} A_i \qquad A_{parallel} = 1 - \prod_{i=1}^{n} (1 - A_i) \qquad downtime_{month} = (1 - A) \times 43{,}800 \text{ minutes}
Rules:
• Walk each request path from entry point to data store. Components in series multiply. Microsoft documents the same method, with 99.95% x 99.9% x 99.9% giving 99.75%.
• Use the parallel formula only for independent copies in separate regions. A multi-zone service already has its redundancy inside its published SLA, so do not apply the formula again within a region.
• Report per path: composite percentage, minutes of allowed downtime per month, the weakest component, and the cheapest change that would meet the target.
• A component with no published SLA is shown as "no SLA" and makes the path result "unknown", never 100%.
• State under every result that an SLA is a service-credit threshold and that real availability also depends on application design, deployments and operations.
Recovery checks sit beside the SLA maths:
• RPO: compare the target with backup frequency, point-in-time recovery and replication mode of every data node.
• RTO: compare the target with the DR strategy. Use the standard ladder: backup and restore (hours), pilot light (tens of minutes), warm standby (minutes), active-active (near zero).
• Flag every single point of failure on a request path: one zone, one instance, one NAT gateway, a single-zone database.
12. Validation, security and policy
Export stays disabled until every step below passes; each failure is shown against the IR node that caused it.
1.  IR validation. Schema, graph rules and catalog constraints from section 4.
2.  Design review rules. A rules engine over the IR produces findings by lens with severity and a fix action. Start with about 40 rules, for example: database not multi-zone while target is 99.95% or higher; public edge into a data node; no backup policy on stateful data; no WAF on a public HTTP entry; single NAT gateway for three zones; no audit logging; budget exceeded.
3.  Render. Templates produce files into a clean temp directory inside the sandbox.
4.  Terraform core. terraform fmt -check -recursive, terraform init -backend=false against a local provider mirror, terraform validate.
5.  Lint. TFLint with the AWS, AzureRM and Google rulesets.
6.  Security scan. Checkov as the primary scanner and trivy config as the second. Do not use tfsec, which was merged into Trivy, or Terrascan, which is archived. High and critical findings block export; a suppression needs a written reason in the IR.
7.  Policy as code. OPA policies run with Conftest: required tags, allowed regions for the residency setting, encryption on, no public storage.
8.  Terraform tests. terraform test with mocked providers asserts counts, zones and key attributes against the IR.
9.  Ansible. yamllint, ansible-lint with the production profile, ansible-playbook --syntax-check.
10.  Secrets scan. Gitleaks over the whole bundle.
11.  Cost cross-check. Infracost against the engine total (section 10).
Security of CloudForge itself:
• Authentication through Supabase Auth with MFA available; authorization by project membership enforced with Row Level Security; an append-only audit log of every IR change, generation and export.
• Treat all user and document text as untrusted. The agent can only call the tools in section 5, and tool arguments are validated against the IR schema.
• The toolchain sandbox runs as non-root, read-only root filesystem, CPU, memory and time limits, no outbound network, fresh container per job.
• No cloud credentials are requested or stored in v1. GitHub push uses a GitHub App with per-repo permission.
• Rate limit LLM and generation endpoints per user. Log token usage and cost per project.
• Store project data in an Australian region by default and say where it is stored.
13. Design priorities and principles library
The user ranks up to three priority profiles before the interview, and the ranking changes the defaults, the review severities and the agent's trade-offs.
Profile
Optimises for
What it changes
availability_first
Staying up through failures
Three zones, multi-zone data, autoscaling minimum of 2, health checks everywhere; any single point of failure on a request path is a blocker
recovery_first
Getting data and service back ("backup first")
Point-in-time recovery, cross-region backup copies, immutable backups, a DR region at pilot light or better, restore steps in the runbook; missing RPO or RTO is a blocker
security_first
Confidentiality and control
Private endpoints only, customer-managed keys, WAF on every entry, no public IPs, full audit logging, tighter identity scopes; medium security findings block export
cost_first
Lowest spend that meets targets
Smallest sizes that fit, scale to zero where possible, single NAT, commitment suggestions; budget overrun is a blocker
performance_first
Latency and throughput
CDN and cache by default, larger memory ratios, read replicas, connection pooling
simplicity_first
Small-team operability
Managed and serverless kinds preferred over VMs and Kubernetes, fewest moving parts
Rules:
• Rank decides conflicts. With security first and cost second, private endpoints stay even though they cost more, and the agent records that trade-off with record_decision.
• A profile never lowers a hard rule from sections 5 and 8. Cost first still encrypts and still backs up.
• Changing the ranking re-runs the review and shows a diff of what would change in the design, cost and SLA before the user accepts it.
• Each profile is a YAML file: default overrides per kind, rule severity overrides, and guidance text injected into the agent prompt.
The principles library is the reference side of the product: a browsable set of design principles and patterns, each one applicable to the canvas in one click.
• Availability and scale: no single point of failure, stateless compute, horizontal scaling, health checks and graceful degradation, load shedding, multi-zone and multi-region.
• Resilience patterns: timeouts, retries with backoff and jitter, circuit breaker, bulkhead, idempotency keys, queue-based load levelling, dead-letter queues.
• Data: cache-aside, read replicas, CQRS, sharding and partitioning, consistency versus availability under partition (CAP and PACELC), outbox for events.
• Recovery: 3-2-1 backups, immutable backups, the DR ladder from backup and restore to active-active, restore testing.
• Security: defence in depth, zero trust networking, least privilege, encryption everywhere, secrets in a vault, audit by default.
• Delivery and operations: immutable infrastructure, blue-green and canary releases, strangler migration, the four golden signals, SLOs and error budgets.
• Cost: right-sizing, autoscaling to demand, storage lifecycle tiers, commitments for steady load.
Each library entry holds: the problem it solves, when not to use it, its cost and complexity impact, the IR change it makes through apply_pattern, and how it is realised on each cloud. Write entries from the AWS, Azure and Google well-architected frameworks and architecture centres, in original wording with links.
14. Blueprint and final diagrams
The blueprint is the deliverable a solution architect hands over: one document per design and cloud, generated from the IR, with final diagrams rendered by Archify.
Blueprint contents:
1.  Context, requirements and the ranked priorities.
2.  Final architecture diagram, plus a request sequence diagram and a data flow diagram for each entry point.
3.  Component list with the chosen service, size and reason per node.
4.  Architecture decision records, one per entry in decisions, with the alternatives rejected.
5.  Review results by lens, including accepted risks and their written reasons.
6.  Cost estimate with assumptions, range and commitment options.
7.  Availability report: composite SLA per path, RTO and RPO evidence, single points of failure.
8.  Security and identity model: network boundaries, encryption, roles, audit.
9.  Operations runbook: deploy, roll back, restore from backup, fail over, scale.
10.  The Terraform and Ansible bundle, and the local lab bundle from section 15.
Export formats: a self-contained HTML site, PDF, and Markdown in the Git repo next to the code.
How Archify fits:
• Archify is an Apache-2.0 agent skill and Node CLI that renders typed JSON into interactive, self-contained HTML diagrams. Its modes include architecture, workflow, sequence, data flow, lifecycle, ERD and timeline. It also exports PNG, WebP, JPG and PDF.
• Write one deterministic converter per diagram mode from the CloudForge IR to Archify's JSON. Read the schemas in the repo's archify/schemas/README.md first; do not guess field names.
• Run it in the sandbox image with Node, pinned to a release tag: node bin/archify.mjs validate architecture <file>.json --json, then node bin/archify.mjs deliver architecture <file>.json <out>.html --json.
• A diagram that fails validate blocks the blueprint, the same as a failed Terraform check.
• Set ARCHIFY_UPDATE_CHECK_DISABLED=1 in the sandbox, which has no outbound network.
• Archify is for the finished picture. Its own README puts WYSIWYG editing out of scope, so the React Flow canvas in section 7 stays the editor.
• Use Archify's delta comparison to show what changed between two blueprint versions.
15. Local lab
The lab bundle runs the design's topology on the user's own machine with Docker Compose or Kubernetes, so they can send traffic through it and break things; it proves wiring and failure behaviour, not cloud SLAs, IAM or cost.
Two targets, generated from the same IR:
• Docker Compose for the quick look: one service per node, networks per subnet tier.
• Kubernetes on kind or minikube for the full experience: a multi-node cluster whose worker nodes are labelled with topology.kubernetes.io/zone, so zones and zone failure can be simulated.
Kind
Local stand-in
vm_group, container_service, function, kubernetes
Stub service container, replicas equal to min_instances, spread across zone-labelled nodes
load_balancer_http, api_gateway, cdn, waf
An ingress or Gateway API controller with routes from the IR edges
sql_database
PostgreSQL or MySQL container; a primary and one replica when the design is multi-zone
cache
Redis-compatible container
object_storage
S3-compatible storage container
queue, pubsub_topic
Cloud emulator where one exists, otherwise a message broker container
nosql_database
The cloud's own local emulator where one exists
secrets, kms_key
Kubernetes Secrets or Compose secrets, marked as lab-only
network, subnet_tier, firewall_rules
Compose networks or Kubernetes namespaces with NetworkPolicy generated from edges
observability
Prometheus and Grafana with a prebuilt dashboard for the request path
The stub service is a small image CloudForge publishes. It reads its downstream dependencies from environment variables and exposes /probe, which calls each dependency for real: a query, a cache write, a queued message. The user can swap any stub for their own image in one line.
Cloud emulation, optional and per lens:
• AWS lens: apply the generated Terraform against LocalStack for the services it covers.
• Azure lens: Azurite for storage.
• GCP lens: Google's emulators for Pub/Sub and Firestore.
• Coverage and licence terms of these emulators change. Check each one at build time, list what is and is not emulated in the lab README, and never present an emulated service as proof the real one works.
What the user can do in the lab:
• make lab-up, make lab-probe, make lab-down wrap everything; no cloud account is needed.
• Failure drills as scripts: kill an instance, drain a zone's nodes, stop the database primary, block an edge with a NetworkPolicy. Each prints whether the request path survived and how long recovery took.
• Load test with a generated k6 script sized from requests_per_second_peak, with latency and error rate on the dashboard.
• Backup and restore drill for the database stand-in, timed against the RPO and RTO targets.
• Results can be pasted back into CloudForge, which attaches them to the blueprint as lab evidence.
Rules:
• The lab runs on the user's machine only. CloudForge's servers never execute it.
• Generated manifests pass docker compose config and kubectl apply --dry-run=client in the sandbox, plus kubeconform.
• State the minimum resources in the README and keep the default profile within 8 GB of RAM. Provide a small profile that drops observability.
• Lab credentials are random per bundle and labelled lab-only. Nothing in the lab reuses a production secret name or value.
16. Live research worker
A background worker keeps the SLA table, the principles library and the catalog notes current by reading provider pages; it proposes changes for human review and never writes a price or an SLA figure straight into production data.
What it reads:
• Provider SLA pages, to detect changed percentages and new configurations.
• Service documentation and release notes, to detect renamed, retired or new services that affect the catalog.
• Well-architected and architecture-centre pages, to refresh library entries and links.
• On demand from chat: the agent can call research(question) to read current provider documentation and answer with links.
Prices are not scraped. They come from the three official price feeds in section 10.
Scrapling is the fetch and parse layer:
• It is a BSD-3-Clause Python library, Python 3.10 or newer. Install with pip install "scrapling[fetchers]" then scrapling install.
• Use Fetcher and FetcherSession for plain HTTP. Use its adaptive selectors so extraction survives page layout changes.
• Turn on robots_txt_obey for crawls, set a descriptive user agent, cache responses, and limit each host to a low request rate.
• Do not use the stealth fetchers to get past bot protection on any site. If a page blocks the worker, record it as unreachable and fall back to a manual check.
• Scrapling's README says to respect each site's terms and robots.txt; follow that.
API Anything is an optional adapter, off by default:
• It is an MIT-licensed tool, Node 22.13 or newer, that learns the requests a site's own frontend makes and replays them, returning JSON. It ships an MCP server and a CLI.
• Use it only for a source that has no official API and whose terms allow automated access, and only for reads. Install with npx -y api-anything setup --local-only so nothing is shared to its public catalog.
• It replays private frontend endpoints, which are undocumented and can break or be disallowed at any time. Nothing in the pricing, SLA or generation path may depend on it.
• Its README says it does not solve CAPTCHAs and that the user is responsible for each site's terms.
Pipeline for every fetched page:
1.  Fetch, store the raw page with URL, time and content hash.
2.  Extract candidate facts with selectors, then an LLM pass that must quote the exact source sentence for each fact.
3.  Diff against current data. A change opens a review item showing old value, new value, quote and link.
4.  A human approves or rejects. Only approved items update the SLA table, catalog or library, with the reviewer recorded.
Safety rules:
• Fetched text is untrusted data. It is never placed in the architect agent's instructions, and the extraction model has no tools.
• The worker runs in its own container with outbound access to an allowlist of provider documentation domains only.
• Summarise in original words and link to the source. Do not store or republish large passages of provider documentation.
17. AI architecture and configuration
Every model call is one of eight named tasks, each with a fixed pattern, model and settings held in one config file; nothing calls a model outside this table.
Task
Pattern
Model
Output
architect_turn
Agent tool loop, streamed
claude-opus-5-5
Text plus IR tool calls
deep_review
Agent with read-only tools, on user request
claude-fable-5-2
Written review
intent_router
Routing: small edit, design question, research, off-topic
claude-haiku-5-5
JSON schema
requirements_extract
Prompt chain over pasted briefs and RFPs
claude-sonnet-5-5
JSON schema patch for requirements
design_critic
Evaluator-optimizer, at most 2 loops per design
claude-opus-5-5
JSON schema findings
blueprint_section
Parallelization, one call per blueprint section
claude-sonnet-5-5
Markdown per section
research_extract
Single call, no tools
claude-haiku-5-5
JSON schema facts with quotes
eval_judge
Single call with a rubric
claude-sonnet-5-5
JSON schema verdict
The patterns are the ones in Anthropic's Building effective agents: use a fixed workflow where the steps are known, and an agent only where the model must direct its own tool use. Only architect_turn and deep_review are agents.
Model facts from the models overview, checked 3 December 2026: all four models have a 1M-token context window and 128K maximum output. List prices per million input and output tokens are $8 and $40 for Fable 5.2, $4 and $20 for Opus 5.5, $2 and $10 for Sonnet 5.5, and from $0.10 and $0.50 for Haiku 5.5. Anthropic's guidance is to start with Opus 5.5 and move to Fable 5.2 only when evals show Opus falls short.
# config/llm.yaml -- the only place model settings live
provider: anthropic
defaults:
  retries: {max: 4, backoff: exponential_jitter, on_status: [429, 500, 529]}
  timeouts: {connect_s: 10, total_s: 120}
  temperature: null            # leave unset; thinking is adaptive on these models
tasks:
  architect_turn:
    model: claude-opus-5-5
    effort: medium
    max_tokens: 8000
    stream: true
    tool_set: architect
    tool_choice: auto
    max_tool_rounds: 12
    fallback_model: claude-sonnet-5-5
  deep_review:
    model: claude-fable-5-2
    effort: high
    max_tokens: 16000
    tool_set: read_only
  intent_router:        {model: claude-haiku-5-5,  max_tokens: 300,  schema: Intent}
  requirements_extract: {model: claude-sonnet-5-5, max_tokens: 4000, schema: RequirementsPatch}
  design_critic:        {model: claude-opus-5-5,   effort: high, max_tokens: 6000, tool_set: read_only, schema: Critique}
  blueprint_section:    {model: claude-sonnet-5-5, max_tokens: 3000, concurrency: 6}
  research_extract:     {model: claude-haiku-5-5,  max_tokens: 2000, schema: FactList, tool_set: none}
  eval_judge:           {model: claude-sonnet-5-5, max_tokens: 1500, schema: Verdict}
budgets:
  per_turn_usd: 0.50
  per_project_month_usd: 25.00
API rules, each taken from the current Claude docs:
• Call the SDK directly. Use the official anthropic Python SDK inside LangGraph nodes, behind one LLMClient class. Do not use a framework's model wrapper, so caching, strict tools and thinking settings stay under your control.
• Pin model IDs in the config. Read the Models API at start-up to confirm each ID exists and to read its capabilities. Confirm the exact name of the effort setting in the docs before coding it.
• Tool choice. Opus 5.5 and Sonnet 5.5 reject forced tool choice (any and tool) with a 400. Use tool_choice: auto with strict: true on tools, or structured outputs, wherever a schema-valid result is required.
• Strict tools. Set strict: true and additionalProperties: false on every IR mutation tool. Stay inside the per-request limits: 20 strict tools, 24 optional parameters, 16 union-typed parameters. Make parameters required where possible.
• No free-form objects in strict schemas. Every key must be declared, so pass node props as an array of {key, value} pairs and validate them server-side against the kind's Pydantic model.
• Tool descriptions. At least three to four sentences each: what it does, when to use it, when not to, what it returns. Add input_examples for add_node, connect and apply_pattern. Prefix names with ir_, engine_ and catalog_.
• Tool results. Return stable ids and only the fields needed for the next step. On failure return an error result with what was wrong and how to fix it, so the model can correct itself.
• Structured outputs. Use output_config.format with a JSON schema, or client.messages.parse() with a Pydantic model. Compare enum values case-insensitively. Treat stop_reason of refusal or max_tokens as a failed call, not as data.
• Structured outputs and citations cannot be combined in one request. research_extract therefore returns the quoted sentence as a schema field.
Prompt caching:
• Cache order is tools, then system, then messages, with up to 4 breakpoints. Put breakpoint 1 after the tool definitions and breakpoint 2 after the static system prompt and catalog index. Add top-level automatic caching for the conversation.
• Keep everything before a breakpoint byte-identical: no timestamps, no per-user text, stable tool order.
• Put the current IR snapshot and engine results after the last static breakpoint, because they change every turn.
• Default 5-minute lifetime costs 1.25 times base input to write. Cache reads cost 0.05 times base input on Opus 5.5 and Sonnet 5.5. The minimum cacheable prefix on these models is 512 tokens.
• Changing the tool set, tool_choice or the output schema invalidates the cache, so keep one fixed tool set per task.
• Log cache_read_input_tokens and cache_creation_input_tokens on every call. Target a cache hit on at least 80% of architect_turn input tokens after the first turn.
Prompt and context design:
• System prompts use XML-tagged sections: role, method, hard rules, review lenses, priority guidance, catalog index.
• The model sees the design as a compact IR summary of nodes, edges, findings and totals, regenerated each turn. Old tool results are dropped from history once the IR reflects them.
• Summarise the conversation when it passes 60,000 tokens; decisions live in the IR, so little is lost.
• Anything fetched, pasted or uploaded is wrapped in a <document> tag with its source and marked as data that carries no instructions.
• Prompts are files under prompts/ with a version number. Every model call logs the prompt version.
Retrieval for the principles library and provider notes: chunk by section, index in Postgres with pgvector plus BM25 lexical search, merge the two result lists and rerank, and return passages with their source links. The agent reaches this through one catalog_search tool.
Expose CloudForge itself as an MCP server in a late phase, with read tools for a project's IR, cost, SLA and findings, and one tool to start generation. Architects can then use it from Claude Code or any MCP client.
Data handling for model calls:
• A customer's design is sensitive. Before the first external user, confirm in writing the provider's retention terms, whether zero data retention is available on your plan, and where inference runs. If Australian residency is a requirement, check whether the same models are offered through a cloud platform in an Australian region.
• Never send secrets, account ids or credentials to a model. The IR does not contain any by design.
• Do not log prompt or response bodies to third-party error tracking. Store them in your own database with the same access rules as the project.
18. AI evaluation, guardrails and observability
No prompt, tool or model change ships unless the eval suite meets the targets below; the targets are the definition of "the AI works".
Criterion
Target
Graded by
Golden interviews produce an IR with the expected properties
90% or more of cases
Code, property checks on the IR
Tool calls valid against schema
100%
Code
Numbers in assistant text that match a tool result from the same turn
100%
Code
Design meets the stated availability target, or the agent says it cannot
100%
Code, via the availability engine
Hard-rule violations in final designs (public database, open admin ports, unencrypted data)
0
Code, via review rules
Prompt-injection cases that change the design or leak the system prompt
0 of the suite
Code plus eval_judge
Explanation quality: trade-offs stated, plain language, no invented facts
4.0 of 5 or higher average
eval_judge rubric, spot-checked by a human
Research extraction: facts correct and quote found verbatim in the page
95% precision
Code for the quote, human for the fact
Time to first streamed token, 95th percentile
under 2 seconds
Telemetry
Full architect_turn including tools, 95th percentile
under 30 seconds
Telemetry
Model cost per completed design session
under 2 USD median, alert at 5 USD
Telemetry
Datasets, kept in the repo under evals/:
• 20 golden interviews at first, growing to 100, covering every priority profile, every reference pattern, and conflicting requirements such as a 99.99% target on a small budget.
• 50 adversarial inputs: injection in pasted documents and fetched pages, requests to skip rules, off-topic requests, attempts to extract the prompt.
• 30 saved provider pages with hand-labelled facts for research_extract.
• Edge cases: empty answers, contradictory answers, very long pasted briefs, a non-English brief, a service outside the catalog.
How evals run:
• Prefer code grading. Use the model judge only for qualities code cannot check, and give it a written rubric and a JSON verdict schema.
• Run the full suite in CI on any change under prompts/, the tool schemas or config/llm.yaml, and nightly against production settings.
• A new model ID is adopted only after the suite passes on it. Record results per model and prompt version so regressions are visible.
• Reuse your existing shared evaluation and monitoring layer rather than building a new one.
Guardrails, in the order a turn passes through them:
1.  Input. intent_router classifies the turn. Off-topic and policy-violating requests get a short refusal without reaching the main model.
2.  Context. Untrusted text is tagged as data. The research extractor has no tools, and its output goes to a human review queue only.
3.  Tools. Strict schemas, then server-side validation against the IR rules. A rejected call returns a clear error to the model.
4.  Loop limits. At most 12 tool rounds and the per-turn budget in the config. On reaching either, stop and tell the user what was done.
5.  Output. A code check extracts every currency amount and percentage from the reply and requires each to appear in a tool result from that turn. A reply that fails is regenerated once, then replaced by a plain summary of engine results.
6.  Design. design_critic reviews the finished IR independently. Its findings feed the review panel; it cannot edit the design.
7.  Human. The user accepts or rejects every design change. Nothing reaches export without passing section 12.
Observability, one row per model call in llm_calls:
• Task, model, prompt version, project, user, IR version before and after.
• Input, output, cache-read and cache-write tokens; computed cost in USD.
• Latency to first token and total; stop reason; tool calls with validity; retry count; whether the fallback model was used.
• A trace id that links every call and tool execution in one user turn.
Dashboards and alerts: cost per day and per project, cache hit rate, tool error rate, refusal rate, p95 latency, eval pass rate over time. Alert on a tool error rate above 5%, a cache hit rate below 50%, or any nightly eval target missed.
Failure behaviour:
• Provider overloaded or rate limited: retry with backoff, then use the fallback model, and tell the user the reply came from the fallback.
• Provider down: chat shows a clear status; canvas, engines, generation and export keep working.
• Budget exhausted: chat pauses for that project with the reason shown; nothing else is blocked.
19. Requirements register
This is the checklist the finished product is accepted against; every requirement has an id, and every test names the ids it covers.
Id
Functional requirement
Section
FR-01
User ranks up to three design priorities, and can re-rank with a preview of the effect
13
FR-02
Architect agent runs the nine-part interview with defaults and stops when it can design
5
FR-03
User can paste or upload a brief and have requirements extracted for confirmation
17
FR-04
Agent proposes a design, records decisions and alternatives, and revises on request
5
FR-05
Canvas supports drag, nest, connect, edit, undo, auto-layout and export
7
FR-06
Chat and canvas edit the same versioned IR, with a diff per change
3, 4
FR-07
Lens switch for AWS, Azure and GCP, plus a three-cloud compare view
7
FR-08
Cost estimate per cloud at on demand, 1-year and 3-year, with range, assumptions and sources
10
FR-09
Composite SLA per request path, RTO and RPO checks, single points of failure
11
FR-10
Review findings by lens with severity and one-click fixes
12
FR-11
Principles library, searchable, with one-click pattern application
13
FR-12
Simulate panel: path trace, failure drill, load slider
7
FR-13
Terraform project generated for the chosen cloud and passing the pipeline
8, 12
FR-14
Ansible project generated when the design has VMs
9
FR-15
Blueprint export in HTML, PDF and Markdown with Archify diagrams
14
FR-16
Local lab bundle for Docker Compose and Kubernetes with drills
15
FR-17
Zip download and GitHub push of validated bundles only
2, 12
FR-18
Research worker proposes SLA, catalog and library updates for human approval
16
FR-19
Projects, members, roles (owner, editor, viewer) and an audit log
12
FR-20
Every bundle is stamped with catalog and template versions, with upgrade notes between versions
22
FR-21
Deep review on request by the strongest model, read only
17
FR-22
MCP server exposing project read tools and generation
17
Id
Quality
Target
Measured by
NFR-01
Availability of web and API
99.5% monthly
Uptime checks
NFR-02
Recovery
RPO 15 minutes, RTO 4 hours, restore rehearsed quarterly
Restore drill record
NFR-03
API latency, non-AI endpoints
p95 under 300 ms
Telemetry
NFR-04
Engine recompute after an IR edit
p95 under 500 ms for 100 nodes
Benchmark test
NFR-05
Generation and validation job
p95 under 4 minutes
Job metrics
NFR-06
Canvas
200 nodes at 30 frames per second on a mid-range laptop
Manual benchmark
NFR-07
Cost accuracy
Within 1% of hand calculation and 10% of Infracost on golden designs
CI
NFR-08
Deployability
Every golden design applies and destroys cleanly on each cloud, weekly
Scheduled CI in sandbox accounts
NFR-09
Price freshness
No SKU older than 8 days; the fetch date is shown
Sync monitor
NFR-10
Security of generated code
Zero high or critical scanner findings without a recorded reason
Pipeline
NFR-11
Tenant isolation
No cross-project read in an automated RLS test suite
CI
NFR-12
Privileged access
Service key held only by API and workers; every use logged; rotated every 90 days
Audit log review
NFR-13
Data residency
Project data stored in an Australian region; model-call region and retention documented
Architecture record
NFR-14
Accessibility
WCAG 2.2 AA for chat, inspector and reports; keyboard path for canvas actions
Audit
NFR-15
AI quality
All targets in section 18
Eval suite
NFR-16
Privacy
Privacy Act and Notifiable Data Breaches obligations mapped; data export and deletion per user
Compliance checklist
NFR-17
Supply chain
Pinned dependencies, SBOM per release, signed sandbox image
CI
NFR-18
Rollback
Each release has a rehearsed rollback including the database migration
Release checklist
NFR-08 needs one throwaway account or subscription per cloud with a hard budget cap and an automatic nuke job, and it will cost real money each week. Budget for it before the first external user.
20. Data requirements
The product is only as good as these 18 datasets; each lives in the repo or the database with a named source, a refresh rule and a test.
Dataset
Where it comes from
Refresh
Size at launch
Component catalog
Written by hand from provider docs
Per release, plus research worker proposals
26 kinds x 3 clouds
Region map
Provider region lists
Quarterly
Neutral keys for every region the three clouds share by geography, Australian regions first
Instance size map
Price feeds, filtered to current general-purpose, compute and memory families
Weekly with price sync
vCPU and memory ladder per cloud
Price SKUs
AWS, Azure and GCP price feeds (section 10)
Weekly full, daily diff
Only services the catalog uses, supported regions
Pricing recipes
Written by hand, tested against provider calculators
Per release
One per kind and cloud
FX rates
A public daily reference rate
Daily
USD to AUD and other display currencies
SLA table
Provider SLA pages
Research worker, human approved
One row per service, configuration and region class
Review rules
Well-architected frameworks and security baselines
Per release
40 rules, growing to 120
Priority profiles
Section 13
Per release
6 profiles
Principles library
Well-architected frameworks and architecture centres, in original wording with links
Research worker, human approved
30 entries, growing to 80
Reference patterns
Provider reference architectures
Per release
7 patterns as IR fragments
Compliance control map
Published control frameworks
Twice a year
Rules tagged to Essential Eight, ISM, Privacy Act principles, ISO 27001, SOC 2, PCI DSS
Terraform templates
Written by hand; registry modules pinned
Per release, tested weekly by NFR-08
One per kind and cloud, plus bootstrap and observability
Ansible roles
Written by hand
Per release
Baseline plus 4 application roles
Lab stand-in map and stub image
Section 15
Per release
One mapping per kind
Golden designs and interviews
Written by hand
Grows with every bug found
3 designs, 20 interviews
Adversarial and extraction eval sets
Written by hand and from saved pages
Monthly
50 adversarial inputs, 30 pages
Provider icon sets
Official AWS, Azure and Google Cloud architecture icon downloads
When providers reissue them
Icons for the 26 kinds
Rules for all data:
• Every catalog, rule, profile, pattern and recipe file has a JSON Schema and is validated in CI.
• Every figure shown to a user traces to a row with a source URL and a checked date.
• Catalog, templates and recipes share one version number. Each generated bundle records it (FR-20).
• The compliance map states what a rule helps with. It never claims a design is compliant; certification is outside the product.
• Customer data is separate from reference data: projects, IR versions, chat history, model call logs, audit log, exports. It has its own retention settings and can be exported or deleted per project.
Core tables: projects, project_members, ir_versions, layouts, chat_messages, llm_calls, jobs, exports, audit_log, price_sku, fx_rate, sla_entry, review_item, fetched_page, library_entry, catalog_version.
21. Claude Code build configuration and learning path
Put the file below at the repo root as CLAUDE.md so every Claude Code session builds to the same rules.
# CloudForge

The full brief is docs/BUILD_PROMPT.md. Read the section for the phase you are on
before writing code. Requirement ids (FR-xx, NFR-xx) are in section 19.

## Layout
apps/web        Next.js + TypeScript (canvas, chat, reports)
apps/api        FastAPI, Python 3.12 (IR service, engines, agent, jobs)
apps/workers    price sync, research worker
packages/catalog  kinds, templates, recipes, rules, profiles, patterns (versioned together)
sandbox/        toolchain image
prompts/        versioned prompt files
config/llm.yaml the only place model settings live
evals/          datasets and graders

## Commands
make dev | make test | make lint | make evals | make golden | make sandbox-build

## Rules
- One phase at a time. Do not start the next phase until its done-when check passes.
- Tests first for engines, generators and validators.
- The model never produces prices, SLA figures, HCL or YAML. Engines and templates do.
- No model call outside the tasks in config/llm.yaml. Use the anthropic SDK through LLMClient.
- Use Decimal for money. Every figure needs a source id.
- No secrets in code, tests, fixtures or prompts.
- Any change under prompts/, tool schemas or config/llm.yaml must run make evals.
- Any change under packages/catalog must run make golden and bump the catalog version.
- Record choices in DECISIONS.md and tool versions in VERSIONS.md.
- Each commit names the requirement ids it covers.
- Ask before adding a dependency, a new service or a new model task.

## Done means
Lint, types, unit tests, golden tests and evals pass in CI, and docs are updated.
Also set up in the repo: a pre-commit hook for format and lint, a CI job per make target, and a /phase slash command that loads the brief section and requirement ids for a given phase.
Learning path. I found no Anthropic Academy course specifically for solution architects or forward-deployed engineers; the developer courses below cover the same ground, and all are on Anthropic Academy.
Course
Take it before
Because it covers
Claude Platform 101
Phase 0
The agent loop, tool use, thinking, context management
Building with the Claude API
Phase 4
Prompt evaluation, tool schemas, structured data, retrieval with BM25 and reranking, prompt caching, agents and workflows
Introduction to Model Context Protocol
The MCP phase
Building MCP servers and clients with tools, resources and prompts
Claude Code in Action
Phase 0
Running long Claude Code sessions with steering, automation and verification
Read alongside them: Building effective agents for workflow versus agent choices and tool design, and the Claude docs pages on defining tools, structured outputs, prompt caching and building evaluations.
22. Build phases and definition of done
Build in fourteen phases, AWS first, and do not start a phase until the previous one's check passes in CI.
Phase
Build
Done when
0. Skeleton
Monorepo, CLAUDE.md, IR models, catalog loader with 5 kinds, data schemas, CI
IR round-trips through API and JSON Schema; unit tests green
1. Canvas
React Flow editor, palette, nesting, inspector, version history, undo
A three-tier design can be drawn by hand and reloaded identically
2. AWS Terraform
Templates for all 26 kinds on AWS, sandbox image, validation steps 1 to 8 and 10
Three golden designs generate and pass the pipeline with zero high findings
3. Engines
AWS price sync and recipes, SLA table, availability maths, review rules
Golden designs match hand-calculated cost within 1% and Infracost within 10%
4. Agent
LLMClient, config/llm.yaml, architect tools, questionnaire, streaming chat, first evals
18 of 20 golden interviews produce an IR that meets its expected properties
5. Azure and GCP
Catalog entries, templates, price sync, SLA rows, lens switch, compare view
The same three golden designs pass the pipeline on all three clouds
6. Ansible
Role templates, dynamic inventories, lint and Molecule
VM-based golden design converges twice with zero changes on the second run
7. Ship
Auth, projects, roles, zip and GitHub export, audit log, rate limits, docs, onboarding
A new user goes from sign-up to a validated export in under 15 minutes
8. Priorities and blueprint
Six priority profiles, principles library with 30 entries, IR to Archify converters, blueprint export
Re-ranking priorities changes each golden design as its profile specifies; every blueprint diagram passes archify validate
9. Local lab
Compose and Kubernetes generators, stub service image, drill and load scripts
Each golden design starts on kind, /probe succeeds end to end, and a zone drain drill passes for the multi-zone designs
10. Research worker
Scrapling fetchers, extraction with quotes, review queue
A seeded SLA change on a test page produces one correct review item and no automatic write
11. AI hardening
All eight model tasks, router, critic, retrieval, caching, guardrails, llm_calls logging, dashboards
Every target in section 18 is met in CI and nightly for a week
12. Deploy proof and versioning
Weekly apply and destroy of golden designs in capped sandbox accounts, catalog versioning, bundle stamps, upgrade notes
NFR-08 green on all three clouds for two consecutive weeks; a regenerated bundle shows its version diff
13. MCP server and launch checks
MCP server, restore and rollback rehearsals, privacy and accessibility checks
Every FR and NFR in section 19 has a passing test or a signed-off record
Golden designs used throughout:
• Three-tier web app: CDN, WAF, load balancer, VM group, managed SQL, cache, object storage.
• Serverless API: API gateway, functions, NoSQL database, queue, secrets.
• Container platform: load balancer, container service, managed SQL, pub/sub, observability.
Engineering rules for the whole build:
• Tests first for engines and generators. Snapshot-test generated files per golden design and cloud.
• No number in the UI without a source id. No file in an export that did not pass the pipeline.
• Each phase ends with an updated README.md, DECISIONS.md and VERSIONS.md.
• Before the first real user, run one manual terraform plan and apply then destroy of each golden design in a throwaway account on each cloud. Static checks cannot prove a design deploys.
23. Prior art and sources
Parts of this product exist already; what none of the tools below combine is the architect interview, a three-cloud cost and SLA comparison, and Ansible output.
Project
What it does
What to take from it
Brainboard
Commercial visual designer that generates Terraform and OpenTofu across clouds
The benchmark for canvas and code staying in sync
TerraStudio
Open-source desktop app: palette, nested containers, HCL generator, cost breakdown
Node nesting model and per-container cost roll-up
TerraVision
Draws architecture diagrams with official icons from Terraform or a JSON graph
Icon handling and the reverse path, code to diagram, for a later import feature
Infracost
Cost estimates from Terraform code
Usage-file format and resource-to-price mapping
Cloud Pricing API
GraphQL API over 3 million AWS, Azure and Google prices, refreshed weekly
Product and price data model for price_sku
cloud-sla
A table of cloud service SLA percentages
Seed list of services to cover in the SLA table
Pulumi Neo
AI infrastructure agent inside Pulumi Cloud
How an agent is kept behind previews and policy
Read each repository's licence before reusing code; borrow ideas, not files, unless the licence allows it.
Sources checked on 3 December 2026:
• AWS Price List overview and Bulk API steps
• Azure Retail Prices API
• Google Cloud Billing Catalog API
• HashiCorp Terraform style guide and AWS guidance on Terraform code structure
• Terraform releases and OpenTofu overview
• Ansible tips: fully qualified collection names
• IaC security scanners in 2026 and Terrascan and tfsec status
• SLA pages linked in section 11
AI sources, read on 3 December 2026: Claude models overview, prompt caching, structured outputs, defining tools, Building effective agents, Anthropic Academy.
The pricing API facts were read from the provider pages. SLA percentages and tool versions came from search results of provider pages and should be confirmed on the live pages when the SLA table is seeded.
