"""Google Cloud Terraform from a design (brief sections 11 and 12). Deterministic.

Built: the kinds the golden designs use. Anything else is refused by name.
"""

from pathlib import Path
from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.generate import gcp_platform as platform
from cloudforge.generate.common import (
    GITIGNORE,
    PRECOMMIT,
    TERRAFORM_VERSION,
    Design,
    GenerationError,
    Map,
    allowed_regions,
    bootstrap_tags,
    ci_workflow,
    module_call,
    output,
    policy_data,
    root_variables,
    slug,
    variable,
)
from cloudforge.generate.hcl import Expr, attributes, to_hcl
from cloudforge.ir.models import ArchitectureIR, Node

SUPPORTED = {
    "api_gateway",
    "backup_policy",
    "cache",
    "cdn",
    "container_service",
    "dns_zone",
    "firewall_rules",
    "function",
    "kms_key",
    "load_balancer_http",
    "nat_egress",
    "network",
    "nosql_database",
    "object_storage",
    "observability",
    "pubsub_topic",
    "queue",
    "secrets",
    "sql_database",
    "subnet_tier",
    "vm_group",
    "waf",
    "workload_identity",
    "vm_single",
    "kubernetes",
    "static_site",
}
PROVIDERS = {
    "google": ("hashicorp/google", "~> 8.0"),
    "google-beta": ("hashicorp/google-beta", "~> 8.0"),
    "random": ("hashicorp/random", "~> 3.0"),
    "archive": ("hashicorp/archive", "~> 2.0"),
}
TFLINT_GOOGLE = "0.41.0"
MAP_NAMES = {
    "security": ["workloads", "secrets", "secret_access", "kms_keys"],
    "network": ["subnets", "firewall_rules"],
    "data": [
        "tables",
        "table_access",
        "queues",
        "publishers",
        "consumers",
        "topics",
        "topic_publishers",
        "buckets",
        "bucket_access",
    ],
    "database": ["sql_databases", "sql_access", "caches"],
    "compute": ["functions", "invokers", "services", "vm_groups", "vms", "clusters"],
    "edge": ["apis", "load_balancers", "dns_zones"],
    "site": ["static_sites"],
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
    "pubsub_topic": ("pubsub.googleapis.com",),
    "network": ("compute.googleapis.com",),
    "load_balancer_http": ("compute.googleapis.com",),
    "container_service": ("run.googleapis.com",),
    "vm_group": ("compute.googleapis.com",),
    "static_site": ("compute.googleapis.com", "storage.googleapis.com"),
    "vm_single": ("compute.googleapis.com", "iap.googleapis.com"),
    "kubernetes": ("compute.googleapis.com", "container.googleapis.com"),
    "sql_database": (
        "secretmanager.googleapis.com",
        "servicenetworking.googleapis.com",
        "sqladmin.googleapis.com",
    ),
    "cache": ("redis.googleapis.com", "servicenetworking.googleapis.com"),
    "object_storage": ("storage.googleapis.com",),
    "kms_key": ("cloudkms.googleapis.com",),
    "dns_zone": ("dns.googleapis.com",),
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
            if target.kind == "sql_database":
                continue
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
        sources = [s.id for _, s in d.into(node.id, "pubsub_topic") if s is not None]
        if sources and (len(sources) > 1 or len(d.into(node.id)) > 1):
            raise GenerationError(
                f"{node.id}: a queue fed by a topic can have no other source on Google Cloud"
            )
        maps["queues"].add(
            node.id,
            {
                "ack_deadline_seconds": ack,
                "max_delivery_attempts": attempts,
                "source_topic": sources[0] if sources else None,
            },
        )
        consumers = [t for _, t in d.out(node.id)]
        if len(consumers) > 1:
            raise GenerationError(
                f"{node.id}: a queue with more than one consumer is not built for Google Cloud yet"
            )
        for target in consumers:
            if target.kind != "function":
                raise GenerationError(
                    f"{node.id} -> {target.id}: only functions consume queues on Google Cloud"
                )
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
    for node in d.of(
        "function", "container_service", "vm_group", "vm_single", "kubernetes", "workload_identity"
    ):
        maps["workloads"].add(node.id, {"kind": node.kind}, f"ir node: {node.id} (identity)")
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
                case "pubsub_topic":
                    maps["topic_publishers"].add(
                        key, {"topic": target.id, "workload": node.id}, comment
                    )
                case "sql_database":
                    maps["sql_access"].add(
                        key, {"database": target.id, "workload": node.id}, comment
                    )
                case "object_storage":
                    maps["bucket_access"].add(
                        key, {"bucket": target.id, "workload": node.id}, comment
                    )
                case "cache":
                    pass  # reached over the private network with the AUTH string
                case _:
                    raise GenerationError(
                        f"{node.id} -> {target.id}: using {target.kind} from {node.kind} "
                        "is not built for Google Cloud yet"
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
            case "pubsub_topic":
                settings[f"TOPIC_{_env_name(t)}"] = Expr(f'module.data.topic_ids["{t}"]')
            case "object_storage":
                settings[f"BUCKET_{_env_name(t)}"] = Expr(f'module.data.bucket_names["{t}"]')
            case "sql_database":
                settings[f"SQL_HOST_{_env_name(t)}"] = Expr(f'module.database.sql_hosts["{t}"]')
                settings[f"SQL_PASSWORD_SECRET_{_env_name(t)}"] = Expr(
                    f'module.database.sql_secret_ids["{t}"]'
                )
            case "cache":
                settings[f"REDIS_HOST_{_env_name(t)}"] = Expr(f'module.database.cache_hosts["{t}"]')
                settings[f"REDIS_PORT_{_env_name(t)}"] = Expr(f'module.database.cache_ports["{t}"]')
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
    ir = d.ir  # without the provider services, which NOT_INCLUDED.md lists
    missing = [f"{n.id} ({n.kind})" for n in ir.nodes if n.kind not in SUPPORTED]
    if missing:
        raise GenerationError(f"not built for Google Cloud yet: {', '.join(missing)}")

    environment = ir.project.environment
    name = slug(f"{ir.project.name}-{environment}")[:20].rstrip("-")
    region = catalog.regions[ir.placement.primary_region].gcp
    protect = environment == "prod"

    maps = {key: Map() for names in MAP_NAMES.values() for key in names}
    gaps: list[str] = []
    platform.network(d, maps)
    _data(d, maps, gaps)
    platform.stores(d, maps, gaps)
    platform.databases(d, maps, gaps)
    _identities(d, maps)
    _compute(d, maps)
    platform.containers(d, maps, _settings)
    platform.machines(d, maps, region, gaps)
    platform.balancers(d, maps, gaps)
    platform.single_machines(d, maps, region)
    platform.clusters(d, maps, region, gaps)
    platform.static_sites(d, maps, gaps)
    _edge(d, maps, gaps)

    def present(*names: str) -> bool:
        return any(maps[m].values for m in names)

    network = next(iter(d.of("network")), None)
    has_data = present(*MAP_NAMES["data"])
    has_database = present("sql_databases", "caches")
    has_functions = present("functions")
    services = list(maps["services"].values)
    machines = list(maps["vm_groups"].values)
    vms = list(maps["vms"].values)
    clusters = list(maps["clusters"].values)
    sites = list(maps["static_sites"].values)
    has_compute = has_functions or bool(services or machines or vms or clusters)
    has_apis = present("apis")
    balancers = list(maps["load_balancers"].values)
    has_edge = has_apis or bool(balancers) or present("dns_zones")
    used = [
        module
        for module, here in (
            ("security", True),
            ("network", network is not None),
            ("data", has_data),
            ("database", has_database),
            ("compute", has_compute),
            ("edge", has_edge),
            ("site", bool(sites)),
            ("observability", True),
        )
        if here
    ]

    observability = next(iter(d.of("observability")), None)
    obs = d.props(observability) if observability else None
    retention = obs["log_retention_days"] if obs else 365
    budget = ir.requirements.budget_monthly_usd

    allowed = allowed_regions(ir, catalog, "gcp")
    variables = root_variables(
        name,
        environment,
        "region",
        "Google Cloud region for the deployment.",
        region,
        allowed,
        slug(ir.project.owner),
        "label",
    )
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
    if services:
        variables.append(variable("images", "map(string)", "Container image per service."))
        examples = {s: "REGION-docker.pkg.dev/PROJECT/REPOSITORY/app:TAG" for s in services}
        tfvars.append(f"images = {to_hcl(examples)}")
        mock_vars["images"] = {s: "us-docker.pkg.dev/cloudrun/container/hello" for s in services}
    if balancers:
        zone = next(iter(maps["dns_zones"].values.values()), None)
        if zone:
            variables.append(
                variable("domain_name", "string", "Host name users visit.", zone["domain"])
            )
        else:
            require("domain_name", "Host name users visit.", "www.example.com", "www.example.com")
    if sites:
        variables.append(variable("site_domains", "map(string)", "Host name of each static site."))
        domains = {s: f"{platform.tag(s)}.example.com" for s in sites}
        tfvars.append(f"site_domains = {to_hcl(domains)}")
        mock_vars["site_domains"] = domains
    if obs is None:
        require("alert_email", "Address for alerts.", "ops@example.com", "a@b.co")
    if budget:
        require("billing_account", "Billing account id.", "000000-000000-000000", "000000-000000-0")

    apis_needed = set(BASE_SERVICES)
    for node in ir.nodes:
        apis_needed.update(KIND_SERVICES.get(node.kind, ()))
    if budget:
        apis_needed.add("billingbudgets.googleapis.com")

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
        f"  services = {to_hcl(sorted(apis_needed), 1)}",
        f"  audited_services = {to_hcl(sorted(AUDITED), 1)}",
    ]
    for module in used:
        for map_name in MAP_NAMES.get(module, []):
            entry = maps[map_name]
            locals_text.append("")
            key = "container_services" if map_name == "services" else map_name
            locals_text.append(f"  {key} = {to_hcl(entry.values, 1, comments=entry.comments)}")
    if network:
        locals_text.append(f"\n  # ir node: {network.id}")
        locals_text.append(f"  nat = {to_hcl(bool(d.of('nat_egress')))}")
    if obs is not None:
        assert observability is not None
        locals_text.append(f"\n  # ir node: {observability.id}")
        locals_text.append(f"  alert_email = {to_hcl(obs['alert_email'])}")
    # Nodes that shape other entries get a line of their own, so each one can be traced.
    so_far = "\n".join(locals_text) + "\n"
    for node in ir.nodes:
        if f"ir node: {node.id}\n" in so_far or f"ir node: {node.id} (" in so_far:
            continue
        targets = ", ".join(t.id for _, t in d.out(node.id)) or "the network above"
        locals_text.append(f"\n  # ir node: {node.id}")
        locals_text.append(f"  # {node.kind}: its settings are applied to {targets}.")
    locals_text.append("}\n")

    def local(*names: str) -> dict[str, Any]:
        return {n: Expr(f"local.{'container_services' if n == 'services' else n}") for n in names}

    base = {"name": Expr("var.name")}
    regional = base | {"region": Expr("var.region")}
    project = Expr("var.project_id")
    suffix = Expr("module.security.suffix")
    calls = [
        module_call(
            "security",
            regional
            | {
                "project_id": project,
                "services": Expr("local.services"),
                "audited_services": Expr("local.audited_services"),
            }
            | local(*MAP_NAMES["security"]),
        )
    ]
    if network:
        calls.append(
            module_call(
                "network",
                regional
                | {"nat": Expr("local.nat"), "private_services": has_database}
                | local(*MAP_NAMES["network"]),
                "\n  depends_on = [module.security]\n",
            )
        )
    if has_data:
        calls.append(
            module_call(
                "data",
                regional
                | {
                    "project_id": project,
                    "project_number": Expr("module.security.project_number"),
                    "suffix": suffix,
                    "protect": protect,
                    "members": Expr("module.security.members"),
                }
                | local(*MAP_NAMES["data"]),
            )
        )
    if has_database:
        calls.append(
            module_call(
                "database",
                regional
                | {
                    "suffix": suffix,
                    "network_id": Expr("module.network.network_id"),
                    "protect": protect,
                    "members": Expr("module.security.members"),
                }
                | local(*MAP_NAMES["database"]),
            )
        )
    if has_compute:
        arguments = regional | {
            "project_id": project,
            "suffix": suffix,
            "protect": protect,
            "service_accounts": Expr("module.security.service_accounts"),
            "members": Expr("module.security.members"),
        }
        if network:
            arguments["network_id"] = Expr("module.network.network_id")
            arguments["subnet_ids"] = Expr("module.network.subnet_ids")
        if services:
            arguments["images"] = Expr("var.images")
        calls.append(module_call("compute", arguments | local(*MAP_NAMES["compute"])))
    if has_edge:
        edge_args: dict[str, Any] = regional.copy()
        if has_apis:
            edge_args |= {
                "gateway_region": Expr("var.gateway_region"),
                "api_audience": Expr("var.api_audience"),
                "gateway_service_account": Expr(f'module.security.service_accounts["{GATEWAY}"]'),
                "function_urls": Expr("module.compute.function_urls"),
            }
        if balancers:
            edge_args |= {
                "domain_name": Expr("var.domain_name"),
                "service_names": Expr("module.compute.service_names"),
                "instance_groups": Expr("module.compute.instance_groups"),
                "health_check_ids": Expr("module.compute.health_check_ids"),
            }
        calls.append(module_call("edge", edge_args | local(*MAP_NAMES["edge"])))

    if sites:
        site_args = regional | {
            "suffix": suffix,
            "project_number": Expr("module.security.project_number"),
            "site_domains": Expr("var.site_domains"),
        }
        calls.append(module_call("site", site_args | local(*MAP_NAMES["site"])))

    observe: dict[str, Any] = base | {
        "project_id": project,
        "project_number": Expr("module.security.project_number"),
        "log_retention_days": retention,
        "alert_email": Expr("local.alert_email" if obs else "var.alert_email"),
    }
    watched = [
        f"module.compute.{out}"
        for out, here in (("function_names", has_functions), ("service_names", bool(services)))
        if here
    ]
    if watched:
        observe["services"] = Expr(
            watched[0] if len(watched) == 1 else f"merge({', '.join(watched)})"
        )
    if present("queues"):
        observe["dead_letter_subscriptions"] = Expr("module.data.dead_letter_subscriptions")
    if present("sql_databases"):
        observe["database_instances"] = Expr("module.database.sql_instance_names")
    if balancers:
        observe["watch_load_balancers"] = True
    if machines or vms:
        observe["watch_machines"] = True
    if budget:
        observe["monthly_budget_usd"] = float(budget)
        observe["billing_account"] = Expr("var.billing_account")
    calls.append(module_call("observability", observe))

    outputs = [output("project_id", "Everything is in this project.", "var.project_id")]
    if has_functions:
        outputs.append(
            output("function_names", "Publish code to these.", "module.compute.function_names")
        )
    if sites:
        addresses = "module.site.site_addresses"
        outputs.append(output("site_addresses", "Point each site's DNS here.", addresses))
        buckets = "module.site.site_buckets"
        outputs.append(output("site_buckets", "Upload each site's files here.", buckets))
    if clusters:
        names = "module.compute.cluster_names"
        outputs.append(output("cluster_names", "GKE clusters.", names))
    if has_apis:
        outputs.append(output("api_endpoints", "API host names.", "module.edge.api_endpoints"))
    if balancers:
        outputs.append(
            output(
                "load_balancer_addresses",
                "Point DNS here.",
                "module.edge.load_balancer_addresses",
            )
        )
    if present("dns_zones"):
        outputs.append(
            output("name_servers", "Delegate your domain to these.", "module.edge.name_servers")
        )

    templates = catalog.root / "templates" / "gcp"
    module_files: dict[str, str] = {}
    needed: set[str] = {"google"}
    for module in used:
        folder = templates / "modules" / module
        sources = sorted(folder.glob("*.tf"), key=lambda p: p.parts)
        for source in sources:
            text = source.read_text("utf-8")
            if "# stateful" in text:
                lifecycle = (
                    "lifecycle {\n    prevent_destroy = true\n  }" if environment == "prod" else ""
                )
                text = text.replace("# stateful", lifecycle).replace("\n  \n}", "\n}")
            module_files[f"infra/modules/{module}/{source.name}"] = text
        providers = _module_providers(sources)
        needed.update(providers)
        module_files[f"infra/modules/{module}/versions.tf"] = _required_providers(providers)
        module_files[f"infra/modules/{module}/README.md"] = (
            f"# {module}\n\nInputs are described in `variables.tf`, outputs in `outputs.tf`.\n"
        )
    providers = [p for p in PROVIDERS if p in needed]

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
        f"{env}/tests/plan.tftest.hcl": _tests(maps, mock_vars, "google-beta" in needed),
    }
    files.update(module_files)
    for source in sorted((templates / "bootstrap").glob("*.tf"), key=lambda p: p.parts):
        files[f"infra/bootstrap/{source.name}"] = source.read_text("utf-8")
    files["infra/bootstrap/tags.tf"] = bootstrap_tags(
        slug(ir.project.name), environment, slug(ir.project.owner), "labels"
    )
    files["infra/policy/data.json"] = policy_data(allowed, ir.requirements.data_residency)
    files.update(_support_files(name, region, environment, catalog.version, gaps))
    return dict(sorted(files.items()))


def _module_providers(sources: list[Path]) -> list[str]:
    """The providers a module's templates actually use, so none is declared unused."""
    text = "\n".join(path.read_text("utf-8") for path in sources)
    uses = {
        "google": 'resource "google_' in text or 'data "google_' in text,
        "google-beta": "provider = google-beta" in text,
        "random": 'resource "random_' in text or 'ephemeral "random_' in text,
        "archive": 'data "archive_' in text,
    }
    return [name for name, used in uses.items() if used]


def _tests(maps: dict[str, Map], mock_vars: dict[str, Any], has_beta: bool) -> str:
    """terraform test with mocked providers: checks counts against the IR."""
    project = {"project_id": "example-project", "number": "123456789012"}
    mocks = [
        'mock_provider "google" {\n  mock_data "google_project" {\n'
        f"    defaults = {to_hcl(project, 2)}\n  }}\n}}\n"
    ]
    if has_beta:
        mocks.append('mock_provider "google-beta" {}\n')
    mocks.append('mock_provider "random" {}\n')

    asserts = []
    for map_name, expression, label in (
        ("functions", "module.compute.function_names", "functions"),
        ("services", "module.compute.service_names", "container services"),
        ("vm_groups", "module.compute.instance_groups", "instance groups"),
        ("vms", "module.compute.vm_names", "virtual machines"),
        ("clusters", "module.compute.cluster_names", "clusters"),
        ("static_sites", "module.site.site_buckets", "static sites"),
        ("tables", "module.data.table_names", "databases"),
        ("queues", "module.data.queue_subscriptions", "queues"),
        ("topics", "module.data.topic_ids", "topics"),
        ("buckets", "module.data.bucket_names", "object stores"),
        ("sql_databases", "module.database.sql_instance_names", "SQL databases"),
        ("caches", "module.database.cache_hosts", "caches"),
        ("secrets", "module.security.secret_ids", "secrets"),
        ("workloads", "module.security.service_accounts", "identities"),
        ("subnets", "module.network.subnet_ids", "subnets"),
        ("apis", "module.edge.api_endpoints", "APIs"),
        ("load_balancers", "module.edge.load_balancer_addresses", "load balancers"),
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
A load balancer's certificate is issued only after its host name points at the address in
the `load_balancer_addresses` output.
The first apply enables APIs; if a resource fails because an API is still starting, apply again.

## Destroy

In `prod`, databases have delete protection. Remove it deliberately before `terraform destroy`.

## Assumptions

- Encryption at rest uses Google-managed keys.
- Functions are created with placeholder code that answers 503; publish code from your delivery
  pipeline. Each function runs at most 40 instances.
- Database passwords are generated at apply time and kept only in Secret Manager.
- Databases and caches have private addresses only.
- Secret values are added outside Terraform.
- Runtime versions, machine sizes, queue and backup limits and firewall rule names were not
  checked against Google's documentation when this generator was built. `terraform plan` and the
  first apply are the check.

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
        "infra/.github/workflows/terraform.yml": ci_workflow(environment, "gcp", region),
    }
