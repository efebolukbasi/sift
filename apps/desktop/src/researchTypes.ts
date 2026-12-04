import type { Draft } from "./data";
export const sensorStarter = {
  name: "Recover a noisy sensor signal",
  question:
    "Which smoothing method best recovers the clean sensor signal on held-out timestamps?",
} as const;
export const marketProject: Draft = {
  id: "3f4b03f2-52c3-45de-8b03-3ce5ea020077",
  name: "Prediction market strategies",
  question:
    "Which systematic strategies would have produced positive risk-adjusted returns on resolved prediction markets, after realistic fees, spreads, and slippage?",
};
export const roleNames = {
  pi: "Lead",
  discovery: "Data researcher",
  literature: "Literature researcher",
  branch: "Branch agent",
  critic: "Critic",
  replicator: "Replicator",
  synthesizer: "Synthesizer",
};
export type Role = keyof typeof roleNames;
export const modelNames = ["gpt-5.4", "gpt-5.4-mini"] as const;
export const defaultModels: Record<Role, string> = {
  pi: modelNames[0],
  discovery: modelNames[1],
  literature: modelNames[1],
  branch: modelNames[1],
  critic: modelNames[0],
  replicator: modelNames[1],
  synthesizer: modelNames[1],
};
export const modelGroups = {
  lead: "Lead",
  workers: "Workers",
  critic: "Critic",
};
export type ModelGroup = keyof typeof modelGroups;
export type ModelSelection = {
  model: string;
  overrides: Partial<Record<ModelGroup, string>>;
};
export function effectiveModels({
  model,
  overrides,
}: ModelSelection): Record<Role, string> {
  const worker = overrides.workers || model;
  return {
    pi: overrides.lead || model,
    critic: overrides.critic || model,
    branch: worker,
    discovery: worker,
    literature: worker,
    replicator: worker,
    synthesizer: worker,
  };
}
export type ResearchNode = {
  id: string;
  role: string;
  label: string;
  state: string;
  deps: string[];
  branch: string;
  detail: string;
  notebook: string | null;
  budget: number;
  verdict?: string;
  interpretation?: "diagnostic" | "primary";
  hypothesis?: string;
  reviewed_node?: string;
  parent?: string;
  progress?: string;
  findings?: string[];
  sources?: string[];
  approval?: {
    id?: string;
    kind: string;
    description: string;
    requests: { url: string; query?: string }[];
  };
};
export type Evidence = {
  id: string;
  node: string;
  metric: string;
  value: number | null;
  phase: string;
  cell: string;
  notebook: string;
  run: string;
  code_hash: string;
  data_hash: string;
  at?: string;
  seed: number;
};
export type TraceEntry = {
  seq: number;
  node: string;
  at: string;
  kind: string;
  detail: unknown;
};
export function activitySummary(e: TraceEntry) {
  const text =
    typeof e.detail === "string" ? e.detail : JSON.stringify(e.detail ?? "");
  if (!/^\s*[\[{]/.test(text)) return text;
  let data: Record<string, unknown> = {};
  try {
    data = JSON.parse(text);
  } catch {
    /* A snapshot can shorten the raw detail. */
  }
  const field = (key: string) => {
    const raw = data?.[key];
    if (typeof raw === "string") return raw.slice(0, 80);
    const match = new RegExp('"' + key + '"\\s*:\\s*"([^"]{1,80})"').exec(text);
    return match?.[1] ?? "";
  };
  const model = field("model"),
    tool = field("tool") || field("name");
  if (e.kind === "request")
    return model
      ? "Requested a response from " + model + "."
      : "Requested a model response.";
  if (e.kind === "provider_response")
    return tool
      ? "Received a call to " + tool + "."
      : "Received a response from the model.";
  if (e.kind === "tool" || e.kind === "tool_call")
    return tool ? "Called " + tool + "." : "An agent called a research tool.";
  return (
    field("summary") ||
    field("message") ||
    field("reason") ||
    "Recorded " + displayName(e.kind).toLowerCase() + "."
  );
}
export type CallRecord = {
  node: string;
  model: string;
  input_tokens: number | null;
  cached_tokens: number | null;
  output_tokens: number | null;
  streamed_chars?: number;
  cost: number;
  maximum: number;
  status: string;
};
export type ResearchSource = {
  id: string;
  kind: string;
  title: string;
  url?: string;
  fetch_url?: string;
  publisher?: string;
  license?: string;
  description?: string;
  path?: string;
  filename?: string;
  sha256?: string;
  retrieved_at?: string;
  bytes?: number;
  mime?: string;
  citation?: string;
  quality?: unknown;
  status?: string;
  reason?: string;
  origin?: string;
};
export type Research = {
  thread?: { role: "lead" | "user"; text: string; at: string }[];
  sources?: ResearchSource[];
  id: string;
  state: string;
  run_cap: number;
  project_cap: number;
  spent: number;
  reserved: number;
  unconfirmed?: number;
  project_spent: number;
  nodes: ResearchNode[];
  ledger: Evidence[];
  trace: TraceEntry[];
  memory: { node: string; kind: string; text: string }[];
  report: string;
  calls: CallRecord[];
  roles: Record<Role, string>;
  model_selection?: ModelSelection | null;
  conclusion?: {
    verdict: "Supported" | "Weak" | "Inconclusive" | "Contradicted";
    reason: string;
    evidence: string[];
  } | null;
};
export type ResearchControl =
  | "pause"
  | "resume"
  | "stop"
  | "redirect"
  | "approve"
  | "decline";
export type RunSetup = {
  model_selection?: ModelSelection;
  action: "start" | "resume";
  project_cap: number;
  run_cap: number;
  roles: Record<Role, string>;
  sample: boolean;
};
export type PaperQuote = {
  id: string;
  market: string;
  title: string;
  bid: number | null;
  ask: number | null;
  bid_size: number;
  ask_size: number;
  min_quantity: number;
  observed_at: string;
  expires_at: string;
  used: boolean;
};
export type PaperAccount = {
  enabled: boolean;
  cash: number;
  positions: { market: string; quantity: number }[];
  quote: PaperQuote | null;
  fills: {
    id: string;
    market: string;
    side: "buy" | "sell";
    quantity: number;
    price: number;
    fee: number;
    at: string;
  }[];
};
export const displayName = (v: string) =>
  v.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
export const labelRole = (role: string) =>
  ({ discovery: "Data researcher", literature: "Literature researcher" })[
    role
  ] ??
  roleNames[role as Role] ??
  displayName(role);
export const money = (value: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits:
      value > 0 && value < 0.00001 ? 9 : value > 0 && value < 0.1 ? 5 : 2,
  }).format(value);
const providerCurrency = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 9,
});
export const exactMoney = (value: number) => providerCurrency.format(value);
export const taskProblem = (node: ResearchNode) =>
  [
    "blocked",
    "budget_limited",
    "budget_blocked",
    "rejected",
    "failed",
    "error",
  ].includes(node.state)
    ? node.detail || node.progress || node.findings?.at(-1)
    : undefined;
export const displayTime = (value: string) =>
  new Date(value).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
export const terminal = (s: string) =>
  [
    "completed",
    "complete",
    "succeeded",
    "pruned",
    "cancelled",
    "canceled",
    "killed",
    "stopped",
    "failed",
    "skipped",
    "rejected",
    "error",
    "done",
  ].includes(s);
export function tone(
  s: string,
): "success" | "warning" | "running" | "error" | "idle" {
  if (["complete", "completed", "succeeded", "done"].includes(s))
    return "success";
  if (["running", "streaming", "working"].includes(s)) return "running";
  if (
    [
      "paused",
      "approval",
      "needs_approval",
      "awaiting_approval",
      "waiting_approval",
      "interrupted",
      "budget_limited",
      "budget_blocked",
      "blocked",
    ].includes(s)
  )
    return "warning";
  return ["failed", "error"].includes(s) ? "error" : "idle";
}
