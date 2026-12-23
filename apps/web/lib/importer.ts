// Turns existing Terraform (`terraform show -json` of a state or a plan) into a design. State files
// hold passwords, so the file is read in the browser: only names, sizes and counts leave it, as an
// ordinary design. Terraform records what exists, not what calls what, so no connection is made up.
import type { Catalog, Cloud, FieldSpec, Need, ProviderServices } from "./api";
import type { CloudForgeIR, IrNode } from "./ir";
import { PROVIDER_SERVICE, partFor } from "./services";

type Values = Record<string, unknown>;

interface Resource {
  type: string;
  name: string;
  values: Values;
}

export interface Imported {
  ir: CloudForgeIR;
  cloud: Cloud;
  /** What the person should know or check. */
  notes: string[];
  /** Resource types with no part of their own, and how many of each. */
  left: [string, number][];
}

const PREFIX: Record<string, Cloud> = { aws: "aws", azurerm: "azure", google: "gcp" };
const NODE_LIMIT = 300;

const num = (value: unknown) => (value === null || value === "" || Number.isNaN(Number(value)) ? undefined : Number(value));
const text = (value: unknown) => (typeof value === "string" ? value : "");

const T_FAMILY: Record<string, [number, number]> = {
  nano: [2, 0.5], micro: [2, 1], small: [2, 2], medium: [2, 4], large: [2, 8], xlarge: [4, 16], "2xlarge": [8, 32],
};

/** vCPUs and memory of a machine type, from the naming rules each provider documents; undefined when unsure. */
export function machine(name: string): { vcpu: number; memory_gb: number } | undefined {
  const aws = /^(?:db\.|cache\.)?([a-z]+)\d+[a-z-]*\.(nano|micro|small|medium|large|(\d*)xlarge)$/.exec(name);
  if (aws) {
    const [, family, size, times] = aws;
    if (family === "t") return T_FAMILY[size] && { vcpu: T_FAMILY[size][0], memory_gb: T_FAMILY[size][1] };
    const ratio = { c: 2, m: 4, r: 8 }[family];
    const vcpu = size === "medium" ? 1 : size === "large" ? 2 : size.endsWith("xlarge") ? 4 * Number(times || 1) : 0;
    return ratio && vcpu ? { vcpu, memory_gb: vcpu * ratio } : undefined;
  }
  const azure = /Standard_([DEF])(\d+)[a-z]*_v\d+$/.exec(name);
  if (azure) {
    const vcpu = Number(azure[2]);
    return { vcpu, memory_gb: vcpu * { D: 4, E: 8, F: 2 }[azure[1] as "D" | "E" | "F"] };
  }
  const google = /^(?:db-)?(?:custom|[a-z]\d[a-z]?-custom)-(\d+)-(\d+)$/.exec(name);
  if (google) return { vcpu: Number(google[1]), memory_gb: Number(google[2]) / 1024 };
  const preset = /^(?:e2|n2|n2d|n1)-(standard|highmem)-(\d+)$/.exec(name);
  if (preset && !name.startsWith("n1")) {
    return { vcpu: Number(preset[2]), memory_gb: Number(preset[2]) * (preset[1] === "standard" ? 4 : 8) };
  }
  return undefined;
}

type Rule = { kind: string; props?: (v: Values, all: Resource[]) => Values; size?: (v: Values, all: Resource[]) => string; when?: (v: Values) => boolean };

const nested = (value: unknown): Values => ((Array.isArray(value) ? value[0] : value) ?? {}) as Values;
const sibling = (all: Resource[], type: string, name: string) =>
  all.filter((r) => r.type === type).find((r) => name && [r.values.id, r.values.name, r.values.name_prefix, r.values.family].includes(name)) ??
  (all.filter((r) => r.type === type).length === 1 ? all.find((r) => r.type === type) : undefined);

const RULES: Record<string, Rule> = {
  aws_instance: { kind: "vm_single", size: (v) => text(v.instance_type), props: (v) => ({ os_disk_gb: num(nested(v.root_block_device).volume_size) }) },
  aws_autoscaling_group: {
    kind: "vm_group",
    props: (v) => ({ min_instances: num(v.min_size), max_instances: num(v.max_size) }),
    size: (v, all) =>
      text(sibling(all, "aws_launch_template", text(nested(v.launch_template).id) || text(v.name_prefix))?.values.instance_type),
  },
  aws_ecs_service: {
    kind: "container_service",
    props: (v, all) => {
      const task = sibling(all, "aws_ecs_task_definition", "")?.values ?? {};
      const [cpu, memory] = [num(task.cpu), num(task.memory)];
      return { min_instances: num(v.desired_count), vcpu: cpu && cpu / 1024, memory_gb: memory && memory / 1024 };
    },
  },
  aws_eks_cluster: { kind: "kubernetes", props: (v) => ({ version: text(v.version) }) },
  aws_lambda_function: {
    kind: "function",
    props: (v) => ({ memory_mb: num(v.memory_size), timeout_seconds: num(v.timeout), runtime: text(v.runtime).startsWith("nodejs") ? "nodejs" : text(v.runtime).startsWith("python") ? "python" : undefined }),
  },
  aws_lb: { kind: "load_balancer_http", when: (v) => (v.load_balancer_type ?? "application") === "application" },
  aws_alb: { kind: "load_balancer_http" },
  aws_apigatewayv2_api: { kind: "api_gateway" },
  aws_api_gateway_rest_api: { kind: "api_gateway" },
  aws_cloudfront_distribution: { kind: "cdn" },
  aws_wafv2_web_acl: { kind: "waf" },
  aws_route53_zone: { kind: "dns_zone", props: (v) => ({ domain: text(v.name).replace(/\.$/, "") }) },
  aws_nat_gateway: { kind: "nat_egress" },
  aws_db_instance: {
    kind: "sql_database",
    size: (v) => text(v.instance_class),
    props: (v) => ({ engine: /postgres/.test(text(v.engine)) ? "postgres" : /mysql|maria/.test(text(v.engine)) ? "mysql" : undefined, storage_gb: num(v.allocated_storage), multi_zone: v.multi_az, backup_retention_days: num(v.backup_retention_period) }),
  },
  aws_rds_cluster: { kind: "sql_database", props: (v) => ({ engine: /mysql/.test(text(v.engine)) ? "mysql" : "postgres", backup_retention_days: num(v.backup_retention_period) }) },
  aws_dynamodb_table: { kind: "nosql_database", props: (v) => ({ partition_key: text(v.hash_key) }) },
  aws_elasticache_replication_group: { kind: "cache", props: (v) => ({ multi_zone: v.multi_az_enabled }) },
  aws_elasticache_cluster: { kind: "cache", props: () => ({ multi_zone: false }) },
  aws_s3_bucket: { kind: "object_storage" },
  aws_sqs_queue: { kind: "queue", when: (v) => !/dlq|dead/i.test(text(v.name)) },
  aws_sns_topic: { kind: "pubsub_topic" },
  aws_secretsmanager_secret: { kind: "secrets" },
  aws_kms_key: { kind: "kms_key" },
  aws_backup_plan: { kind: "backup_policy" },
  aws_cloudwatch_metric_alarm: { kind: "observability" },
  aws_ecr_repository: { kind: "container_registry" },
  aws_vpn_connection: { kind: "vpn_connection" },
  aws_efs_file_system: { kind: "shared_files" },
  aws_sfn_state_machine: { kind: "workflow" },
  aws_cloudwatch_event_bus: { kind: "event_bus" },
  aws_opensearch_domain: { kind: "search_index", props: (v) => ({ copies: num(nested(v.cluster_config).instance_count) }) },
  aws_redshift_cluster: { kind: "data_warehouse" },
  aws_redshiftserverless_workgroup: { kind: "data_warehouse" },
  aws_kinesis_stream: { kind: "event_stream", props: (v) => ({ capacity_units: num(v.shard_count), retention_hours: num(v.retention_period) }) },
  aws_cognito_user_pool: { kind: "user_directory", props: (v) => ({ mfa: v.mfa_configuration === "ON" ? "required" : "optional" }) },

  azurerm_linux_virtual_machine: { kind: "vm_single", size: (v) => text(v.size) },
  azurerm_windows_virtual_machine: { kind: "vm_single", size: (v) => text(v.size) },
  azurerm_linux_virtual_machine_scale_set: { kind: "vm_group", size: (v) => text(v.sku), props: (v) => ({ min_instances: num(v.instances) }) },
  azurerm_container_app: { kind: "container_service" },
  azurerm_kubernetes_cluster: { kind: "kubernetes" },
  azurerm_linux_function_app: { kind: "function" },
  azurerm_function_app_flex_consumption: { kind: "function", props: (v) => ({ memory_mb: num(v.instance_memory_in_mb), runtime: { python: "python", node: "nodejs" }[text(v.runtime_name)] }) },
  azurerm_application_gateway: { kind: "load_balancer_http" },
  azurerm_api_management: { kind: "api_gateway" },
  azurerm_cdn_frontdoor_profile: { kind: "cdn" },
  azurerm_cdn_frontdoor_firewall_policy: { kind: "waf" },
  azurerm_web_application_firewall_policy: { kind: "waf" },
  azurerm_dns_zone: { kind: "dns_zone", props: (v) => ({ domain: text(v.name) }) },
  azurerm_nat_gateway: { kind: "nat_egress" },
  azurerm_postgresql_flexible_server: { kind: "sql_database", size: (v) => text(v.sku_name), props: (v) => ({ engine: "postgres", storage_gb: num(v.storage_mb) && num(v.storage_mb)! / 1024, backup_retention_days: num(v.backup_retention_days) }) },
  azurerm_mysql_flexible_server: { kind: "sql_database", size: (v) => text(v.sku_name), props: (v) => ({ engine: "mysql", backup_retention_days: num(v.backup_retention_days) }) },
  azurerm_cosmosdb_account: { kind: "nosql_database" },
  azurerm_managed_redis: { kind: "cache", props: (v) => ({ multi_zone: v.high_availability_enabled }) },
  azurerm_redis_cache: { kind: "cache" },
  azurerm_storage_account: { kind: "object_storage" },
  azurerm_static_web_app: { kind: "static_site" },
  azurerm_servicebus_queue: { kind: "queue" },
  azurerm_servicebus_topic: { kind: "pubsub_topic" },
  azurerm_key_vault: { kind: "secrets" },
  azurerm_log_analytics_workspace: { kind: "observability" },
  azurerm_container_registry: { kind: "container_registry" },
  azurerm_virtual_network_gateway: { kind: "vpn_connection" },
  azurerm_logic_app_workflow: { kind: "workflow" },
  azurerm_eventgrid_topic: { kind: "event_bus" },
  azurerm_search_service: { kind: "search_index", props: (v) => ({ copies: num(v.replica_count) }) },
  azurerm_fabric_capacity: { kind: "data_warehouse" },
  azurerm_eventhub_namespace: { kind: "event_stream", props: (v) => ({ capacity_units: num(v.capacity) }) },

  google_compute_instance: { kind: "vm_single", size: (v) => text(v.machine_type) },
  google_compute_region_instance_group_manager: {
    kind: "vm_group",
    size: (v, all) => text((sibling(all, "google_compute_instance_template", "") ?? sibling(all, "google_compute_region_instance_template", ""))?.values.machine_type),
    props: (v, all) => {
      const policy = nested(sibling(all, "google_compute_region_autoscaler", text(v.name))?.values.autoscaling_policy);
      return { min_instances: num(policy.min_replicas), max_instances: num(policy.max_replicas) };
    },
  },
  google_cloud_run_v2_service: { kind: "container_service" },
  google_container_cluster: { kind: "kubernetes" },
  google_cloudfunctions2_function: { kind: "function" },
  google_compute_url_map: { kind: "load_balancer_http", when: (v) => !/redirect/.test(text(v.name)) },
  google_api_gateway_gateway: { kind: "api_gateway" },
  google_compute_security_policy: { kind: "waf" },
  google_dns_managed_zone: { kind: "dns_zone", props: (v) => ({ domain: text(v.dns_name).replace(/\.$/, "") }) },
  google_compute_router_nat: { kind: "nat_egress" },
  google_sql_database_instance: { kind: "sql_database", size: (v) => text(nested(v.settings).tier), props: (v) => ({ engine: /^MYSQL/.test(text(v.database_version)) ? "mysql" : "postgres", storage_gb: num(nested(v.settings).disk_size), multi_zone: nested(v.settings).availability_type === "REGIONAL" }) },
  google_firestore_database: { kind: "nosql_database" },
  google_redis_instance: { kind: "cache", props: (v) => ({ memory_gb: num(v.memory_size_gb), multi_zone: v.tier === "STANDARD_HA" }) },
  google_storage_bucket: { kind: "object_storage" },
  google_pubsub_topic: { kind: "pubsub_topic", when: (v) => !/dead/i.test(text(v.name)) },
  google_secret_manager_secret: { kind: "secrets" },
  google_kms_crypto_key: { kind: "kms_key" },
  google_monitoring_alert_policy: { kind: "observability" },
  google_artifact_registry_repository: { kind: "container_registry" },
  google_identity_platform_config: { kind: "user_directory" },
  google_compute_vpn_tunnel: { kind: "vpn_connection" },
  google_filestore_instance: { kind: "shared_files" },
  google_workflows_workflow: { kind: "workflow" },
  google_bigquery_dataset: { kind: "data_warehouse" },
};

/** Services with no supported part: placed as the provider's own service. */
export const OTHER_SERVICES: Record<string, string> = {
  aws_athena_database: "amazon-athena",
  aws_msk_cluster: "amazon-managed-streaming-for-apache-kafka-amazon-msk",
  
  aws_glue_job: "aws-glue", aws_emr_cluster: "amazon-emr", aws_neptune_cluster: "amazon-neptune",
  aws_docdb_cluster: "amazon-documentdb-with-mongodb-compatibility", aws_batch_job_queue: "aws-batch", aws_apprunner_service: "aws-app-runner",
  aws_ec2_transit_gateway: "aws-transit-gateway", aws_dx_connection: "direct-connect",
  aws_networkfirewall_firewall: "aws-network-firewall", aws_guardduty_detector: "amazon-guardduty", aws_athena_workgroup: "amazon-athena",
  aws_sagemaker_endpoint: "amazon-sagemaker-ai",
  
  azurerm_data_factory: "azure-data-factory", azurerm_synapse_workspace: "azure-synapse-analytics", azurerm_databricks_workspace: "azure-databricks",
  azurerm_linux_web_app: "app-service", azurerm_windows_web_app: "app-service", azurerm_mssql_server: "azure-sql-database",
  azurerm_firewall: "azure-firewall",
  azurerm_bastion_host: "azure-bastion", azurerm_virtual_wan: "azure-virtual-wan",
   google_dataflow_job: "dataflow",
  google_spanner_instance: "spanner", google_bigtable_instance: "bigtable",
  google_cloud_scheduler_job: "cloud-scheduler", google_eventarc_trigger: "eventarc",
  google_alloydb_cluster: "alloydb", google_cloud_tasks_queue: "cloud-tasks",
};

/** Many of these exist for one purpose, so they become one part. */
const ONE_PART = new Set(["container_registry", "secrets", "kms_key", "observability", "nat_egress", "waf", "backup_policy"]);
const TIER: Record<string, "public" | "private" | "data"> = {
  load_balancer_http: "public", nat_egress: "public", sql_database: "data", cache: "data",
};

function resourcesIn(file: unknown): Resource[] {
  const found: Resource[] = [];
  const add = (r: Values, values: unknown) => {
    if (r.mode !== "data" && typeof r.type === "string") {
      found.push({ type: r.type, name: text(r.name), values: (values && typeof values === "object" ? values : {}) as Values });
    }
  };
  type Module = { resources?: ({ values?: unknown } & Values)[]; child_modules?: Module[] };
  const walk = (module?: Module) => {
    for (const r of module?.resources ?? []) add(r, r.values);
    for (const child of module?.child_modules ?? []) walk(child);
  };
  const body = (file ?? {}) as { values?: { root_module?: Module }; planned_values?: { root_module?: Module }; resource_changes?: unknown };
  if (body.values?.root_module) walk(body.values.root_module);
  else if (body.planned_values?.root_module) walk(body.planned_values.root_module);
  else if (Array.isArray(body.resource_changes)) {
    for (const r of body.resource_changes) add(r ?? {}, r?.change?.after);
  }
  return found;
}

/** Only values the catalogue accepts; anything else keeps its default. */
function accepted(props: Values, specs: Record<string, FieldSpec>): Values {
  const kept: Values = {};
  for (const [name, value] of Object.entries(props)) {
    const spec = specs[name];
    if (!spec || value === undefined || value === null || value === "") continue;
    if (spec.enum && !spec.enum.includes(String(value))) continue;
    if (spec.type === "boolean") {
      if (typeof value === "boolean") kept[name] = value;
    } else if (spec.type === "integer" || spec.type === "number") {
      const n = spec.type === "integer" ? Math.round(Number(value)) : Number(value);
      if (Number.isFinite(n)) kept[name] = Math.min(spec.max ?? n, Math.max(spec.min ?? n, n));
    } else kept[name] = value;
  }
  if (Number(kept.min_instances) > Number(kept.max_instances ?? specs.max_instances?.default)) kept.max_instances = kept.min_instances;
  return kept;
}

export function importTerraform(
  content: string,
  projectName: string,
  catalog: Catalog,
  services: ProviderServices,
  needs: Need[],
): Imported {
  let file: unknown;
  try {
    file = JSON.parse(content);
  } catch {
    throw new Error("That is not JSON. Make the file with: terraform show -json > current.json");
  }
  const all = resourcesIn(file);
  const counts = new Map<Cloud, number>();
  for (const r of all) {
    const cloud = PREFIX[r.type.split("_")[0]];
    if (cloud) counts.set(cloud, (counts.get(cloud) ?? 0) + 1);
  }
  const cloud = [...counts].sort((a, b) => b[1] - a[1])[0]?.[0];
  if (!cloud) {
    throw new Error("No AWS, Azure or Google Cloud resources were found. Make the file with: terraform show -json > current.json");
  }
  const kinds = new Map(catalog.kinds.map((k) => [k.kind, k]));
  const notes: string[] = [];
  if (counts.size > 1) notes.push("The file covers more than one cloud. Every part was brought in as one design.");

  const nodes: IrNode[] = [];
  const taken = new Set<string>(["internet"]);
  const place = (kind: string, name: string, props: Values, parent: string | null) => {
    const base = name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+|_+$/g, "").slice(0, 50) || kind;
    let id = base;
    for (let n = 2; taken.has(id); n += 1) id = `${base}_${n}`;
    taken.add(id);
    nodes.push({ id, kind, name: name.slice(0, 200), parent, props });
    return id;
  };

  // The network and its usual three groups, made only when something needs them.
  const networks = all.filter((r) => /^(aws_vpc|azurerm_virtual_network|google_compute_network)$/.test(r.type));
  if (networks.length > 1) notes.push(`${networks.length} networks were found. The parts were put in one; split them if they belong apart.`);
  let network: string | null = null;
  const tiers = new Map<string, string>();
  const tier = (name: "public" | "private" | "data") => {
    if (!network) {
      const v = networks[0]?.values ?? {};
      const range = text(v.cidr_block) || text(Array.isArray(v.address_space) ? v.address_space[0] : "");
      network = place("network", "Network", accepted({ cidr: range }, kinds.get("network")!.props), null);
    }
    if (!tiers.has(name)) {
      const title = { public: "Public", private: "Application", data: "Data" }[name];
      tiers.set(name, place("subnet_tier", title, accepted({ tier: name }, kinds.get("subnet_tier")!.props), network));
    }
    return tiers.get(name)!;
  };
  if (networks.length > 0) tier("private");

  const left = new Map<string, number>();
  const unsure: string[] = [];
  let over = 0;
  for (const r of all) {
    const rule = RULES[r.type];
    const label = text((r.values.tags as Values | undefined)?.Name) ||
      ["name", "function_name", "bucket", "identifier", "replication_group_id", "name_prefix", "bucket_prefix", "identifier_prefix"].map((k) => text(r.values[k])).find(Boolean)?.replace(/-+$/, "") ||
      (r.name && r.name !== "this" ? r.name : "");
    if (!rule || (rule.when && !rule.when(r.values))) {
      const service = OTHER_SERVICES[r.type];
      const listed = service && services[cloud].find((s) => s.id === service);
      if (listed && nodes.length < NODE_LIMIT) {
        const part = partFor(listed, cloud, needs);
        place(part.kind, label || listed.name, part.service ? { ...part.service.also, [cloud]: service } : {}, null);
      } else if (!networks.includes(r)) left.set(r.type, (left.get(r.type) ?? 0) + 1);
      continue;
    }
    const kind = kinds.get(rule.kind)!;
    if (ONE_PART.has(rule.kind) && nodes.some((n) => n.kind === rule.kind)) continue;
    if (nodes.length >= NODE_LIMIT) {
      over += 1;
      continue;
    }
    const sizeName = rule.size?.(r.values, all) ?? "";
    const size = sizeName ? machine(sizeName) : undefined;
    const title = ONE_PART.has(rule.kind) ? kind.title : label || kind.title;
    if (rule.size && !size) unsure.push(title);
    const props = accepted({ ...rule.props?.(r.values, all), ...size }, kind.props);
    const parent = kind.allow_root ? null : kind.allowed_parents.includes("subnet_tier") ? tier(TIER[rule.kind] ?? "private") : network;
    place(rule.kind, title, props, parent);
  }
  if (nodes.length === 0) throw new Error("The file has cloud resources, but none that make a part of a design.");

  if (unsure.length > 0) notes.push(`Check the size of: ${[...new Set(unsure)].slice(0, 8).join(", ")}. The machine type was not recognised, so the default is shown.`);
  if (over > 0) notes.push(`Only the first ${NODE_LIMIT} parts were brought in; ${over} were left out.`);
  notes.push("Terraform does not record which part calls which. Connect the parts yourself or ask the architect to.");

  const places = all.flatMap((r) => [text(r.values.region), text(r.values.location), text(r.values.availability_zone).replace(/[a-z]$/, "")]).filter(Boolean);
  const region = places.map((p) => Object.entries(catalog.regions).find(([, r]) => r[cloud] === p.toLowerCase().replaceAll(" ", ""))?.[0]).find(Boolean);
  if (!region) notes.push("The region was not recognised, so Sydney is shown. Prices and SLA figures depend on it.");
  return {
    cloud,
    notes,
    left: [...left].sort((a, b) => b[1] - a[1]),
    ir: {
      schema_version: "1.0",
      project: { name: projectName, environment: "prod", owner: "unassigned" },
      placement: { primary_region: region ?? "au_east" },
      nodes,
      edges: [],
    },
  };
}
