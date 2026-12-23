import { describe, expect, it } from "vitest";
import { fieldLabel, readableChange } from "./labels";

describe("labels", () => {
  it("puts settings and changes in plain words", () => {
    expect(fieldLabel("memory_gb")).toBe("Memory (GB)");
    expect(readableChange("NAT: per_zone True -> False")).toBe("NAT: one in every zone, from yes to no");
    expect(readableChange("Placement: dr_strategy backup_restore -> pilot_light")).toBe("Placement: dr strategy, from backup restore to pilot light");
    expect(readableChange("Add Backups")).toBe("Add Backups");
  });
});
