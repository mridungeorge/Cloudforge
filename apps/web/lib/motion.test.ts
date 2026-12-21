import { describe, expect, it } from "vitest";
import { costChange, formatAmount, toCents } from "./motion";

describe("cost change after an edit", () => {
  it("reads the engine's decimal strings as whole cents", () => {
    expect(toCents("745.37")).toBe(74537n);
    expect(toCents("745.3")).toBe(74530n);
    expect(toCents("12")).toBe(1200n);
    expect(toCents("not a number")).toBeNull();
  });

  it("says how much the edit added or saved, exactly", () => {
    expect(costChange("745.37", "787.47")).toBe("+42.10");
    expect(costChange("787.47", "745.37")).toBe("−42.10");
    expect(costChange("0.10", "0.30")).toBe("+0.20"); // no float error
    expect(costChange("1689.48", "2689.48")).toBe("+1,000.00");
  });

  it("says nothing when the total did not change or cannot be read", () => {
    expect(costChange("745.37", "745.37")).toBeNull();
    expect(costChange("x", "745.37")).toBeNull();
  });

  it("formats an in-between value like the engine's figure", () => {
    expect(formatAmount(1234.5)).toBe("1,234.50");
    expect(formatAmount(0)).toBe("0.00");
  });
});
