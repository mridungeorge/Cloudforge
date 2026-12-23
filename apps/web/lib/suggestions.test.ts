import { describe, expect, it } from "vitest";
import { compareFigures } from "./suggestions";

const base = { monthly: "100.00", complete: true, availability_pct: "99.9", high: 1, medium: 1, low: 0 };

describe("compareFigures", () => {
  it("says what changed and whether it is better", () => {
    expect(compareFigures(base, { ...base, monthly: "80.50", availability_pct: "99.95", high: 0 }, "USD")).toEqual([
      { text: "USD 19.50 a month less", better: true },
      { text: "Availability 99.9% to 99.95%", better: true },
      { text: "1 finding fewer", better: true },
    ]);
    expect(compareFigures(base, { ...base, monthly: "190.02" }, "USD")[0]).toEqual({ text: "USD 90.02 a month more", better: false });
  });

  it("says when a change adds a cost nobody publishes", () => {
    const some = { ...base, unpriced: 2 };
    expect(compareFigures(some, { ...some, unpriced: 3 }, "USD").slice(0, 1)).toEqual([
      { text: "Adds 1 part with no published price", better: null },
    ]);
  });

  it("never shows a missing price as free or unchanged", () => {
    const none = { ...base, monthly: null };
    expect(compareFigures(none, none, null)[0]).toEqual({ text: "No price here yet", better: null });
  });
});
