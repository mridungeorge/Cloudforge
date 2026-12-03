"""Google Cloud Terraform from a design (brief sections 11 and 12). Deterministic.

Built so far: the serverless kinds. A design that needs anything else is refused by name.
"""

from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.common import (
    GITIGNORE,
    PRECOMMIT,
    TERRAFORM_VERSION,
    Design,
    GenerationError,
    Map,
    ci_workflow,
    module_call,
    output,
    slug,
    variable,
)
from cloudforge.generate.hcl import Expr, attributes, to_hcl
from cloudforge.ir.models import ArchitectureIR, Node

SUPPORTED = {
    "api_gateway",
    "backup_policy",
    "function",
    "nosql_database",
    "observability",
    "queue",
    "secrets",
}
PROVIDERS = {
    "google": ("hashicorp/google", "~> 8.0"),
    "google-beta": ("hashicorp/google-beta", "~> 8.0"),
    "random": ("hashicorp/random", "~> 3.0"),
    "archive": ("hashicorp/archive", "~> 2.0"),
}
TFLINT_GOOGLE = "0.41.0"
MAP_NAMES = {
    "security": ["workloads", "secrets", "secret_access"],
    "data": ["tables", "table_access", "queues", "publishers", "consumers"],
    "compute": ["functions", "invokers"],
    "edge": ["apis"],
}
# The runtime, the files of a placeholder that answers 503 until real code is published.
RUNTIMES = {
    "python": (
        "python312",
        {
            "main.py": (
                "import functions_framework\n\n\n"
                "@functions_framework.http\n"
                "def handler(request):\n"
                '    return ("not deployed yet", 503)\n'
            ),
            "requirements.txt": "functions-framework\n",
        },
    ),
    "nodejs": (
        "nodejs22",
        {
            "index.js": "exports.handler = (req, res) => res.status(503).send('not deployed');\n",
            "package.json": '{"main": "index.js"}\n',
        },
    ),
}
MAX_ACK_SECONDS = 600
DELIVERY_ATTEMPTS = range(5, 101)
MAX_BACKUP_DAYS = 98
GATEWAY = "gateway"
INVOKER = "queue_invoker"
GATEWAY_REGION = "australia-southeast1"
AUDITED = ("datastore.googleapis.com", "pubsub.googleapis.com", "secretmanager.googleapis.com")
BASE_SERVICES = ("iam.googleapis.com", "logging.googleapis.com", "monitoring.googleapis.com")
KIND_SERVICES = {
    "function": (
        "artifactregistry.googleapis.com",
        "cloudbuild.googleapis.com",
        "cloudfunctions.googleapis.com",
        "run.googleapis.com",
        "storage.googleapis.com",
    ),
    "nosql_database": ("firestore.googleapis.com",),
    "queue": ("pubsub.googleapis.com",),
    "secrets": ("secretmanager.googleapis.com",),
    "api_gateway": (
        "apigateway.googleapis.com",
        "servicecontrol.googleapis.com",
        "servicemanagement.googleapis.com",
    ),
}


def _env_name(node_id: str) -> str:
    return node_id.upper().replace("-", "_")


def _data(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    backups: dict[str, tuple[Node, int]] = {}
    for policy in d.of("backup_policy"):
        for _, target in d.out(policy.id):
            if target.kind != "nosql_database":
                raise GenerationError(
                    f"{policy.id} -> {target.id}: backing up {target.kind} is not built "
                    "for Google Cloud yet"
                )
            backups[target.id] = (policy, d.props(policy)["retention_days"])

    for node in d.of("nosql_database"):
        p = d.props(node)
        days = None
        if node.id in backups:
            policy, days = backups[node.id]
            if days > MAX_BACKUP_DAYS:
                gaps.append(
                    f"`{policy.id}` asks to keep `{node.id}` backups for {days} days. Scheduled "
                    f"Firestore backups are set to {MAX_BACKUP_DAYS} days, the longest this "
                    "generator uses. Add an export job if you need the rest."
                )
                days = MAX_BACKUP_DAYS
        maps["tables"].add(
            node.id,
            {
                "point_in_time_recovery": p["point_in_time_recovery"],
                "backup_retention_days": days,
            },
        )
        gaps.append(
            f"`{node.id}`: Firestore has no partition key setting, so "
            f"`{p['partition_key']}` is not applied. Use it as the document id."
        )

    for node in d.of("queue"):
        p = d.props(node)
        ack = p["visibility_timeout_seconds"]
        if not 10 <= ack <= MAX_ACK_SECONDS:
            raise GenerationError(
                f"{node.id}: a Pub/Sub acknowledgement deadline lasts 10 to {MAX_ACK_SECONDS} "
                f"seconds, not {ack}"
            )
        attempts = p["max_receive_count"]
        if attempts not in DELIVERY_ATTEMPTS:
            raise GenerationError(
                f"{node.id}: Pub/Sub dead-lettering allows 5 to 100 delivery attempts, "
                f"not {attempts}"
            )
        maps["queues"].add(
            node.id, {"ack_deadline_seconds": ack, "max_delivery_attempts": attempts}
        )
        consumers = [t for _, t in d.out(node.id)]
        if len(consumers) > 1:
            raise GenerationError(
                f"{node.id}: a queue with more than one consumer is not built for Google Cloud yet"
            )
        for target in consumers:
            maps["consumers"].add(
                node.id,
                {
                    "url": Expr(f'module.compute.function_urls["{target.id}"]'),
                    "invoker": Expr(f'module.security.service_accounts["{INVOKER}"]'),
                },
                f"ir edge: {node.id} -> {target.id}",
            )
            maps["invokers"].add(
                f"{node.id}.{target.id}",
                {"function": target.id, "caller": INVOKER},
                f"ir edge: {node.id} -> {target.id}",
            )


def _identities(d: Design, maps: dict[str, Map]) -> None:
    for node in d.of("secrets"):
        maps["secrets"].add(
            node.id, {"recovery_window_days": d.props(node)["recovery_window_days"]}
        )
    for node in d.of("function"):
        maps["workloads"].add(node.id, {"kind": "function"}, f"ir node: {node.id} (identity)")
        for _, target in d.out(node.id):
            key, comment = f"{node.id}.{target.id}", f"ir edge: {node.id} -> {target.id}"
            match target.kind:
                case "nosql_database":
                    maps["table_access"].add(
                        key, {"table": target.id, "workload": node.id}, comment
                    )
                case "queue":
                    maps["publishers"].add(key, {"queue": target.id, "workload": node.id}, comment)
                case "secrets":
                    maps["secret_access"].add(
                        key, {"secret": target.id, "workload": node.id}, comment
                    )
                case _:
                    raise GenerationError(
                        f"{node.id} -> {target.id}: a function using {target.kind} is not built "
                        "for Google Cloud yet"
                    )
    if maps["consumers"].values:
        maps["workloads"].add(INVOKER, {"kind": "caller"}, "identity Pub/Sub calls functions with")
    if d.of("api_gateway"):
        maps["workloads"].add(GATEWAY, {"kind": "caller"}, "identity the API gateway calls with")


def _settings(d: Design, node: Node) -> dict[str, Any]:
    """What the code needs to find the things its edges point at. Names only, never values."""
    settings: dict[str, Any] = {"CLOUDFORGE_NODE": node.id}
    for _, target in d.out(node.id):
        t = target.id
        match target.kind:
            case "nosql_database":
                settings[f"FIRESTORE_DATABASE_{_env_name(t)}"] = Expr(
                    f'module.data.table_names["{t}"]'
                )
            case "queue":
                settings[f"TOPIC_{_env_name(t)}"] = Expr(f'module.data.queue_topics["{t}"]')
            case "secrets":
                settings[f"SECRET_{_env_name(t)}"] = Expr(f'module.security.secret_ids["{t}"]')
    return settings


def _compute(d: Design, maps: dict[str, Map]) -> None:
    for node in d.of("function"):
        p = d.props(node)
        runtime, source = RUNTIMES[p["runtime"]]
        maps["functions"].add(
            node.id,
            {
                "runtime": runtime,
                "source_files": source,
                "memory_mb": p["memory_mb"],
                "timeout_seconds": p["timeout_seconds"],
                "public": bool(d.into(node.id, "api_gateway")),
                "settings": _settings(d, node),
            },
        )


def _edge(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("api_gateway"):
        p = d.props(node)
        routes: dict[str, str] = {}
        for index, (_, target) in enumerate(d.out(node.id)):
            if target.kind != "function":
                raise GenerationError(
                    f"{node.id} -> {target.id}: only function backends are built for Google Cloud"
                )
            routes[target.id] = "/" if index == 0 else f"/{target.id}"
            maps["invokers"].add(
                f"{node.id}.{target.id}",
                {"function": target.id, "caller": GATEWAY},
                f"ir edge: {node.id} -> {target.id}",
            )
        if not routes:
            raise GenerationError(f"{node.id}: an API gateway needs at least one backend")
        maps["apis"].add(node.id, {"require_auth": p["require_auth"], "routes": routes})
        gaps.append(
            f"`{node.id}`: no rate limit is applied. The design asks for {p['throttle_rps']} "
            "requests a second; API Gateway needs quotas and API keys for that."
        )
        if not p["require_auth"]:
            gaps.append(f"`{node.id}` accepts calls from anyone, as the design asks.")


def _required_providers(names: list[str]) -> str:
    blocks = []
    for name in names:
        source, version = PROVIDERS[name]
        pairs = [("source", to_hcl(source)), ("version", to_hcl(version))]
        blocks.append(f"    {name} = {{\n{attributes(pairs, 3)}\n    }}")
    return (
        f'terraform {{\n  required_version = "{TERRAFORM_VERSION}"\n\n'
        "  required_providers {\n" + "\n".join(blocks) + "\n  }\n}\n"
    )


def _provider(name: str) -> str:
    return (
        f'provider "{name}" {{\n'
        "  project        = var.project_id\n"
        "  region         = var.region\n"
        "  default_labels = local.labels\n"
        "}\n"
    )


def generate(ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    """Return every file of the project, keyed by path. Deterministic for a given input."""
    d = Design(ir, catalog)
    missing = [f"{n.id} ({n.kind})" for n in ir.nodes if n.kind not in SUPPORTED]
    if missing:
        raise GenerationError(f"not built for Google Cloud yet: {', '.join(missing)}")

    maps = {name: Map() for names in MAP_NAMES.values() for name in names}
    gaps: list[str] = []
    _data(d, maps, gaps)
    _identities(d, maps)
    _compute(d, maps)
    _edge(d, maps, gaps)

    has_data = any(maps[m].values for m in MAP_NAMES["data"])
    has_functions = bool(maps["functions"].values)
    has_apis = bool(maps["apis"].values)
    used = ["security"]
    used += [m for m, here in (("data", has_data), ("compute", has_functions)) if here]
    used += ["edge"] if has_apis else []
    used.append("observability")

    environment = ir.project.environment
    name = slug(f"{ir.project.name}-{environment}")[:20].rstrip("-")
    region = catalog.regions[ir.placement.primary_region].gcp
    observability = next(iter(d.of("observability")), None)
    obs = d.props(observability) if observability else None
    retention = obs["log_retention_days"] if obs else 365
    budget = ir.requirements.budget_monthly_usd

    variables = [
        variable("name", "string", "Prefix for every resource name.", name),
        variable("environment", "string", "Environment name.", environment),
        variable("region", "string", "Google Cloud region for the deployment.", region),
        variable("owner", "string", "Owner label.", slug(ir.project.owner)),
        variable("cost_center", "string", "Cost centre label.", "unassigned"),
    ]
    tfvars = [f"name   = {to_hcl(name)}", f"region = {to_hcl(region)}"]
    mock_vars: dict[str, Any] = {}

    def require(var: str, description: str, example: str, mock: str) -> None:
        variables.append(variable(var, "string", description))
        tfvars.append(f"{var} = {to_hcl(example)}")
        mock_vars[var] = mock

    require("project_id", "Project to deploy into.", "PROJECT_ID", "example-project")
    if has_apis:
        gateway_region = region if region == GATEWAY_REGION else GATEWAY_REGION
        variables.append(
            variable("gateway_region", "string", "Region of the API gateway.", gateway_region)
        )
        if region != gateway_region:
            gaps.append(
                f"The API gateway is placed in `{gateway_region}`, not `{region}`. Check which "
                "regions offer API Gateway before you change `gateway_region`."
            )
        if any(v["require_auth"] for v in maps["apis"].values.values()):
            require(
                "api_audience",
                "Audience that callers' Google ID tokens must carry.",
                "https://api.example.com",
                "https://api.example.com",
            )
        else:
            variables.append(variable("api_audience", "string", "Unused: no authentication.", ""))
    if obs is None:
        require("alert_email", "Address for alerts.", "ops@example.com", "a@b.co")
    if budget:
        require("billing_account", "Billing account id.", "000000-000000-000000", "000000-000000-0")

    services = set(BASE_SERVICES)
    for node in ir.nodes:
        services.update(KIND_SERVICES.get(node.kind, ()))
    if budget:
        services.add("billingbudgets.googleapis.com")

    locals_text = [
        "locals {",
        "  labels = {",
        "    project     = " + to_hcl(slug(ir.project.name)),
        "    environment = var.environment",
        "    owner       = var.owner",
        "    cost_center = var.cost_center",
        '    managed_by  = "terraform"',
        "  }",
        "",
        f"  services = {to_hcl(sorted(services), 1)}",
        f"  audited_services = {to_hcl(sorted(AUDITED), 1)}",
    ]
    for module in used:
        for map_name in MAP_NAMES.get(module, []):
            entry = maps[map_name]
            locals_text.append("")
            locals_text.append(f"  {map_name} = {to_hcl(entry.values, 1, comments=entry.comments)}")
    for node in d.of("backup_policy", "observability"):
        locals_text.append(f"\n  # ir node: {node.id}")
        if node.kind == "observability":
            assert obs is not None
            locals_text.append(f"  alert_email = {to_hcl(obs['alert_email'])}")
        else:
            targets = [t.id for _, t in d.out(node.id)]
            locals_text.append(f"  # Sets the backup settings of: {', '.join(targets) or 'none'}")
    for node in d.of("api_gateway"):
        locals_text.append(f"\n  # ir node: {node.id} is defined in apis above.")
    locals_text.append("}\n")

    def local(*names: str) -> dict[str, Any]:
        return {n: Expr(f"local.{n}") for n in names}

    calls = [
        module_call(
            "security",
            {
                "name": Expr("var.name"),
                "region": Expr("var.region"),
                "project_id": Expr("var.project_id"),
            }
            | local("services", "audited_services", *MAP_NAMES["security"]),
        )
    ]
    base = {"name": Expr("var.name")}
    project = Expr("var.project_id")
    if has_data:
        calls.append(
            module_call(
                "data",
                base
                | {
                    "region": Expr("var.region"),
                    "project_id": project,
                    "project_number": Expr("module.security.project_number"),
                    "protect": environment == "prod",
                    "members": Expr("module.security.members"),
                }
                | local(*MAP_NAMES["data"]),
            )
        )
    if has_functions:
        calls.append(
            module_call(
                "compute",
                base
                | {
                    "region": Expr("var.region"),
                    "project_id": project,
                    "suffix": Expr("module.security.suffix"),
                    "service_accounts": Expr("module.security.service_accounts"),
                    "members": Expr("module.security.members"),
                }
                | local(*MAP_NAMES["compute"]),
            )
        )
    if has_apis:
        calls.append(
            module_call(
                "edge",
                base
                | {
                    "gateway_region": Expr("var.gateway_region"),
                    "api_audience": Expr("var.api_audience"),
                    "gateway_service_account": Expr(
                        f'module.security.service_accounts["{GATEWAY}"]'
                    ),
                    "function_urls": Expr("module.compute.function_urls"),
                }
                | local(*MAP_NAMES["edge"]),
            )
        )
    observe: dict[str, Any] = base | {
        "project_id": project,
        "project_number": Expr("module.security.project_number"),
        "log_retention_days": retention,
        "alert_email": Expr("local.alert_email" if obs else "var.alert_email"),
        "services": Expr("module.compute.function_names") if has_functions else {},
        "dead_letter_subscriptions": (
            Expr("module.data.dead_letter_subscriptions") if maps["queues"].values else {}
        ),
    }
    if budget:
        observe["monthly_budget_usd"] = float(budget)
        observe["billing_account"] = Expr("var.billing_account")
    calls.append(module_call("observability", observe))

    outputs = [output("project_id", "Everything is in this project.", "var.project_id")]
    if has_functions:
        outputs.append(
            output("function_names", "Publish code to these.", "module.compute.function_names")
        )
    if has_apis:
        outputs.append(output("api_endpoints", "API host names.", "module.edge.api_endpoints"))

    providers = ["google"] + (["google-beta"] if has_apis else []) + ["random"]
    providers += ["archive"] if has_functions else []
    env = f"infra/envs/{environment}"
    files = {
        f"{env}/main.tf": "\n".join(calls),
        f"{env}/locals.tf": "\n".join(locals_text),
        f"{env}/variables.tf": "\n".join(variables),
        f"{env}/outputs.tf": "\n".join(outputs),
        f"{env}/providers.tf": "\n".join(_provider(p) for p in providers if p.startswith("google")),
        f"{env}/versions.tf": _required_providers(providers),
        f"{env}/backend.tf": (
            "# Supply the bucket from the bootstrap output:\n"
            '#   terraform init -backend-config="bucket=NAME"\n'
            'terraform {\n  backend "gcs" {\n'
            f"    prefix = {to_hcl(f'{name}/terraform')}\n  }}\n}}\n"
        ),
        f"{env}/terraform.tfvars.example": "\n".join(tfvars) + "\n",
        f"{env}/tests/plan.tftest.hcl": _tests(maps, mock_vars, has_apis),
    }

    templates = catalog.root / "templates" / "gcp"
    for module in used:
        folder = templates / "modules" / module
        for source in sorted(folder.glob("*.tf")):
            files[f"infra/modules/{module}/{source.name}"] = source.read_text("utf-8")
        versions = _module_providers(folder.glob("*.tf"))
        files[f"infra/modules/{module}/versions.tf"] = _required_providers(versions)
    files["infra/bootstrap/main.tf"] = (templates / "bootstrap" / "main.tf").read_text("utf-8")
    files.update(_support_files(name, region, environment, catalog.version, gaps))
    return files


def _module_providers(sources: Any) -> list[str]:
    """The providers a module's templates actually use, so none is declared unused."""
    text = "\n".join(path.read_text("utf-8") for path in sources)
    uses = {
        "google": 'resource "google_' in text or 'data "google_' in text,
        "google-beta": "provider = google-beta" in text,
        "random": 'resource "random_' in text,
        "archive": 'data "archive_' in text,
    }
    return [name for name, used in uses.items() if used]


def _tests(maps: dict[str, Map], mock_vars: dict[str, Any], has_apis: bool) -> str:
    """terraform test with mocked providers: checks counts against the IR."""
    project = {"project_id": "example-project", "number": "123456789012"}
    mocks = [
        'mock_provider "google" {\n  mock_data "google_project" {\n'
        f"    defaults = {to_hcl(project, 2)}\n  }}\n}}\n"
    ]
    if has_apis:
        mocks.append('mock_provider "google-beta" {}\n')
    mocks.append('mock_provider "random" {}\n')

    asserts = []
    for map_name, expression, label in (
        ("functions", "module.compute.function_names", "functions"),
        ("tables", "module.data.table_names", "databases"),
        ("queues", "module.data.queue_topics", "queues"),
        ("secrets", "module.security.secret_ids", "secrets"),
        ("workloads", "module.security.service_accounts", "identities"),
        ("apis", "module.edge.api_endpoints", "APIs"),
    ):
        count = len(maps[map_name].values)
        if count:
            asserts.append((f"length({expression}) == {count}", f"expected {count} {label}"))

    run = 'run "plan_matches_design" {\n  command = plan\n'
    if mock_vars:
        values = attributes([(k, to_hcl(v, 2)) for k, v in mock_vars.items()], 2)
        run += f"\n  variables {{\n{values}\n  }}\n"
    for condition, message in asserts:
        run += (
            f"\n  assert {{\n    condition     = {condition}\n"
            f"    error_message = {to_hcl(message)}\n  }}\n"
        )
    return "\n".join([*mocks, run + "}\n"])


def _support_files(
    name: str, region: str, environment: str, catalog_version: str, gaps: list[str]
) -> dict[str, str]:
    listed = "\n".join(f"- {gap}" for gap in gaps) or "- None recorded."
    readme = f"""# Infrastructure (Google Cloud)

Generated by CloudForge from catalog {catalog_version}.
Region `{region}`, environment `{environment}`, name prefix `{name}`.

## Gaps compared with the design

{listed}

## Apply

1. `cd bootstrap && terraform init && terraform apply` creates the state bucket (once).
2. `cd ../envs/{environment} && cp terraform.tfvars.example terraform.tfvars`, then fill it in.
3. `terraform init -backend-config="bucket=NAME"`.
4. `terraform plan -out tfplan`, review it, then `terraform apply tfplan`.

The account running this needs rights to enable APIs and to grant roles in the project.
The first apply enables APIs; if a resource fails because an API is still starting, apply again.

## Destroy

In `prod`, databases have delete protection. Remove it deliberately before `terraform destroy`.

## Assumptions

- Encryption at rest uses Google-managed keys.
- Functions are created with placeholder code that answers 503; publish code from your delivery
  pipeline. Each function runs at most 40 instances.
- Secret values are added outside Terraform.
- Runtime versions, queue limits and backup limits were not checked against Google's
  documentation when this generator was built. `terraform plan` and the first apply are the check.

## Cost and availability

Not included. Google Cloud prices and SLA figures are not loaded, so treat this project as
unpriced and without an availability estimate.
"""
    tflint = f"""plugin "terraform" {{
  enabled = true
  preset  = "recommended"
}}

plugin "google" {{
  enabled = true
  version = "{TFLINT_GOOGLE}"
  source  = "github.com/terraform-linters/tflint-ruleset-google"
}}
"""
    return {
        "infra/README.md": readme,
        "infra/.tflint.hcl": tflint,
        "infra/.checkov.yaml": "framework:\n  - terraform\ncompact: true\nquiet: true\n",
        "infra/.pre-commit-config.yaml": PRECOMMIT,
        "infra/.gitignore": GITIGNORE,
        "infra/.github/workflows/terraform.yml": ci_workflow(environment),
    }
