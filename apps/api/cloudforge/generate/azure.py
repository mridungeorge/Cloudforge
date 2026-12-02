"""Render an Azure Terraform project from the IR.

Built so far: the serverless kinds. Other kinds are refused by name rather than skipped, so a
bundle never silently leaves part of the design out.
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

PROVIDERS = {
    "azurerm": ("hashicorp/azurerm", "~> 5.0"),
    "random": ("hashicorp/random", "~> 3.0"),
}
TFLINT_AZURERM = "0.33.0"
SUPPORTED = {
    "api_gateway",
    "backup_policy",
    "function",
    "kms_key",
    "nosql_database",
    "observability",
    "queue",
    "secrets",
    "workload_identity",
}
RUNTIMES = {"python": ("python", "3.12"), "nodejs": ("node", "22")}
FLEX_MEMORY = (512, 2048, 4096)
COSMOS_MAX_BACKUP_DAYS = 30
MAX_LOCK_SECONDS = 300
GATEWAY = "gateway.identity"  # node ids cannot contain a dot, so this never collides
MODULE_PROVIDERS = {"security": ["azurerm", "random"]}
MAP_NAMES = {
    "security": ["secrets", "kms_keys", "workload_roles"],
    "data": ["tables", "table_access", "queues"],
    "compute": ["functions"],
    "edge": ["apis", "api_functions"],
}


def _env_name(node_id: str) -> str:
    return node_id.upper().replace("-", "_")


def _data(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    backups = {
        target.id: (policy, d.props(policy)["retention_days"])
        for policy in d.of("backup_policy")
        for _, target in d.out(policy.id)
    }
    for node in d.of("nosql_database"):
        p = d.props(node)
        tier = None
        if node.id in backups:
            policy, days = backups[node.id]
            tier = "Continuous7Days" if days <= 7 else "Continuous30Days"
            if days > COSMOS_MAX_BACKUP_DAYS:
                gaps.append(
                    f"`{policy.id}` asks to keep `{node.id}` backups for {days} days. Cosmos DB "
                    f"continuous backup keeps at most {COSMOS_MAX_BACKUP_DAYS} days. Add an export "
                    "job if you need the rest."
                )
        elif p["point_in_time_recovery"]:
            tier = "Continuous30Days"
        maps["tables"].add(
            node.id, {"partition_key": p["partition_key"], "continuous_backup_tier": tier}
        )
    for node in d.of("queue"):
        p = d.props(node)
        lock = p["visibility_timeout_seconds"]
        if not 5 <= lock <= MAX_LOCK_SECONDS:
            raise GenerationError(
                f"{node.id}: a Service Bus lock lasts 5 to {MAX_LOCK_SECONDS} seconds, not {lock}"
            )
        maps["queues"].add(
            node.id, {"lock_seconds": lock, "max_receive_count": p["max_receive_count"]}
        )


def _grant(role: str, scope: str | None = None, secret: str | None = None) -> dict[str, Any]:
    return {"role": role, "scope": Expr(scope) if scope else None, "secret": secret}


def _identities(d: Design, maps: dict[str, Map]) -> None:
    for node in d.of("kms_key"):
        maps["kms_keys"].add(
            node.id, {"deletion_window_days": d.props(node)["deletion_window_days"]}
        )
    for node in d.of("secrets"):
        maps["secrets"].add(
            node.id, {"recovery_window_days": d.props(node)["recovery_window_days"]}
        )
    for node in d.of("function", "workload_identity"):
        assignments: dict[str, Any] = {}

        for _, target in d.out(node.id):
            t = target.id
            match target.kind:
                case "queue":
                    assignments[f"send.{t}"] = _grant(
                        "Azure Service Bus Data Sender", f'module.data.queue_ids["{t}"]'
                    )
                case "secrets":
                    assignments[f"read.{t}"] = _grant("Key Vault Secrets User", secret=t)
                case "nosql_database":
                    maps["table_access"].add(
                        f"{node.id}.{t}",
                        {
                            "table": t,
                            "principal_id": Expr(f'module.security.principal_ids["{node.id}"]'),
                        },
                        f"ir edge: {node.id} -> {t}",
                    )
        for _, source in d.into(node.id, "queue"):
            assert source is not None
            assignments[f"receive.{source.id}"] = _grant(
                "Azure Service Bus Data Receiver", f'module.data.queue_ids["{source.id}"]'
            )
        maps["workload_roles"].add(
            node.id, {"assignments": assignments}, f"ir node: {node.id} (identity)"
        )
    if d.of("api_gateway"):
        maps["workload_roles"].add(
            GATEWAY, {"assignments": {}}, "identity API Management uses to call functions"
        )


def _settings(d: Design, node: Node) -> dict[str, Any]:
    """What the code needs to find the things its edges point at. Names only, never keys."""
    settings: dict[str, Any] = {"CLOUDFORGE_NODE": node.id}
    for _, target in d.out(node.id):
        t = target.id
        match target.kind:
            case "queue":
                settings["SERVICEBUS_NAMESPACE"] = Expr("module.data.namespace_fqdn")
                settings[f"QUEUE_{_env_name(t)}"] = t
            case "nosql_database":
                settings[f"COSMOS_ENDPOINT_{_env_name(t)}"] = Expr(
                    f'module.data.table_endpoints["{t}"]'
                )
            case "secrets":
                settings[f"KEY_VAULT_URI_{_env_name(t)}"] = Expr(
                    f'module.security.secret_vault_uris["{t}"]'
                )
    for _, source in d.into(node.id, "queue"):
        assert source is not None
        settings["ServiceBusConnection__fullyQualifiedNamespace"] = Expr(
            "module.data.namespace_fqdn"
        )
        settings["ServiceBusConnection__credential"] = "managedidentity"
        settings["ServiceBusConnection__clientId"] = Expr(
            f'module.security.client_ids["{node.id}"]'
        )
        settings["QUEUE_NAME"] = source.id
    return settings


def _compute(d: Design, maps: dict[str, Map]) -> None:
    for node in d.of("function"):
        p = d.props(node)
        memory = next((m for m in FLEX_MEMORY if m >= p["memory_mb"]), None)
        if memory is None:
            raise GenerationError(
                f"{node.id}: Flex Consumption offers at most {FLEX_MEMORY[-1]} MB"
            )
        runtime, version = RUNTIMES[p["runtime"]]
        minutes, seconds = divmod(p["timeout_seconds"], 60)
        maps["functions"].add(
            node.id,
            {
                "runtime_name": runtime,
                "runtime_version": version,
                "memory_mb": memory,
                "timeout": f"00:{minutes:02d}:{seconds:02d}",
                "identity_id": Expr(f'module.security.identity_ids["{node.id}"]'),
                "client_id": Expr(f'module.security.client_ids["{node.id}"]'),
                "principal_id": Expr(f'module.security.principal_ids["{node.id}"]'),
                "behind_gateway": bool(d.into(node.id, "api_gateway")),
                "settings": _settings(d, node),
            },
        )


def _edge(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("api_gateway"):
        p = d.props(node)
        maps["apis"].add(
            node.id, {"require_auth": p["require_auth"], "throttle_rps": p["throttle_rps"]}
        )
        if p["require_auth"]:
            gaps.append(
                f"`{node.id}` limits each subscription to {p['throttle_rps'] * 60} calls a minute. "
                "The consumption tier has no separate burst limit."
            )
        else:
            gaps.append(
                f"`{node.id}` does not require a subscription, so no rate limit is applied."
            )
        for index, (_, target) in enumerate(d.out(node.id)):
            if target.kind != "function":
                raise GenerationError(
                    f"{node.id} -> {target.id}: only function backends are built for Azure"
                )
            maps["api_functions"].add(
                f"{node.id}.{target.id}",
                {
                    "api": node.id,
                    "function": target.id,
                    "path": "" if index == 0 else target.id,
                    "hostname": Expr(f'module.compute.function_hostnames["{target.id}"]'),
                },
                f"ir edge: {node.id} -> {target.id}",
            )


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


PROVIDER_BLOCK = """provider "azurerm" {
  features {}

  subscription_id     = var.subscription_id
  storage_use_azuread = true
}
"""


def generate(ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    """Return every file of the project, keyed by path. Deterministic for a given input."""
    d = Design(ir, catalog)
    missing = [f"{n.id} ({n.kind})" for n in ir.nodes if n.kind not in SUPPORTED]
    if missing:
        raise GenerationError(f"not built for Azure yet: {', '.join(missing)}")

    maps = {name: Map() for names in MAP_NAMES.values() for name in names}
    gaps: list[str] = []
    _data(d, maps, gaps)
    _identities(d, maps)
    _compute(d, maps)
    _edge(d, maps, gaps)

    has_data = bool(maps["tables"].values or maps["queues"].values)
    has_compute = bool(maps["functions"].values)
    has_edge = bool(maps["apis"].values)
    present = {"security": True, "data": has_data, "compute": has_compute, "edge": has_edge}
    used = [m for m, here in present.items() if here] + ["observability"]

    environment = ir.project.environment
    name = slug(f"{ir.project.name}-{environment}")[:20].rstrip("-")
    location = catalog.regions[ir.placement.primary_region].azure
    zone_redundant = ir.placement.zones > 1
    observability = next(iter(d.of("observability")), None)
    obs = d.props(observability) if observability else None
    retention = obs["log_retention_days"] if obs else 365
    budget = ir.requirements.budget_monthly_usd

    variables = [
        variable("name", "string", "Prefix for every resource name.", name),
        variable("environment", "string", "Environment name.", environment),
        variable("location", "string", "Azure region for the deployment.", location),
        variable("owner", "string", "Owner tag.", ir.project.owner),
        variable("cost_center", "string", "Cost centre tag.", "unassigned"),
    ]
    tfvars = [f"name     = {to_hcl(name)}", f"location = {to_hcl(location)}"]
    mock_vars: dict[str, Any] = {}

    def require(var: str, description: str, example: str, mock: str) -> None:
        variables.append(variable(var, "string", description))
        tfvars.append(f"{var} = {to_hcl(example)}")
        mock_vars[var] = mock

    zero = "00000000-0000-0000-0000-000000000000"
    require("subscription_id", "Subscription to deploy into.", "SUBSCRIPTION_ID", zero)
    if has_edge:
        require(
            "backend_client_id",
            "Client id of an Entra app registration that stands for the backend functions.",
            "APP_REGISTRATION_CLIENT_ID",
            "11111111-1111-1111-1111-111111111111",
        )
    if obs is None:
        require("alert_email", "Address for alerts.", "ops@example.com", "a@b.co")
    if budget:
        require(
            "budget_start_date",
            "First day of the current month, as YYYY-MM-01T00:00:00Z.",
            "YYYY-MM-01T00:00:00Z",
            "2027-01-01T00:00:00Z",
        )

    locals_text = [
        "locals {",
        "  tags = {",
        "    project     = " + to_hcl(ir.project.name),
        "    environment = var.environment",
        "    owner       = var.owner",
        "    cost_center = var.cost_center",
        '    managed_by  = "terraform"',
        "  }",
    ]
    for module in used:
        for map_name in MAP_NAMES.get(module, []):
            entry = maps[map_name]
            locals_text.append("")
            locals_text.append(f"  {map_name} = {to_hcl(entry.values, 1, comments=entry.comments)}")
    # Nodes that shape settings rather than create their own map entry.
    for node in d.of("backup_policy", "observability"):
        locals_text.append(f"\n  # ir node: {node.id}")
        if node.kind == "observability":
            assert obs is not None
            locals_text.append(f"  alert_email = {to_hcl(obs['alert_email'])}")
        else:
            targets = [t.id for _, t in d.out(node.id)]
            locals_text.append(f"  # Sets the backup settings of: {', '.join(targets) or 'none'}")
    locals_text.append("}\n")

    def local(*names: str) -> dict[str, Any]:
        return {n: Expr(f"local.{n}") for n in names}

    email = Expr("local.alert_email" if obs else "var.alert_email")
    base = {
        "name": Expr("var.name"),
        "location": Expr("module.security.location"),
        "resource_group_name": Expr("module.security.resource_group_name"),
        "suffix": Expr("module.security.suffix"),
        "tags": Expr("local.tags"),
    }
    calls = [
        module_call(
            "security",
            {
                "name": Expr("var.name"),
                "location": Expr("var.location"),
                "tags": Expr("local.tags"),
                "log_retention_days": retention,
            }
            | local(*MAP_NAMES["security"]),
        )
    ]
    if has_data:
        calls.append(
            module_call(
                "data", base | {"zone_redundant": zone_redundant} | local(*MAP_NAMES["data"])
            )
        )
    if has_compute:
        arguments = base | {
            "zone_redundant": zone_redundant,
            "workspace_id": Expr("module.security.workspace_id"),
            "tenant_id": Expr("module.security.tenant_id"),
        }
        if has_edge:
            arguments["backend_client_id"] = Expr("var.backend_client_id")
            arguments["gateway_client_id"] = Expr(f'module.security.client_ids["{GATEWAY}"]')
        calls.append(module_call("compute", arguments | local(*MAP_NAMES["compute"])))
    if has_edge:
        calls.append(
            module_call(
                "edge",
                base
                | {
                    "publisher_email": email,
                    "backend_client_id": Expr("var.backend_client_id"),
                    "gateway_identity_id": Expr(f'module.security.identity_ids["{GATEWAY}"]'),
                    "gateway_client_id": Expr(f'module.security.client_ids["{GATEWAY}"]'),
                }
                | local(*MAP_NAMES["edge"]),
            )
        )

    sources: dict[str, Any] = {}
    for key in maps["secrets"].values:
        sources[f"vault.{key}"] = Expr(f'module.security.secret_vault_ids["{key}"]')
    for key in maps["tables"].values:
        sources[f"table.{key}"] = Expr(f'module.data.table_account_ids["{key}"]')
    if maps["queues"].values:
        sources["servicebus"] = Expr("module.data.namespace_id")
    for key in maps["apis"].values:
        sources[f"api.{key}"] = Expr(f'module.edge.api_ids["{key}"]')
    observe: dict[str, Any] = {
        "name": Expr("var.name"),
        "resource_group_name": Expr("module.security.resource_group_name"),
        "resource_group_id": Expr("module.security.resource_group_id"),
        "subscription_id": Expr("var.subscription_id"),
        "tags": Expr("local.tags"),
        "workspace_id": Expr("module.security.workspace_id"),
        "alert_email": email,
        "log_sources": sources,
    }
    if has_compute:
        observe["insights_ids"] = {"app": Expr("module.compute.insights_id")}
    if maps["queues"].values:
        observe["servicebus_namespace_ids"] = {"bus": Expr("module.data.namespace_id")}
    if budget:
        observe["monthly_budget_usd"] = float(budget)
        observe["budget_start_date"] = Expr("var.budget_start_date")
    calls.append(module_call("observability", observe))

    outputs = [
        output("resource_group", "Everything is in this group.",
               "module.security.resource_group_name"),
    ]  # fmt: skip
    if has_compute:
        outputs.append(
            output("function_names", "Publish code to these.", "module.compute.function_names")
        )
    if has_edge:
        outputs.append(output("api_endpoints", "API addresses.", "module.edge.api_endpoints"))

    env = f"infra/envs/{environment}"
    files = {
        f"{env}/main.tf": "\n".join(calls),
        f"{env}/locals.tf": "\n".join(locals_text),
        f"{env}/variables.tf": "\n".join(variables),
        f"{env}/outputs.tf": "\n".join(outputs),
        f"{env}/providers.tf": PROVIDER_BLOCK,
        f"{env}/versions.tf": _required_providers(["azurerm", "random"]),
        f"{env}/backend.tf": (
            "# Supply the account from the bootstrap output:\n"
            '#   terraform init -backend-config="resource_group_name=NAME" \\\n'
            '#     -backend-config="storage_account_name=NAME"\n'
            'terraform {\n  backend "azurerm" {\n'
            '    container_name   = "tfstate"\n'
            f"    key              = {to_hcl(f'{name}/terraform.tfstate')}\n"
            "    use_azuread_auth = true\n  }\n}\n"
        ),
        f"{env}/terraform.tfvars.example": "\n".join(tfvars) + "\n",
        f"{env}/tests/plan.tftest.hcl": _tests(maps, mock_vars),
    }

    templates = catalog.root / "templates" / "azure"
    for module in used:
        for path in sorted((templates / "modules" / module).glob("*.tf")):
            text = path.read_text("utf-8")
            if path.name == "main.tf":
                lifecycle = (
                    "lifecycle {\n    prevent_destroy = true\n  }" if environment == "prod" else ""
                )
                text = text.replace("# stateful", lifecycle).replace("\n  \n}", "\n}")
            files[f"infra/modules/{module}/{path.name}"] = text
        files[f"infra/modules/{module}/versions.tf"] = _required_providers(
            MODULE_PROVIDERS.get(module, ["azurerm"])
        )
        files[f"infra/modules/{module}/README.md"] = (
            f"# {module}\n\nInputs are described in `variables.tf`, outputs in `outputs.tf`.\n"
        )

    files["infra/bootstrap/main.tf"] = (templates / "bootstrap" / "main.tf").read_text("utf-8")
    files["infra/bootstrap/variables.tf"] = "\n".join(
        [
            variable("name", "string", "Prefix for the state resource group.", name),
            variable("location", "string", "Region of the state account.", location),
            variable("subscription_id", "string", "Subscription that holds the state."),
        ]
    )
    files["infra/bootstrap/outputs.tf"] = "\n".join(
        [
            output("resource_group_name", "Pass to terraform init.",
                   "azurerm_resource_group.state.name"),
            output("storage_account_name", "Pass to terraform init.",
                   "azurerm_storage_account.state.name"),
        ]
    )  # fmt: skip
    files["infra/bootstrap/versions.tf"] = (
        _required_providers(["azurerm", "random"]) + "\n" + PROVIDER_BLOCK
    )
    files.update(_support_files(name, location, environment, catalog.version, gaps))
    return dict(sorted(files.items()))


def _tests(maps: dict[str, Map], mock_vars: dict[str, Any]) -> str:
    """terraform test with mocked providers: checks counts against the IR."""
    client = {
        "tenant_id": "22222222-2222-2222-2222-222222222222",
        "subscription_id": "00000000-0000-0000-0000-000000000000",
        "object_id": "33333333-3333-3333-3333-333333333333",
        "client_id": "44444444-4444-4444-4444-444444444444",
    }
    mock = (
        'mock_provider "azurerm" {\n  mock_data "azurerm_client_config" {\n'
        f"    defaults = {to_hcl(client, 2)}\n  }}\n}}\n"
    )
    asserts = []
    for map_name, expression, label in (
        ("functions", "module.compute.function_names", "function apps"),
        ("tables", "module.data.table_account_ids", "tables"),
        ("queues", "module.data.queue_ids", "queues"),
        ("secrets", "module.security.secret_vault_ids", "secret vaults"),
        ("workload_roles", "module.security.identity_ids", "identities"),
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
    return "\n".join([mock, 'mock_provider "random" {}\n', run + "}\n"])


def _support_files(
    name: str, location: str, environment: str, catalog_version: str, gaps: list[str]
) -> dict[str, str]:
    listed = "\n".join(f"- {gap}" for gap in gaps) or "- None recorded."
    readme = f"""# Infrastructure (Azure)

Generated by CloudForge from catalog {catalog_version}.
Region `{location}`, environment `{environment}`, name prefix `{name}`.

## Gaps compared with the design

{listed}

## Apply

1. `cd bootstrap && terraform init && terraform apply` creates the state account (once).
   Give yourself the Storage Blob Data Contributor role on it.
2. Create an Entra app registration for the backend and put its client id in tfvars, if asked.
3. `cd ../envs/{environment} && cp terraform.tfvars.example terraform.tfvars`, then fill it in.
4. `terraform init` with `-backend-config` for `resource_group_name` and `storage_account_name`.
5. `terraform plan -out tfplan`, review it, then `terraform apply tfplan`.

The account running this needs rights to create role assignments.

## Destroy

In `prod`, stateful resources have `prevent_destroy`. Remove it deliberately before
`terraform destroy`. Key vaults keep purge protection for their retention period.

## Assumptions

- There is no virtual network in this design, so data services are reachable on their public
  endpoints and protected by Entra ID roles. Local and shared keys are disabled.
- Encryption at rest uses Microsoft-managed keys. A drawn encryption key is created but not
  attached to the services.
- Function apps are created empty; publish code from your delivery pipeline.
- Secret values are written outside Terraform.

## Cost and availability

Not included yet. Azure prices and SLA figures are not loaded, so treat this project as unpriced
and without an availability estimate.
"""
    tflint = f"""plugin "terraform" {{
  enabled = true
  preset  = "recommended"
}}

plugin "azurerm" {{
  enabled = true
  version = "{TFLINT_AZURERM}"
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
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
