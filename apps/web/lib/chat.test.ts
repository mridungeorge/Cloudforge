import { describe, expect, it } from "vitest";
import { parseEvents } from "./chat";

describe("parseEvents", () => {
  it("returns whole events and keeps the unfinished one", () => {
    const first = parseEvents('data: {"type":"text","delta":"Hi"}\n\ndata: {"type":"re');
    expect(first.events).toEqual([{ type: "text", delta: "Hi" }]);
    const second = parseEvents(`${first.rest}set"}\n\n`);
    expect(second.events).toEqual([{ type: "reset" }]);
    expect(second.rest).toBe("");
  });
});
