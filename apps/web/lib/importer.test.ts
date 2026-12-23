import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type { Catalog, Cloud, ProviderServices } from "./api";
import catalogFixture from "./fixtures/catalog.json";
import type { IrNode } from "./ir";
import { importTerraform, machine, OTHER_SERVICES } from "./importer";

const here = import.meta.dirname;
const catalog = catalogFixture as unknown as Catalog;
const read = (p: string) => JSON.parse(readFileSync(path.join(here, p), "utf-8"));
const services = Object.fromEntries(
  (["aws", "azure", "gcp"] as Cloud[]).map((c) => [
    c,
    (read(`../../../packages/catalog/services/${c}.json`).services as object[]).map((s) => ({ aliases: [], summary: "", kind: null, ...s })),
  ]),
) as unknown as ProviderServices;
const plans = read("fixtures/imports.json") as Record<string, unknown[]>;
const from = (resources: unknown[]) => importTerraform(JSON.stringify({ resource_changes: resources }), "Mine", catalog, services, []);
const state = (...resources: object[]) =>
  importTerraform(JSON.stringify({ values: { root_module: { child_modules: [{ resources }] } } }), "Mine", catalog, services, []);

describe("importTerraform", () => {
  // The app's own exports, planned by Terraform, come back as the parts they were made from.
  it.each(Object.keys(plans))("brings back the main parts of %s", (key) => {
    const [cloud, design] = key.split(".");
    const golden = read(`../../api/tests/golden/${design}.json`).nodes as IrNode[];
    const made = from(plans[key]);
    expect(made.cloud).toBe(cloud);
    expect(made.ir.placement.primary_region).toBe("au_east");
    const kinds = new Set(made.ir.nodes!.map((n) => n.kind));
    const main = ["vm_group", "container_service", "function", "sql_database", "nosql_database", "cache", "load_balancer_http", "api_gateway", "object_storage", "nat_egress"];
    for (const kind of main.filter((k) => golden.some((n) => n.kind === k))) expect(kinds, `${key} ${kind}`).toContain(kind);
  });

  it("reads sizes, engines and counts from a state file", () => {
    const { ir, notes } = state(
      { type: "aws_vpc", name: "main", values: { cidr_block: "10.9.0.0/16", id: "vpc-1" } },
      { type: "aws_db_instance", name: "main", values: { identifier: "orders", engine: "mysql", instance_class: "db.m7g.xlarge", allocated_storage: 250, multi_az: true, password: "hunter2" } },
      { type: "aws_instance", name: "legacy", values: { instance_type: "x9weird.huge", tags: { Name: "Legacy box" } } },
      { type: "aws_kinesis_stream", name: "clicks", values: { name: "clicks", region: "ap-southeast-2", shard_count: 3 } },
      { type: "aws_glue_job", name: "uploads", values: { name: "uploads" } },
      { type: "aws_iam_role", name: "a", values: {} },
    );
    const by = (kind: string) => ir.nodes!.find((n) => n.kind === kind)!;
    expect(by("network").props).toEqual({ cidr: "10.9.0.0/16" });
    expect(by("sql_database")).toMatchObject({ name: "orders", props: { engine: "mysql", vcpu: 4, memory_gb: 16, storage_gb: 250, multi_zone: true } });
    expect(by("provider_service").props).toMatchObject({ aws: "aws-glue" });
    expect(by("event_stream").props).toEqual({ capacity_units: 3 });
    expect(notes.join(" ")).toContain("Legacy box");
    expect(JSON.stringify(ir)).not.toContain("hunter2");
    expect(ir.edges).toEqual([]);
  });

  it("keeps values inside what the catalogue accepts, and explains a wrong file", () => {
    const { ir } = state({ type: "aws_lambda_function", name: "f", values: { function_name: "f", memory_size: 999999, timeout: 5, runtime: "ruby3.3" } });
    expect(ir.nodes![0].props).toEqual({ memory_mb: 10240, timeout_seconds: 5 });
    expect(() => importTerraform("x", "n", catalog, services, [])).toThrow(/terraform show -json/);
    expect(() => state({ type: "random_string", name: "x", values: {} })).toThrow(/No AWS, Azure or Google/);
  });

  it("knows machine sizes by rule and admits when it does not", () => {
    expect(machine("m7i.2xlarge")).toEqual({ vcpu: 8, memory_gb: 32 });
    expect(machine("db.r7g.large")).toEqual({ vcpu: 2, memory_gb: 16 });
    expect(machine("t3.medium")).toEqual({ vcpu: 2, memory_gb: 4 });
    expect(machine("GP_Standard_D4ds_v5")).toEqual({ vcpu: 4, memory_gb: 16 });
    expect(machine("db-custom-2-7680")).toEqual({ vcpu: 2, memory_gb: 7.5 });
    expect(machine("p5.48xlarge")).toBeUndefined();
  });

  it("names only services the provider lists", () => {
    for (const [type, id] of Object.entries(OTHER_SERVICES)) {
      const cloud = ({ aws: "aws", azurerm: "azure", google: "gcp" } as const)[type.split("_")[0] as "aws"];
      expect(services[cloud].some((s) => s.id === id), `${type} ${id}`).toBe(true);
    }
  });
});
