import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type { IrNode } from "./ir";
import { dataAtRisk, readPlan } from "./plan";

const here = import.meta.dirname;
const nodes = (JSON.parse(readFileSync(path.join(here, "../../api/tests/golden/three_tier.json"), "utf-8")) as { nodes: IrNode[] }).nodes;
// Resource addresses and actions from Terraform's own plan of the exported three-tier design.
const plans = JSON.parse(readFileSync(path.join(here, "fixtures/plans.json"), "utf-8")) as Record<string, { address: string; change: { actions: string[] } }[]>;

describe("readPlan", () => {
  it.each(["aws", "azure", "gcp"])("puts most of a real %s plan on the diagram", (cloud) => {
    const view = readPlan(JSON.stringify({ resource_changes: plans[cloud] }), nodes);
    const placed = [...view.parts.values()].reduce((n, p) => n + p.resources.length, 0);
    expect(placed / (placed + view.shared.length)).toBeGreaterThan(0.6);
    for (const id of ["web", "db", "cache", "assets", "alb", "nat", "net", "monitoring"]) {
      expect(view.parts.has(id), `${cloud} ${id}`).toBe(true);
    }
    expect(view.counts.delete + view.counts.replace + view.counts.update).toBe(0);
    expect(dataAtRisk(view, nodes)).toEqual([]);
  });

  it("shows the most serious action and warns when data would go", () => {
    const text = JSON.stringify({
      resource_changes: [
        { address: 'module.data.aws_db_instance.this["db"]', mode: "managed", type: "aws_db_instance", index: "db", change: { actions: ["delete", "create"] } },
        { address: 'module.data.aws_db_parameter_group.this["db"]', mode: "managed", type: "aws_db_parameter_group", index: "db", change: { actions: ["update"] } },
        { address: 'module.compute.aws_launch_template.this["web"]', mode: "managed", type: "aws_launch_template", index: "web", change: { actions: ["delete"] } },
        { address: "data.aws_region.current", mode: "data", type: "aws_region", change: { actions: ["read"] } },
        { address: 'module.x.aws_s3_bucket.this["assets"]', mode: "managed", type: "aws_s3_bucket", index: "assets", change: { actions: ["no-op"] } },
      ],
      resource_drift: [
        { address: 'module.security.aws_security_group.this["web"]', mode: "managed", type: "aws_security_group", index: "web", change: { actions: ["update"] } },
      ],
    });
    const view = readPlan(text, nodes);
    expect(view.parts.get("db")?.action).toBe("replace");
    expect(view.parts.has("assets")).toBe(false);
    expect(dataAtRisk(view, nodes).map((n) => n.id)).toEqual(["db"]);
    expect([...view.drift.keys()]).toEqual(["web"]);
  });

  it("keeps no values from the file, and explains a wrong one", () => {
    const secret = "hunter2-not-kept";
    const text = JSON.stringify({
      variables: { password: { value: secret } },
      resource_changes: [{ address: "aws_x.y", mode: "managed", type: "aws_x", change: { actions: ["create"], after: { password: secret } } }],
    });
    const view = readPlan(text, nodes);
    expect(JSON.stringify([...view.parts, view.shared, [...view.drift]])).not.toContain(secret);
    expect(() => readPlan("nope", nodes)).toThrow(/terraform show -json/);
    expect(() => readPlan('{"values":{}}', nodes)).toThrow(/not a Terraform plan/);
  });
});
