// Reads `terraform show -json` and says what it would do to each part of the design. The file can
// hold passwords, so it is read in the browser and only addresses and actions are kept.
import type { IrNode } from "./ir";

export type PlanAction = "create" | "update" | "replace" | "delete";

export interface PlannedResource {
  address: string;
  action: PlanAction;
}

export interface PartPlan {
  action: PlanAction;
  resources: PlannedResource[];
}

export interface PlanView {
  /** By node id. */
  parts: Map<string, PartPlan>;
  /** Resources that serve the whole design, such as logs and roles. */
  shared: PlannedResource[];
  counts: Record<PlanAction, number>;
  /** Changes made outside Terraform since the last apply, by node id or "" for shared ones. */
  drift: Map<string, PlannedResource[]>;
}

interface Change {
  address?: unknown;
  mode?: unknown;
  type?: unknown;
  index?: unknown;
  change?: { actions?: unknown };
}

// Resources the generators make once for a part, so their key does not name it.
const BY_TYPE: [RegExp, string][] = [
  [/nat_gateway|_eip$|router(_nat)?$/, "nat_egress"],
  [/backup|dataprotection|recovery_services/, "backup_policy"],
  [/_vpc$|virtual_network$|compute_network$|internet_gateway|flow_log|service_networking/, "network"],
  [/default_security_group|network_security/, "firewall_rules"],
  [/cloudfront|cdn_/, "cdn"],
  [/security_policy|wafv2|firewall_policy/, "waf"],
  [/cloudtrail|cloudwatch|log_analytics|application_insights|monitor(ing)?_|logging_|budget/, "observability"],
];
const WORST: PlanAction[] = ["update", "create", "replace", "delete"];

function actionOf(actions: unknown): PlanAction | null {
  if (!Array.isArray(actions)) return null;
  if (actions.includes("delete")) return actions.includes("create") ? "replace" : "delete";
  if (actions.includes("create")) return "create";
  return actions.includes("update") ? "update" : null;
}

function partOf(change: Change, nodes: IrNode[]): string {
  const ids = new Set(nodes.map((n) => n.id));
  const named = String(change.index ?? "").split(/[.:/]/).find((word) => ids.has(word));
  if (named) return named;
  const kind = BY_TYPE.find(([pattern]) => pattern.test(String(change.type)))?.[1];
  const found = nodes.filter((n) => n.kind === kind);
  return found.length === 1 ? found[0].id : "";
}

function changes(list: unknown): Change[] {
  return Array.isArray(list) ? list.filter((c): c is Change => !!c && typeof c === "object" && c.mode !== "data") : [];
}

export function readPlan(text: string, nodes: IrNode[]): PlanView {
  let plan: { resource_changes?: unknown; resource_drift?: unknown };
  try {
    plan = JSON.parse(text);
  } catch {
    throw new Error("That is not JSON. Make the file with: terraform show -json tfplan > plan.json");
  }
  if (!plan || typeof plan !== "object" || !Array.isArray(plan.resource_changes)) {
    throw new Error("This JSON is not a Terraform plan. Make the file with: terraform show -json tfplan > plan.json");
  }
  const view: PlanView = {
    parts: new Map(),
    shared: [],
    counts: { create: 0, update: 0, replace: 0, delete: 0 },
    drift: new Map(),
  };
  for (const change of changes(plan.resource_changes)) {
    const action = actionOf(change.change?.actions);
    if (!action) continue;
    view.counts[action] += 1;
    const resource = { address: String(change.address), action };
    const id = partOf(change, nodes);
    if (!id) {
      view.shared.push(resource);
      continue;
    }
    const part = view.parts.get(id) ?? { action, resources: [] };
    part.resources.push(resource);
    if (WORST.indexOf(action) > WORST.indexOf(part.action)) part.action = action;
    view.parts.set(id, part);
  }
  for (const change of changes(plan.resource_drift)) {
    const action = actionOf(change.change?.actions);
    if (!action) continue;
    const id = partOf(change, nodes);
    view.drift.set(id, [...(view.drift.get(id) ?? []), { address: String(change.address), action }]);
  }
  return view;
}

const STATEFUL = new Set(["sql_database", "nosql_database", "object_storage", "cache", "queue", "vm_single"]);

/** Parts that hold data and would be deleted or replaced. */
export function dataAtRisk(view: PlanView, nodes: IrNode[]): IrNode[] {
  const risky = /db_instance|rds|dynamodb_table$|s3_bucket$|replication_group|sqs_queue$|_instance$|server$|cosmosdb_account$|storage_account$|sql_database|storage_bucket$|redis|firestore_database|virtual_machine$/;
  return nodes.filter(
    (n) =>
      STATEFUL.has(n.kind) &&
      view.parts.get(n.id)?.resources.some((r) => {
        const type = r.address.split(".").filter((word) => /^(aws|azurerm|google)_/.test(word)).at(-1) ?? "";
        return (r.action === "delete" || r.action === "replace") && risky.test(type);
      }),
  );
}

export const ACTION_WORDS: Record<PlanAction, string> = {
  create: "will be created",
  update: "will change",
  replace: "will be replaced",
  delete: "will be deleted",
};
