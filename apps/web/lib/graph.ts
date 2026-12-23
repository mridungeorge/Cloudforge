import type { Edge as FlowEdge, Node as FlowNode } from "@xyflow/react";
import ELK, { type ElkNode } from "elkjs/lib/elk.bundled.js";
import type { Cloud, Kind, Layout, Op, Position, ProviderServices } from "./api";
import type { CloudForgeIR, IrNode } from "./ir";
import type { PlanAction } from "./plan";
import { PROVIDER_SERVICE, serviceName } from "./services";

export const INTERNET = "internet";
export const RESOURCE_SIZE = { width: 190, height: 60 };
const CONTAINER_SIZE: Record<string, { width: number; height: number }> = {
  network: { width: 900, height: 480 },
  subnet_tier: { width: 250, height: 340 },
};

// trace: set by the simulate panel for nodes on the traced path, or failed in a drill.
// zones: on the network group, the number of zones every subnet tier spans (placement.zones).
export type NodeData = {
  title: string;
  name: string;
  kind: string;
  trace?: "on" | "failed";
  planned?: PlanAction; // what an opened Terraform plan would do to it
  drifted?: boolean; // changed outside Terraform
  zones?: number;
  unsupported?: boolean; // a provider service with no price or Terraform yet
};
export type CanvasNode = FlowNode<NodeData>;

export const isContainer = (kind: string, kinds: Map<string, Kind>) =>
  [...kinds.values()].some((k) => k.allowed_parents.includes(kind));

export function orderByDepth(nodes: IrNode[]): IrNode[] {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const depth = (node: IrNode) => {
    let level = 0;
    const seen = new Set<string>();
    for (let p = node.parent; p && byId.has(p) && !seen.has(p); p = byId.get(p)!.parent) {
      seen.add(p);
      level += 1;
    }
    return level;
  };
  return [...nodes].sort((a, b) => depth(a) - depth(b));
}

/** Where to put a node that has no saved position: a simple grid inside its parent. */
export function positionFor(index: number): Position {
  return { x: 24 + (index % 3) * 270, y: 48 + Math.floor(index / 3) * 100 };
}

export function toFlow(
  ir: CloudForgeIR,
  layout: Layout,
  kinds: Map<string, Kind>,
  cloud: Cloud = "aws",
  services: ProviderServices | null = null,
): { nodes: CanvasNode[]; edges: FlowEdge[] } {
  const siblings = new Map<string, number>();
  const nodes: CanvasNode[] = [
    {
      id: INTERNET,
      type: "internet",
      position: layout[INTERNET] ?? { x: 40, y: 140 },
      data: { title: "Internet", name: "Internet", kind: INTERNET },
      deletable: false,
    },
  ];
  for (const n of orderByDepth(ir.nodes ?? [])) {
    const parent = n.parent ?? "";
    const index = siblings.get(parent) ?? 0;
    siblings.set(parent, index + 1);
    const saved = layout[n.id] ?? positionFor(index);
    const container = isContainer(n.kind, kinds);
    const size = container ? (CONTAINER_SIZE[n.kind] ?? CONTAINER_SIZE.subnet_tier) : RESOURCE_SIZE;
    nodes.push({
      id: n.id,
      type: container ? "container" : "resource",
      parentId: n.parent ?? undefined,
      position: { x: saved.x, y: saved.y },
      width: saved.width ?? size.width,
      height: saved.height ?? size.height,
      // The lens only changes the service names shown; the graph is the same.
      data: {
        title:
          n.kind === PROVIDER_SERVICE
            ? serviceName(n.props, cloud, services)
            : (kinds.get(n.kind)?.clouds[cloud].service ?? n.kind),
        name: n.name,
        kind: n.kind,
        ...(n.kind === PROVIDER_SERVICE ? { unsupported: true } : {}),
        ...(n.kind === "network" ? { zones: ir.placement?.zones ?? 2 } : {}),
      },
    });
  }
  const edges: FlowEdge[] = (ir.edges ?? []).map((e) => ({
    id: `${e.from}->${e.to}`,
    source: e.from,
    target: e.to,
    label: `${e.protocol}:${e.port}${e.exposure === "public" ? " public" : ""}`,
    zIndex: 10,
  }));
  return { nodes, edges };
}

export function connectOp(source: string, target: IrNode): Op {
  const base = { op: "connect", from: source, to: target.id };
  if (source === INTERNET) return { ...base, protocol: "https", port: 443, exposure: "public" };
  if (target.kind === "sql_database") {
    const port = target.props?.engine === "mysql" ? 3306 : 5432;
    return { ...base, protocol: "tcp", port, exposure: "private" };
  }
  return { ...base, protocol: "https", port: 443, exposure: "private" };
}

const GAP = 20;

/** An empty place for a new node among its siblings, or null when its container has no room left. */
export function freeSpot(
  node: IrNode,
  ir: CloudForgeIR,
  layout: Layout,
  kinds: Map<string, Kind>,
): Position | null {
  const sizeOf = (n: IrNode) => {
    const usual = isContainer(n.kind, kinds) ? (CONTAINER_SIZE[n.kind] ?? CONTAINER_SIZE.subnet_tier) : RESOURCE_SIZE;
    return { width: layout[n.id]?.width ?? usual.width, height: layout[n.id]?.height ?? usual.height };
  };
  const parent = (ir.nodes ?? []).find((n) => n.id === node.parent);
  const taken = (ir.nodes ?? [])
    .filter((n) => n.id !== node.id && (n.parent ?? null) === (node.parent ?? null) && layout[n.id])
    .map((n) => ({ ...layout[n.id], ...sizeOf(n) }));
  if (!parent) taken.push({ ...(layout[INTERNET] ?? { x: 40, y: 140 }), width: 140, height: 44 });
  const size = sizeOf(node);
  const room = parent
    ? sizeOf(parent)
    : {
        width: Math.max(size.width, ...taken.map((t) => t.x + t.width)) + GAP,
        height: Math.max(0, ...taken.map((t) => t.y + t.height)) + size.height + 2 * GAP,
      };
  for (let y = 48; y + size.height <= room.height; y += GAP) {
    for (let x = GAP; x + size.width <= room.width; x += GAP) {
      const clear = taken.every(
        (t) =>
          x + size.width + GAP <= t.x || t.x + t.width + GAP <= x || y + size.height + GAP <= t.y || t.y + t.height + GAP <= y,
      );
      if (clear) return { x, y };
    }
  }
  return null;
}

/** Layered ELK layout over the whole containment tree. Positions are relative to the parent. */
export async function autoLayout(ir: CloudForgeIR, kinds: Map<string, Kind>): Promise<Layout> {
  const children = new Map<string, IrNode[]>();
  for (const n of ir.nodes ?? []) {
    const key = n.parent ?? "";
    children.set(key, [...(children.get(key) ?? []), n]);
  }
  const build = (n: IrNode): ElkNode => {
    const inner = (children.get(n.id) ?? []).map(build);
    if (inner.length) {
      return {
        id: n.id,
        children: inner,
        layoutOptions: { "elk.padding": "[top=44,left=20,bottom=20,right=20]" },
      };
    }
    const size = isContainer(n.kind, kinds) ? { width: 220, height: 120 } : RESOURCE_SIZE;
    return { id: n.id, ...size };
  };
  const graph = await new ELK().layout({
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.hierarchyHandling": "INCLUDE_CHILDREN",
      "elk.spacing.nodeNode": "40",
      "elk.layered.spacing.nodeNodeBetweenLayers": "80",
    },
    children: [{ id: INTERNET, width: 120, height: 44 }, ...(children.get("") ?? []).map(build)],
    edges: (ir.edges ?? []).map((e, i) => ({ id: `e${i}`, sources: [e.from], targets: [e.to] })),
  });
  const layout: Layout = {};
  const read = (node: ElkNode) => {
    for (const child of node.children ?? []) {
      layout[child.id] = { x: child.x!, y: child.y!, width: child.width!, height: child.height! };
      read(child);
    }
  };
  read(graph);
  return layout;
}
