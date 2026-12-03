import { describe, expect, test } from "vitest";
import type { CanvasNode } from "./graph";
import { buildScene } from "./scene";

const node = (id: string, type: string, x: number, y: number, extra: object = {}): CanvasNode => ({
  id,
  type,
  position: { x, y },
  data: { title: `${id} service`, name: id, kind: type },
  ...extra,
});

const nodes = [
  node("internet", "internet", 0, 0),
  node("net", "container", 200, 0, { width: 600, height: 400 }),
  node("sub", "container", 50, 50, { parentId: "net", width: 250, height: 300 }),
  node("web", "resource", 20, 40, { parentId: "sub", width: 190, height: 60 }),
];
const edges = [
  { id: "internet->web", source: "internet", target: "web", label: "https:443 public" },
  { id: "web->ghost", source: "web", target: "ghost" },
];

describe("buildScene", () => {
  const scene = buildScene(nodes, edges, []);
  const block = (id: string) => scene.blocks.find((b) => b.id === id)!;

  test("children are placed relative to their parents", () => {
    // web's centre in canvas pixels: 200+50+20+95 across, 0+50+40+30 down; 50 px to a unit.
    expect(block("web").x).toBeCloseTo(7.3);
    expect(block("web").z).toBeCloseTo(2.4);
  });

  test("containers are slabs, stacked, and resources stand on top", () => {
    expect([block("net").shape, block("web").shape, block("internet").shape]).toEqual([
      "slab",
      "box",
      "sphere",
    ]);
    const top = (id: string) => block(id).y + block(id).height / 2;
    const bottom = (id: string) => block(id).y - block(id).height / 2;
    expect(bottom("sub")).toBeCloseTo(top("net"));
    expect(bottom("web")).toBeCloseTo(top("sub"));
  });

  test("links join block tops, mark public traffic and skip missing ends", () => {
    expect(scene.links.map((l) => l.id)).toEqual(["internet->web"]);
    expect(scene.links[0].public).toBe(true);
    expect(scene.links[0].to[1]).toBeCloseTo(block("web").y + block("web").height / 2);
  });

  test("a block takes the worst severity of its findings", () => {
    const found = buildScene(nodes, edges, [
      { node_id: "web", severity: "low" },
      { node_id: "web", severity: "high" },
      { node_id: null, severity: "high" },
    ]);
    expect(found.blocks.find((b) => b.id === "web")!.severity).toBe("high");
    expect(found.blocks.find((b) => b.id === "sub")!.severity).toBeUndefined();
  });

  test("the centre and radius cover every block", () => {
    for (const b of scene.blocks) {
      expect(Math.hypot(b.x - scene.centre[0], b.z - scene.centre[2])).toBeLessThanOrEqual(
        scene.radius,
      );
    }
  });
});
