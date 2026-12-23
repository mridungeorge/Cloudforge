// The AI design domain in the browser: types for the /v1/ai routes, the calls, and the pure
// helpers the editor uses (docs/BUILD_PROMPT_AI.md). Figures always come from the API engines.
import type { Edge as FlowEdge, Node as FlowNode } from "@xyflow/react";
import { request } from "./api";
import type { DesignFigures, DesignOptions, FieldSpec, Layout, Op, Suggestion } from "./api";

export type Lens = "direct" | "aws" | "azure" | "gcp";
export const LENSES: Lens[] = ["direct", "aws", "azure", "gcp"];
export const LENS_NAMES: Record<Lens, string> = {
  direct: "Claude API",
  aws: "Amazon Bedrock",
  azure: "Microsoft Foundry",
  gcp: "Google Vertex AI",
};

export type Carries =
  | "request"
  | "context"
  | "tool_call"
  | "documents"
  | "audio"
  | "fallback"
  | "evaluates"
  | "traces";

export interface AiKind {
  kind: string;
  title: string;
  group: string;
  summary: string;
  props: Record<string, FieldSpec & { description: string | null }>;
  usage: Record<string, FieldSpec & { description: string | null }>;
  connects_to: string[];
  accepts_user: boolean;
  lessons: string[];
}

export interface AiNode {
  id: string;
  kind: string;
  name: string;
  props: Record<string, unknown>;
  usage: Record<string, unknown>;
}

export interface AiEdge {
  from: string;
  to: string;
  carries: Carries;
}

export interface AiIR {
  domain: "ai";
  project: { name: string; environment: string; owner: string };
  requirements: Record<string, unknown> & { priorities: AiPriority[] };
  placement: { hosting: string; primary_region: string; hosting_project: string | null };
  nodes: AiNode[];
  edges: AiEdge[];
  decisions: { id: string; topic: string; choice: string; why: string }[];
}

export interface AiState {
  id: string;
  name: string;
  version: number;
  ir: AiIR;
  layout: Layout;
  can_undo: boolean;
  can_redo: boolean;
}

export interface Finding {
  rule_id: string;
  lens: string;
  severity: "high" | "medium" | "low";
  title: string;
  node_id: string | null;
  detail: string;
  fix: Op[] | null;
  lessons: string[];
}

export interface CostLine {
  node_id: string;
  label: string;
  quantity: string;
  unit: string;
  monthly_usd: string | null;
  source_url: string | null;
  note: string | null;
}

export interface Evaluation {
  lens: Lens;
  cost: {
    monthly_usd: string;
    complete: boolean;
    low_usd: string;
    high_usd: string;
    per_1000_requests_usd: string | null;
    lines: CostLine[];
  };
  context: {
    node_id: string;
    model: string | null;
    window: number | null;
    input_tokens: number;
    headroom: number | null;
    status: string;
    detail: string;
  }[];
  latency: {
    paths: {
      entry: string;
      total_ms: number | null;
      first_token_ms: number | null;
      unknown: string[];
      meets_total: boolean | null;
    }[];
    assumptions: string[];
  };
  availability: { composite_pct: string | null; note: string };
  review: { findings: Finding[]; high: number; medium: number; low: number };
}

export type AiPriority =
  | "quality_first"
  | "safety_first"
  | "privacy_first"
  | "cost_first"
  | "latency_first"
  | "simplicity_first";

export interface AiProfile {
  id: AiPriority;
  title: string;
  optimises_for: string;
  not_covered: string[];
}

export interface AiPreview {
  base_version: number;
  changes: string[];
  not_covered: string[];
  before: { monthly_usd: string; high: number };
  after: { monthly_usd: string; high: number };
  blockers: string[];
}

export interface AiPattern {
  id: string;
  title: string;
  summary: string;
  use_when: string;
  avoid_when: string;
  lesson: string;
  reference: { title: string; url: string; licence: string } | null;
}

export interface AiEntry {
  id: string;
  title: string;
  group: string;
  problem: string;
  avoid_when: string;
  in_practice: string;
  impact: { cost: string; complexity: string; note: string };
  links: { title: string; url: string }[];
}

export interface Lesson {
  id: string;
  phase: string;
  title: string;
  url: string;
  why: string[];
}

export interface AiExportStatus {
  id: string;
  lens: Lens;
  status: "running" | "passed" | "failed";
  steps: { name: string; passed: boolean; output: string; node_ids: string[] }[];
  message: string | null;
}

export interface AiSuggestionList {
  currency: string;
  now: DesignFigures;
  note: string | null;
  suggestions: Suggestion[];
  ideas: {
    entry: string;
    title: string;
    problem: string;
    in_practice: string;
    avoid_when: string;
    impact: string;
    links: { title: string; url: string }[];
    ops: Op[];
  }[];
}

const ai = (id: string) => `/v1/ai/projects/${encodeURIComponent(id)}`;

export const aiApi = {
  catalog: () => request<{ version: string; kinds: AiKind[] }>("GET", "/v1/ai/catalog"),
  create: (name: string) => request<AiState>("POST", "/v1/ai/projects", { name }),
  get: (id: string) => request<AiState>("GET", ai(id)),
  edit: (id: string, baseVersion: number, ops: Op[]) =>
    request<AiState>("POST", `${ai(id)}/ops`, { base_version: baseVersion, ops }),
  undo: (id: string) => request<AiState>("POST", `${ai(id)}/undo`),
  redo: (id: string) => request<AiState>("POST", `${ai(id)}/redo`),
  evaluate: (ir: AiIR, lens: Lens) =>
    request<Evaluation>("POST", `/v1/ai/engines/evaluate?lens=${lens}`, ir),
  compare: (ir: AiIR) =>
    request<{ lenses: Record<Lens, Evaluation> }>("POST", "/v1/ai/engines/compare", ir),
  suggestions: (ir: AiIR, lens: Lens) =>
    request<AiSuggestionList>("POST", `/v1/ai/engines/suggestions?lens=${lens}`, ir),
  options: (ir: AiIR, lens: Lens) =>
    request<DesignOptions>("POST", `/v1/ai/engines/options?lens=${lens}`, ir),
  patterns: () => request<AiPattern[]>("GET", "/v1/ai/patterns"),
  applyPattern: (id: string, baseVersion: number, patternId: string) =>
    request<AiState>("POST", `${ai(id)}/patterns`, {
      base_version: baseVersion,
      pattern_id: patternId,
    }),
  profiles: () => request<AiProfile[]>("GET", "/v1/ai/profiles"),
  previewPriorities: (id: string, priorities: AiPriority[], lens: Lens) =>
    request<AiPreview>("POST", `${ai(id)}/priorities/preview`, { priorities, lens }),
  applyPriorities: (id: string, priorities: AiPriority[], baseVersion: number) =>
    request<AiState>("POST", `${ai(id)}/priorities/apply`, {
      priorities,
      base_version: baseVersion,
    }),
  library: () =>
    request<{ credits: { title: string; url: string }[]; entries: AiEntry[] }>(
      "GET",
      "/v1/ai/library",
    ),
  previewEntry: (id: string, entry: string, lens: Lens) =>
    request<AiPreview>("POST", `${ai(id)}/library/${encodeURIComponent(entry)}/preview`, {
      lens,
    }),
  applyEntry: (id: string, entry: string, baseVersion: number) =>
    request<AiState>("POST", `${ai(id)}/library/${encodeURIComponent(entry)}/apply`, {
      base_version: baseVersion,
    }),
  learningPath: (id: string, lens: Lens) =>
    request<{ source: { title: string; url: string; licence: string }; lessons: Lesson[] }>(
      "GET",
      `${ai(id)}/learning-path?lens=${lens}`,
    ),
  designHosting: (id: string, lens: Lens) =>
    request<{ cloud_project_id: string; ai: AiState }>("POST", `${ai(id)}/hosting?lens=${lens}`),
  evidence: (id: string) =>
    request<{ at: string; version: number; suite: string; measured: string }[]>(
      "GET",
      `${ai(id)}/lab-evidence`,
    ),
  addEvidence: (id: string, text: string) =>
    request<{ added: number; skipped: number }>("POST", `${ai(id)}/lab-evidence`, { text }),
  startExport: (id: string, lens: Lens) =>
    request<AiExportStatus>("POST", `${ai(id)}/export?lens=${lens}`),
  exportStatus: (job: string) =>
    request<AiExportStatus>("GET", `/v1/ai/exports/${encodeURIComponent(job)}`),
  downloadUrl: (job: string) => `/api/v1/ai/exports/${encodeURIComponent(job)}/download`,
};

/** The AI reference patterns as choices for the template picker. */
export const aiTemplates = async () => (await aiApi.patterns()).map((p) => ({ ...p, parts: [] }));

// -- pure helpers

// Columns from the way in to the supporting parts; a node's column comes from its kind's group.
export const COLUMNS: { title: string; groups: string[] }[] = [
  { title: "Interface", groups: ["interface"] },
  { title: "Safety", groups: ["safety"] },
  { title: "Agents and steps", groups: ["agent"] },
  { title: "Models", groups: ["model", "platform"] },
  { title: "Knowledge", groups: ["knowledge"] },
  { title: "Quality and operations", groups: ["quality", "operations"] },
];
const COLUMN_WIDTH = 240;
const ROW_HEIGHT = 96;

export function columnOf(group: string): number {
  const found = COLUMNS.findIndex((c) => c.groups.includes(group));
  return found === -1 ? COLUMNS.length - 1 : found;
}

/** Saved positions where there are some; the rest stacked in their group's column. */
export function placeNodes(
  nodes: AiNode[],
  layout: Layout,
  kinds: Map<string, AiKind>,
): Record<string, { x: number; y: number }> {
  const rows = new Map<number, number>();
  const out: Record<string, { x: number; y: number }> = {};
  for (const node of nodes) {
    const saved = layout[node.id];
    const column = columnOf(kinds.get(node.kind)?.group ?? "");
    const row = rows.get(column) ?? 0;
    rows.set(column, row + 1);
    out[node.id] = saved ? { x: saved.x, y: saved.y } : { x: column * COLUMN_WIDTH, y: row * ROW_HEIGHT };
  }
  return out;
}

export type AiCanvasNode = FlowNode<
  { name: string; title: string; service: string; high: number; failed: boolean },
  "ai"
>;

export function toAiFlow(
  ir: AiIR,
  layout: Layout,
  kinds: Map<string, AiKind>,
  findings: Finding[],
  failed: string[] = [],
): { nodes: AiCanvasNode[]; edges: FlowEdge[] } {
  const where = placeNodes(ir.nodes, layout, kinds);
  const high = new Map<string, number>();
  for (const f of findings) {
    if (f.node_id && f.severity === "high") high.set(f.node_id, (high.get(f.node_id) ?? 0) + 1);
  }
  return {
    nodes: ir.nodes.map((n) => ({
      id: n.id,
      type: "ai",
      position: where[n.id],
      data: {
        name: n.name,
        title: kinds.get(n.kind)?.title ?? n.kind,
        service: "",
        high: high.get(n.id) ?? 0,
        failed: failed.includes(n.id),
      },
    })),
    edges: ir.edges.map((e) => ({
      id: `${e.from}->${e.to}`,
      source: e.from,
      target: e.to,
      label: e.carries === "request" ? undefined : e.carries.replace("_", " "),
      animated: e.carries === "traces" || e.carries === "evaluates",
    })),
  };
}

/** What a new edge carries, from the kinds at each end. The API checks it is allowed. */
export function carriesFor(from: string, to: string): Carries {
  if (from === "eval_suite") return "evaluates";
  if (to === "tracing") return "traces";
  if (to === "tool" || to === "mcp_server" || to === "code_sandbox") return "tool_call";
  if (from === "document_source") return "documents";
  if (["retriever", "memory_store", "reranker"].includes(to)) return "context";
  if (["speech_to_text", "text_to_speech"].includes(to)) return "audio";
  return "request";
}

export function connectAiOp(ir: AiIR, source: string, target: string): Op | null {
  const kind = (id: string) => ir.nodes.find((n) => n.id === id)?.kind;
  const from = kind(source);
  const to = kind(target);
  if (!from || !to || source === target) return null;
  if (ir.edges.some((e) => e.from === source && e.to === target)) return null;
  return { op: "connect", from: source, to: target, carries: carriesFor(from, to) };
}

export function money(value: string | null | undefined): string {
  if (value === null || value === undefined) return "no price";
  const n = Number(value);
  return `USD ${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}
