import { describe, expect, it } from "vitest";
import type { Kind, Layout } from "./api";
import { autoLayout, connectOp, freeSpot, orderByDepth, positionFor, toFlow } from "./graph";
import type { CloudForgeIR, IrNode } from "./ir";

const kind = (name: string, extra: Partial<Kind> = {}): Kind => ({
  kind: name,
  title: name,
  group: "network",
  props: {},
  usage: {},
  allow_root: false,
  allowed_parents: [],
  connects_to: [],
  accepts_public: false,
  clouds: { aws: { service: "a" }, azure: { service: "b" }, gcp: { service: "c" } },
  notes: null,
  ...extra,
});

const kinds = new Map(
  [
    kind("network", { allow_root: true }),
    kind("subnet_tier", { allowed_parents: ["network"] }),
    kind("vm_group", { allowed_parents: ["subnet_tier"] }),
    kind("sql_database", { allowed_parents: ["subnet_tier"] }),
  ].map((k) => [k.kind, k]),
);

const node = (id: string, k: string, parent: string | null = null): IrNode =>
  ({ id, kind: k, name: id, parent, props: {}, usage: {} }) as IrNode;

const ir = {
  schema_version: "1.0",
  nodes: [node("web", "vm_group", "app"), node("app", "subnet_tier", "net"), node("net", "network")],
  edges: [{ from: "internet", to: "web", protocol: "https", port: 443, exposure: "public" }],
} as unknown as CloudForgeIR;

describe("graph", () => {
  it("gives the network group one zone lane per zone", () => {
    const three = { ...ir, placement: { zones: 3 } } as unknown as CloudForgeIR;
    const { nodes } = toFlow(three, {} as Layout, kinds);
    expect(nodes.find((n) => n.id === "net")?.data.zones).toBe(3);
    expect(nodes.find((n) => n.id === "app")?.data.zones).toBeUndefined();
    expect(toFlow(ir, {} as Layout, kinds).nodes.find((n) => n.id === "net")?.data.zones).toBe(2);
  });

  it("orders containers before their children", () => {
    expect(orderByDepth(ir.nodes!).map((n) => n.id)).toEqual(["net", "app", "web"]);
  });

  it("nests nodes, adds the internet source and honours saved positions", () => {
    const layout: Layout = { web: { x: 5, y: 6 } };
    const { nodes, edges } = toFlow(ir, layout, kinds);
    expect(nodes.map((n) => n.id)).toEqual(["internet", "net", "app", "web"]);
    const web = nodes.find((n) => n.id === "web")!;
    expect([web.parentId, web.position, web.type]).toEqual(["app", { x: 5, y: 6 }, "resource"]);
    expect(nodes.find((n) => n.id === "net")!.type).toBe("container");
    expect(edges[0]).toMatchObject({ source: "internet", target: "web", label: "https:443 public" });
  });

  it("labels nodes with the service of the chosen cloud without changing the graph", () => {
    const aws = toFlow(ir, {}, kinds);
    const azure = toFlow(ir, {}, kinds, "azure");
    const title = (flow: typeof aws) => flow.nodes.find((n) => n.id === "web")!.data.title;
    expect([title(aws), title(azure)]).toEqual(["a", "b"]);
    expect(azure.edges).toEqual(aws.edges);
    expect(azure.nodes.map((n) => n.position)).toEqual(aws.nodes.map((n) => n.position));
  });

  it("gives unplaced siblings different positions", () => {
    expect(positionFor(1)).not.toEqual(positionFor(0));
  });

  it("proposes sensible connection defaults", () => {
    expect(connectOp("internet", node("a", "load_balancer_http"))).toMatchObject({
      protocol: "https",
      port: 443,
      exposure: "public",
    });
    expect(connectOp("web", node("db", "sql_database"))).toMatchObject({
      protocol: "tcp",
      port: 5432,
      exposure: "private",
    });
  });

  it("auto-layout places every node and sizes containers around children", async () => {
    const layout = await autoLayout(ir, kinds);
    expect(Object.keys(layout).sort()).toEqual(["app", "internet", "net", "web"]);
    expect(layout.net.width!).toBeGreaterThan(layout.app.width!);
  });
});

describe("freeSpot", () => {
  const ir = (nodes: IrNode[]) => ({ nodes, edges: [] }) as unknown as CloudForgeIR;
  const tier = node("tier", "subnet_tier");
  const box = { x: 20, y: 48, width: 190, height: 60 };

  it("goes under a sibling, never on it", () => {
    const [a, b] = [node("a", "vm_group", "tier"), node("b", "vm_group", "tier")];
    const spot = freeSpot(b, ir([tier, a, b]), { tier: { x: 0, y: 0, width: 250, height: 340 }, a: box }, kinds)!;
    expect(spot.y).toBeGreaterThanOrEqual(box.y + box.height);
  });

  it("says when the container has no room, and always finds some outside one", () => {
    const [a, b] = [node("a", "vm_group", "tier"), node("b", "vm_group", "tier")];
    const small = { tier: { x: 0, y: 0, width: 230, height: 130 }, a: box };
    expect(freeSpot(b, ir([tier, a, b]), small, kinds)).toBeNull();
    const top = node("n", "vm_group");
    expect(freeSpot(top, ir([tier, top]), small, kinds)).not.toBeNull();
  });
});
