// The streamed chat protocol (see apps/api/cloudforge/agent/api.py).
import { ApiError } from "./api";

export type ChatEvent =
  | { type: "text"; delta: string }
  | { type: "reset" }
  | { type: "tool"; name: string; ok: boolean }
  | {
      type: "done";
      version_before: number;
      version_after: number;
      changes: string[];
      cost_usd: string;
      stopped: string | null;
      fallback: boolean;
    }
  | { type: "error"; message: string };

export interface ChatMessage {
  author: "user" | "assistant";
  text: string;
}

/** Split a server-sent event buffer into whole events and the unfinished rest. */
export function parseEvents(buffer: string): { events: ChatEvent[]; rest: string } {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events = blocks
    .filter((block) => block.startsWith("data: "))
    .map((block) => JSON.parse(block.slice(6)) as ChatEvent);
  return { events, rest };
}

export interface ChatStatus {
  available: boolean;
  reason: string | null;
  /** Who receives what people type; shown beside every box that sends it. */
  notice: string | null;
}

export async function chatStatus(): Promise<ChatStatus> {
  return (await fetch("/api/v1/chat/status", { cache: "no-store" })).json();
}

export async function chatHistory(projectId: string): Promise<ChatMessage[]> {
  const response = await fetch(`/api/v1/projects/${encodeURIComponent(projectId)}/chat`, {
    cache: "no-store",
  });
  return response.ok ? response.json() : [];
}

export async function sendMessage(
  projectId: string,
  message: string,
  onEvent: (event: ChatEvent) => void,
  domain: "cloud" | "ai" = "cloud",
): Promise<void> {
  const base = domain === "ai" ? "/api/v1/ai/projects" : "/api/v1/projects";
  const response = await fetch(`${base}/${encodeURIComponent(projectId)}/chat`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ message }),
  });
  if (!response.ok || !response.body) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new ApiError(
      response.status,
      typeof detail === "string" ? detail : `request failed (${response.status})`,
    );
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    const parsed = parseEvents(buffer + value);
    buffer = parsed.rest;
    parsed.events.forEach(onEvent);
  }
}
