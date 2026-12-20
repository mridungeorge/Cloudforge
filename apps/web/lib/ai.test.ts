// AFR-04: the AI canvas places, draws and connects AI components.
import { describe, expect, it } from "vitest";
import {
  carriesFor,
  columnOf,
  connectAiOp,
  money,
  placeNodes,
  toAiFlow,
  type AiIR,
  type AiKind,
  type Finding,
} from "./ai";

const kind = (name: string, group: string): AiKind => ({
  kind: name,
  title: name.replace("_", " "),
  group,
  summary: "",
  props: {},
  usage: {},
  connects_to: [],
  accepts_user: false,
  lessons: [],
});
const KINDS = new Map(
  [
    kind("api_endpoint", "interface"),
    kind("chat_model", "model"),
    kind("retriever", "knowledge"),
    kind("tool", "agent"),
    kind("eval_suite", "quality"),
  ].map((k) => [k.kind, k]),
);
const node = (id: string, k: string) => ({ id, kind: k, name: id, props: {}, usage: {} });
const IR: AiIR = {
  domain: "ai",
  project: { name: "p", environment: "prod", owner: "o" },
  requirements: { priorities: [] },
  placement: { hosting: "provider_api", primary_region: "au_east", hosting_project: null },
  nodes: [node("api", "api_endpoint"), node("answer", "chat_model"), node("search", "retriever"), node("evals", "eval_suite")],
  edges: [{ from: "api", to: "answer", carries: "request" }],
  decisions: [],
};

describe("placeNodes", () => {
  it("puts each kind in its group's column and keeps saved positions", () => {
    const at = placeNodes(IR.nodes, { search: { x: 5, y: 6 } }, KINDS);
    expect(at.api.x).toBeLessThan(at.answer.x);
    expect(at.search).toEqual({ x: 5, y: 6 });
    expect(columnOf("nonsense")).toBe(columnOf("operations"));
  });
});

describe("toAiFlow", () => {
  it("marks components with high findings and failed export checks", () => {
    const findings: Finding[] = [
      { rule_id: "SA06", lens: "safety", severity: "high", title: "t", node_id: "api", detail: "", fix: null, lessons: [] },
      { rule_id: "OP01", lens: "operations", severity: "medium", title: "t", node_id: "answer", detail: "", fix: null, lessons: [] },
    ];
    const flow = toAiFlow(IR, {}, KINDS, findings, ["evals"]);
    const byId = Object.fromEntries(flow.nodes.map((n) => [n.id, n.data]));
    expect(byId.api.high).toBe(1);
    expect(byId.answer.high).toBe(0);
    expect(byId.evals.failed).toBe(true);
    expect(flow.edges).toHaveLength(1);
  });
});

describe("connectAiOp", () => {
  it("chooses what the edge carries from the kinds at each end", () => {
    expect(connectAiOp(IR, "answer", "search")).toEqual({ op: "connect", from: "answer", to: "search", carries: "context" });
    expect(connectAiOp(IR, "evals", "answer")?.carries).toBe("evaluates");
    expect(carriesFor("agent_loop", "tool")).toBe("tool_call");
  });
  it("refuses duplicates, loops onto itself and unknown ids", () => {
    expect(connectAiOp(IR, "api", "answer")).toBeNull();
    expect(connectAiOp(IR, "api", "api")).toBeNull();
    expect(connectAiOp(IR, "api", "nope")).toBeNull();
  });
});

describe("money", () => {
  it("says no price instead of guessing", () => {
    expect(money(null)).toBe("no price");
    expect(money("8346.333")).toBe("USD 8,346.33");
  });
});
