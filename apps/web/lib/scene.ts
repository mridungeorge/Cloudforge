// Turns the 2D canvas graph into 3D blocks and links. Canvas x runs along x, canvas y along z,
// and containment goes up: each container is a slab and its children stand on it.
import type { Edge as FlowEdge } from "@xyflow/react";
import type { CanvasNode } from "./graph";

export type Severity = "high" | "medium" | "low";
export type Point = [number, number, number];

export interface Block {
  id: string;
  name: string;
  title: string;
  shape: "slab" | "box" | "sphere";
  x: number;
  y: number;
  z: number;
  width: number;
  height: number;
  depth: number;
  severity?: Severity;
  trace?: "on" | "failed";
}

export interface Link {
  id: string;
  from: Point;
  to: Point;
  public: boolean;
}

export interface Scene {
  blocks: Block[];
  links: Link[];
  centre: Point;
  radius: number;
}

const PIXELS = 50; // canvas pixels to one scene unit
const SLAB = 0.3;
const BOX = 1.2;
const RANK: Record<Severity, number> = { low: 1, medium: 2, high: 3 };

export function buildScene(
  nodes: CanvasNode[],
  edges: FlowEdge[],
  findings: { node_id: string | null; severity: Severity }[],
): Scene {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const worst = new Map<string, Severity>();
  for (const f of findings) {
    const current = f.node_id ? worst.get(f.node_id) : undefined;
    if (f.node_id && (!current || RANK[f.severity] > RANK[current])) {
      worst.set(f.node_id, f.severity);
    }
  }
  const ancestors = (n: CanvasNode) => {
    const found: CanvasNode[] = [];
    for (let p = n.parentId; p && byId.has(p) && found.length < 8; p = byId.get(p)!.parentId) {
      found.push(byId.get(p)!);
    }
    return found;
  };

  const blocks: Block[] = nodes.map((n) => {
    const above = ancestors(n);
    const shape = n.type === "container" ? "slab" : n.type === "internet" ? "sphere" : "box";
    const width = n.width ?? n.measured?.width ?? (shape === "sphere" ? 120 : 190);
    const depth = n.height ?? n.measured?.height ?? (shape === "sphere" ? 44 : 60);
    const left = above.reduce((sum, p) => sum + p.position.x, n.position.x);
    const top = above.reduce((sum, p) => sum + p.position.y, n.position.y);
    const height = shape === "slab" ? SLAB : BOX;
    return {
      id: n.id,
      name: n.data.name,
      title: n.data.title,
      shape,
      x: (left + width / 2) / PIXELS,
      y: above.length * SLAB + height / 2,
      z: (top + depth / 2) / PIXELS,
      width: width / PIXELS,
      height,
      depth: depth / PIXELS,
      severity: worst.get(n.id),
      trace: n.data.trace,
    };
  });

  const placed = new Map(blocks.map((b) => [b.id, b]));
  const top = (b: Block): Point => [b.x, b.y + b.height / 2, b.z];
  const links: Link[] = edges.flatMap((e) => {
    const from = placed.get(e.source);
    const to = placed.get(e.target);
    if (!from || !to) return [];
    const open = typeof e.label === "string" && e.label.endsWith(" public");
    return [{ id: e.id, from: top(from), to: top(to), public: open }];
  });

  if (!blocks.length) return { blocks, links, centre: [0, 0, 0], radius: 10 };
  const xs = blocks.flatMap((b) => [b.x - b.width / 2, b.x + b.width / 2]);
  const zs = blocks.flatMap((b) => [b.z - b.depth / 2, b.z + b.depth / 2]);
  const centre: Point = [
    (Math.min(...xs) + Math.max(...xs)) / 2,
    0,
    (Math.min(...zs) + Math.max(...zs)) / 2,
  ];
  const radius = Math.hypot(Math.max(...xs) - centre[0], Math.max(...zs) - centre[2]);
  return { blocks, links, centre, radius: Math.max(radius, 5) };
}
