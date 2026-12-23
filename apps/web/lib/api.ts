import type { CloudForgeIR } from "./ir";

export interface FieldSpec {
  type: "integer" | "number" | "string" | "boolean" | "cidr";
  default: string | number | boolean;
  min: number | null;
  max: number | null;
  enum: string[] | null;
}

export type Cloud = "aws" | "azure" | "gcp";

export const CLOUD_NAMES: Record<Cloud, string> = {
  aws: "AWS",
  azure: "Azure",
  gcp: "Google Cloud",
};

export interface Kind {
  kind: string;
  title: string;
  group: string;
  props: Record<string, FieldSpec>;
  usage: Record<string, FieldSpec>;
  allow_root: boolean;
  allowed_parents: string[];
  connects_to: string[];
  accepts_public: boolean;
  clouds: Record<Cloud, { service: string }>;
  notes: string | null;
}

export interface Catalog {
  version: string;
  kinds: Kind[];
  regions: Record<string, { title: string; priced?: boolean } & Partial<Record<Cloud, string>>>;
}

/** A reference pattern a new design can start from. */
export interface Template {
  id: string;
  title: string;
  summary: string;
  use_when: string;
  avoid_when: string;
  parts: string[];
}

export interface NewProject {
  name: string;
  template?: string;
  region?: string;
  environment?: string;
  ir?: CloudForgeIR;
}

export interface ProviderService {
  id: string;
  name: string;
  category: string;
  url: string;
  summary: string; // the provider's own first sentence about it
  aliases: string[]; // short and earlier names, for search
  kind: string | null; // the supported kind that already deploys it
}

/** An everyday need and the services that meet it on each cloud, closest first. */
export type Need = { id: string; title: string; what: string } & Record<Cloud, string[]>;

export type ProviderServices = Record<Cloud, ProviderService[]>;

export interface Position {
  x: number;
  y: number;
  width?: number;
  height?: number;
}

export type Layout = Record<string, Position>;

export interface ProjectSummary {
  id: string;
  name: string;
  domain?: "cloud" | "ai";
}

export interface ProjectState extends ProjectSummary {
  version: number;
  ir: CloudForgeIR;
  layout: Layout;
  can_undo: boolean;
  can_redo: boolean;
}

/** One environment of a design: what it costs a month and what availability it promises. */
export interface EnvironmentFigures {
  id: string;
  size: string;
  currency: string | null;
  monthly: string | null; // null where the cloud or region has no prices
  complete: boolean;
  availability_pct: string | null;
}

/** The engines' figures for one design. */
export interface DesignFigures {
  monthly: string | null;
  complete: boolean;
  availability_pct: string | null;
  high: number;
  medium: number;
  low: number;
  /** Lines the cost leaves out because nobody publishes a price (AI designs). */
  unpriced?: number;
}

export interface Suggestion {
  id: string;
  kind: "change" | "fix";
  node_id: string | null;
  title: string;
  benefits: string[];
  trade_offs: string[];
  after: DesignFigures;
  ops: Op[];
}

/** The design taken in one direction, such as lowest cost. */
export interface DesignOption {
  id: string;
  title: string;
  aim: string;
  changes: string[];
  not_covered: string[];
  figures: DesignFigures;
  ops: Op[];
}

export interface DesignOptions {
  currency: string | null;
  budget: string | null;
  availability_target_pct: number | null;
  /** Why the cost is not the whole cost (AI designs). */
  note?: string | null;
  now: DesignFigures;
  options: DesignOption[];
}

export interface Comment {
  id: string;
  node_id: string | null;
  author: string | null; // null once the account is deleted
  text: string;
  resolved: boolean;
  created_at: string;
}

export interface Approval {
  required: boolean;
  version: number;
  approved_by: string[];
  made_by: string | null;
}

export interface SuggestionList {
  currency: string | null;
  now: DesignFigures;
  suggestions: Suggestion[];
  ideas: {
    need: string;
    title: string;
    what: string;
    benefit: string;
    trade_off: string;
    services: { id: string; name: string; summary: string; url: string }[];
    supported: boolean; // adding it adds a part this app builds
    ops: Op[];
  }[];
}

export type Op = { op: string } & Record<string, unknown>;

export interface Issue {
  code: string;
  message: string;
  node_id: string | null;
}

export type Role = "viewer" | "editor" | "owner";

export interface Member {
  user_id: string;
  email: string;
  role: Role;
}

export interface User {
  id: string;
  email: string;
}

/** What the sign-in page offers someone who is signed out. */
export interface SignInOptions {
  invite_only: boolean;
  password_reset: boolean;
}

export interface LoginResult extends User {
  mfa_required: boolean;
}

export interface GitHubStatus {
  configured: boolean;
  connected: boolean;
  install_url: string | null;
}

export interface PushResult {
  repo: string;
  branch: string;
  commit_url: string;
  pull_request_url: string | null;
}

export interface Enrolment {
  factor_id: string;
  secret: string;
  uri: string;
}

export const PRIORITIES = {
  availability_first: "Availability first",
  recovery_first: "Recovery first",
  security_first: "Security first",
  cost_first: "Cost first",
  performance_first: "Performance first",
  simplicity_first: "Simplicity first",
};

export type Priority = keyof typeof PRIORITIES;

export interface Figures {
  // Decimals arrive as strings; null when the cloud has no figures.
  monthly_usd: string | null;
  availability_pct: string | null;
  high: number;
  findings: string[];
}

export interface Preview {
  base_version: number;
  changes: string[];
  not_covered: string[];
  before: Figures;
  after: Figures;
  blockers: string[];
}

export type Level = "low" | "medium" | "high";

export interface LibraryEntry {
  id: string;
  title: string;
  group: string;
  problem: string;
  avoid_when: string;
  impact: { cost: Level; complexity: Level; note: string };
  applies: object | null;
  in_practice: string;
  clouds: Record<Cloud, string>;
  links: { title: string; url: string }[];
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly issues: Issue[] = [],
  ) {
    super(message);
  }
}

export type LabRow = {
  at: string;
  version: number;
  drill: string;
  target: string;
  result: "PASSED" | "FAILED";
  measured: string;
};

/** What a refusal without its own explanation means, in words a person can act on. */
const STATUS_MESSAGES: Record<number, string> = {
  403: "You don't have permission to do that on this design.",
  404: "That design or item no longer exists. It may have been deleted.",
  409: "This design changed in another tab or by another member. Reload to get the latest version.",
  413: "That is too large to send.",
  429: "Too many requests in a short time. Wait a minute and try again.",
};

/** Each browser words a dropped connection differently; this is said instead of any of them. */
export const OFFLINE_MESSAGE = "Can't reach CloudForge. Check your connection and try again.";

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, OFFLINE_MESSAGE, []);
  }
  // A signed-out visitor is sent to sign in; the sign-in calls report their own errors. The
  // promise stays open, so the page being left never shows the refusal.
  if (response.status === 401 && (method === "GET" || !path.startsWith("/v1/auth/"))) {
    window.location.assign("/signin");
    return new Promise<never>(() => {});
  }
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    const issues: Issue[] = detail?.issues ?? [];
    const message = issues.length
      ? issues.map((i) => i.message).join("; ")
      : typeof detail === "string"
        ? detail
        : response.status >= 500
          ? "CloudForge is not answering right now. Try again in a minute."
          : (STATUS_MESSAGES[response.status] ?? `That was refused (${response.status}).`);
    throw new ApiError(response.status, message, issues);
  }
  const text = response.status === 204 ? "" : await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

const project = (id: string) => `/v1/projects/${encodeURIComponent(id)}`;

export interface Extraction {
  version: number;
  patch: Record<string, unknown>;
  evidence: Record<string, string>;
  rejected: string[];
  conflicts: string[];
  unplaced: string[];
  cost_usd: string;
}

export interface CriticFinding {
  title: string;
  detail: string;
  lens: string;
  severity: "high" | "medium" | "low";
  node_ids: string[];
}

export interface Critique {
  version: number;
  findings: CriticFinding[];
  dropped: number;
}

export interface DeepReview {
  version: number;
  text: string;
  unsupported: string[];
  stopped: string | null;
  cost_usd: string;
}

export interface BundleDiff {
  from_version: string;
  to_version: string;
  design_changed: boolean;
  added: string[];
  removed: string[];
  changed: string[];
  notes: { version: string; notes: string[]; action: string | null }[];
  markdown: string;
}

export interface EvalRun {
  suite: string;
  at: string;
  model: string;
  prompt_version: string;
  passed: number;
  total: number;
  judge_average?: string | null;
}

export interface Metrics {
  days: number;
  calls: number;
  cost_usd_by_day: Record<string, string>;
  cost_usd_by_project: Record<string, string>;
  cost_usd_by_task: Record<string, string>;
  median_cost_usd_per_turn: string | null;
  median_cost_usd_per_session: string | null;
  cache_hit_rate: string | null;
  cache_hit_target: string;
  cache_hit_target_met: boolean | null;
  tool_error_rate: string | null;
  refusal_rate: string | null;
  fallback_rate: string | null;
  p95_first_token_ms: number | null;
  p95_call_ms: number | null;
  p95_turn_ms: number | null;
  evals: {
    model: string;
    prompt_version: string;
    at: string;
    passed: number;
    total: number;
    judge_average?: string | null;
  } | null;
  eval_history: EvalRun[];
  alerts: string[];
}

export interface BlueprintDelta {
  from_version: number;
  to_version: number;
  cloud: Cloud;
  summary: {
    summary?: Record<string, Record<string, number>>;
  };
  html: string;
}

export const api = {
  previewPriorities: (id: string, priorities: Priority[], cloud: Cloud) =>
    request<Preview>("POST", `${project(id)}/priorities/preview`, { priorities, cloud }),
  applyPriorities: (id: string, priorities: Priority[], baseVersion: number) =>
    request<ProjectState>("POST", `${project(id)}/priorities/apply`, {
      priorities,
      base_version: baseVersion,
    }),
  extractRequirements: (id: string, text: string) =>
    request<Extraction>("POST", `${project(id)}/requirements/extract`, { text }),
  critique: (id: string) => request<Critique>("POST", `${project(id)}/critique`),
  deepReview: (id: string) => request<DeepReview>("POST", `${project(id)}/deep-review`),
  blueprintDelta: (id: string, cloud: Cloud, fromVersion: number) =>
    request<BlueprintDelta>(
      "GET",
      `${project(id)}/blueprint/delta?cloud=${cloud}&from_version=${fromVersion}`,
    ),
  bundleDiff: (id: string, cloud: Cloud, older: unknown) =>
    request<BundleDiff>("POST", `${project(id)}/bundle/diff?cloud=${cloud}`, older),
  metrics: (days = 7) => request<Metrics>("GET", `/v1/ops/metrics?days=${days}`),
  library: () => request<LibraryEntry[]>("GET", "/v1/library"),
  previewEntry: (id: string, entry: string, cloud: Cloud) =>
    request<Preview>("POST", `${project(id)}/library/${encodeURIComponent(entry)}/preview`, {
      cloud,
    }),
  applyEntry: (id: string, entry: string, baseVersion: number) =>
    request<ProjectState>("POST", `${project(id)}/library/${encodeURIComponent(entry)}/apply`, {
      base_version: baseVersion,
    }),
  signUp: (email: string, password: string) =>
    request<User>("POST", "/v1/auth/signup", { email, password }),
  logIn: (email: string, password: string) =>
    request<LoginResult>("POST", "/v1/auth/login", { email, password }),
  signInOptions: () => request<SignInOptions>("GET", "/v1/auth/options"),
  recover: (email: string) => request<void>("POST", "/v1/auth/recover", { email }),
  resetPassword: (token: string, password: string, code?: string) =>
    request<void>("POST", "/v1/auth/reset", { token, password, ...(code ? { code } : {}) }),
  githubStatus: () => request<GitHubStatus>("GET", "/v1/github/status"),
  githubRepos: () => request<string[]>("GET", "/v1/github/repos"),
  githubPush: (jobId: string, repo: string, branch: string, pullRequest: boolean) =>
    request<PushResult>("POST", `/v1/exports/${encodeURIComponent(jobId)}/github`, {
      repo,
      branch,
      pull_request: pullRequest,
    }),
  labEvidence: (projectId: string) =>
    request<LabRow[]>("GET", `/v1/projects/${encodeURIComponent(projectId)}/lab-evidence`),
  addLabEvidence: (projectId: string, text: string) =>
    request<{ added: number; skipped: number; version: number }>(
      "POST",
      `/v1/projects/${encodeURIComponent(projectId)}/lab-evidence`,
      { text },
    ),
  clearLabEvidence: (projectId: string) =>
    request<void>("DELETE", `/v1/projects/${encodeURIComponent(projectId)}/lab-evidence`),
  mfaStatus: () => request<{ enabled: boolean }>("GET", "/v1/auth/mfa"),
  mfaEnroll: () => request<Enrolment>("POST", "/v1/auth/mfa/enroll"),
  mfaConfirm: (factorId: string, code: string) =>
    request<void>("POST", "/v1/auth/mfa/confirm", { factor_id: factorId, code }),
  mfaVerify: (code: string) => request<User>("POST", "/v1/auth/mfa/verify", { code }),
  mfaOff: (code: string) => request<void>("DELETE", "/v1/auth/mfa", { code }),
  logOut: () => request<void>("POST", "/v1/auth/logout"),
  me: () => request<User>("GET", "/v1/auth/me"),
  deleteAccount: (confirmEmail: string) =>
    request<void>("DELETE", "/v1/auth/me", { confirm_email: confirmEmail }),
  members: (id: string) => request<Member[]>("GET", `${project(id)}/members`),
  setMember: (id: string, email: string, role: Role) =>
    request<Member[]>("PUT", `${project(id)}/members`, { email, role }),
  deleteProject: (id: string, confirmName: string) =>
    request<void>("DELETE", project(id), { confirm_name: confirmName }),
  removeMember: (id: string, userId: string) =>
    request<void>("DELETE", `${project(id)}/members/${encodeURIComponent(userId)}`),
  catalog: () => request<Catalog>("GET", "/v1/catalog"),
  needs: () => request<Need[]>("GET", "/v1/catalog/needs"),
  services: () => request<ProviderServices>("GET", "/v1/catalog/services"),
  listProjects: () => request<ProjectSummary[]>("GET", "/v1/projects"),
  comments: (id: string) => request<Comment[]>("GET", `${project(id)}/comments`),
  addComment: (id: string, text: string, nodeId: string | null) =>
    request<Comment[]>("POST", `${project(id)}/comments`, { text, node_id: nodeId }),
  resolveComment: (id: string, comment: string, resolved: boolean) =>
    request<Comment[]>("PUT", `${project(id)}/comments/${encodeURIComponent(comment)}`, { resolved }),
  approval: (id: string) => request<Approval>("GET", `${project(id)}/approval`),
  approve: (id: string, version: number) => request<Approval>("POST", `${project(id)}/approval`, { version }),
  requireApproval: (id: string, required: boolean) =>
    request<Approval>("PUT", `${project(id)}/approval`, { required }),
  options: (ir: CloudForgeIR, cloud: Cloud) =>
    request<DesignOptions>("POST", `/v1/engines/options?cloud=${cloud}`, ir),
  suggestions: (ir: CloudForgeIR, cloud: Cloud) =>
    request<SuggestionList>("POST", `/v1/engines/suggestions?cloud=${cloud}`, ir),
  environments: (ir: CloudForgeIR, cloud: Cloud) =>
    request<EnvironmentFigures[]>("POST", `/v1/engines/environments?cloud=${cloud}`, ir),
  templates: () => request<Template[]>("GET", "/v1/catalog/templates"),
  createProject: (start: NewProject) => request<ProjectState>("POST", "/v1/projects", start),
  applyTemplate: (id: string, baseVersion: number, template: string) =>
    request<ProjectState>("POST", `${project(id)}/template`, { base_version: baseVersion, template }),
  getProject: (id: string) => request<ProjectState>("GET", project(id)),
  edit: (id: string, baseVersion: number, ops: Op[]) =>
    request<ProjectState>("POST", `${project(id)}/ops`, { base_version: baseVersion, ops }),
  undo: (id: string) => request<ProjectState>("POST", `${project(id)}/undo`),
  redo: (id: string) => request<ProjectState>("POST", `${project(id)}/redo`),
  saveLayout: (id: string, version: number, layout: Layout) =>
    request<void>("PUT", `${project(id)}/versions/${version}/layout`, layout),
};
