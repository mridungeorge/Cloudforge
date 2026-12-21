import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

function answer(status: number, body: string) {
  const assign = vi.fn();
  vi.stubGlobal("window", { location: { assign } });
  vi.stubGlobal("fetch", async () => new Response(body, { status }));
  return assign;
}
const soon = () => new Promise((done) => setTimeout(() => done("waiting"), 20));

describe("a signed-out visitor", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("goes to sign in without an error on the page they leave", async () => {
    for (const call of [api.listProjects, api.me]) {
      const assign = answer(401, '{"detail":"sign in first"}');
      expect(await Promise.race([call().catch(() => "error shown"), soon()])).toBe("waiting");
      expect(assign).toHaveBeenCalledWith("/signin");
    }
  });

  it("still sees why a sign-in was refused", async () => {
    const assign = answer(401, '{"detail":"that email and password do not match"}');
    await expect(api.logIn("a@example.com", "x")).rejects.toThrow("do not match");
    expect(assign).not.toHaveBeenCalled();
  });

  it("is told in plain words when the server is away", async () => {
    answer(502, "Bad gateway");
    await expect(api.logIn("a@example.com", "x")).rejects.toThrow("Try again in a minute");
  });
});
