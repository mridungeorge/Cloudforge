import { describe, expect, it } from "vitest";
import figures from "./landing-figures.json";
import { CLOUD_ROWS, commitmentNote, downtime, LINES, meterPct, money, STATIONS } from "./landing";

describe("landing figures", () => {
  it("formats money from the engine's decimal strings", () => {
    expect(money("745.37")).toBe("$745.37");
    expect(money("1689.48")).toBe("$1,689.48");
    expect(money(0)).toBe("$0.00");
  });

  it("turns availability into time down a month", () => {
    expect(downtime("99.73")).toBe("about 2 hours");
    expect(downtime("99.95")).toBe("22 minutes");
    expect(downtime("99.99")).toBe("4 minutes");
  });

  it("places availability on a 99 to 100 scale", () => {
    expect(meterPct("99.73")).toBeCloseTo(73);
    expect(meterPct("98.5")).toBe(0);
    expect(meterPct("100")).toBe(100);
  });

  it("lists every cloud, with a pending row when the engines have no prices", () => {
    const rows = CLOUD_ROWS(figures);
    expect(rows.map((r) => r.cloud)).toEqual(["aws", "azure", "gcp"]);
    const aws = rows[0];
    expect(aws.total).toBe(money(figures.clouds.aws.on_demand));
    expect(aws.label).toBe("AWS, Sydney");
    const widest = Math.max(...rows.map((r) => r.width));
    expect(widest).toBe(100);
    for (const row of rows) {
      if (!(row.cloud in figures.clouds)) expect(row.total).toBeNull();
    }
  });

  it("draws one station per part outside the subnets, on a known line", () => {
    const parts = STATIONS.filter((s) => s.id !== "internet");
    // 16 parts: 12 stations plus the network and its three subnets, drawn as zones.
    expect(parts.length + 4).toBe(figures.parts);
    for (const s of STATIONS) expect(LINES[s.line]).toBeDefined();
    expect(new Set(STATIONS.map((s) => s.id)).size).toBe(STATIONS.length);
  });
});

describe("commitmentNote", () => {
  it("does not call an on-demand total a commitment price", () => {
    expect(commitmentNote("563.37", "0")).toBe("No commitment prices are loaded for these services yet.");
  });
  it("says how much of the bill a partial commitment covers", () => {
    expect(commitmentNote("521.12", "63")).toContain("which covers 63% of the bill");
  });
});
