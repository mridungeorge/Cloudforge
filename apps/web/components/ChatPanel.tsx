"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { chatHistory, chatStatus, sendMessage, type ChatMessage } from "@/lib/chat";

interface Turn {
  changes: string[];
  versionAfter: number;
  cost: string;
  fallback: boolean;
}

export function ChatPanel({
  projectId,
  version,
  onChanged,
  onReject,
  domain = "cloud",
  questions = [],
}: {
  projectId: string;
  version: number;
  onChanged: () => void;
  onReject: () => void;
  domain?: "cloud" | "ai";
  /** One-tap questions about the design on screen. */
  questions?: string[];
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [reply, setReply] = useState<string | null>(null);
  const [activity, setActivity] = useState("");
  const [turn, setTurn] = useState<Turn | null>(null);
  const [unavailable, setUnavailable] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState("");
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    chatStatus().then(
      (s) => {
        setUnavailable(s.available ? null : s.reason);
        setNotice(s.notice);
      },
      () => setUnavailable("Chat is unavailable: the API cannot be reached."),
    );
    chatHistory(projectId).then(setMessages, () => {});
  }, [projectId]);

  useEffect(() => {
    // Braces matter: newer browsers return a promise here, which React would treat as cleanup.
    end.current?.scrollIntoView({ block: "nearest" });
  }, [messages, reply]);

  const ask = async (question: string) => {
    const message = question.trim();
    if (!message || reply !== null) return;
    setDraft("");
    setError("");
    setTurn(null);
    setMessages((m) => [...m, { author: "user", text: message }]);
    let text = "";
    let finished = false;
    setReply("");
    try {
      await sendMessage(projectId, message, (e) => {
        if (e.type === "text") setReply((text += e.delta));
        else if (e.type === "reset") setReply((text = ""));
        else if (e.type === "tool") setActivity(e.name.replace(/_/g, " "));
        else if (e.type === "error") setError(e.message);
        else {
          finished = true;
          setTurn({
            changes: e.changes,
            versionAfter: e.version_after,
            cost: e.cost_usd,
            fallback: e.fallback,
          });
          if (e.version_after !== e.version_before) onChanged();
        }
      }, domain);
    } catch (e) {
      setError((e as Error).message);
      setDraft(message);
    }
    // The server stores a change before it sends "done", so a stream that broke early may still
    // have changed the design: reload it rather than leave the old one on screen.
    if (!finished) onChanged();
    if (text) setMessages((m) => [...m, { author: "assistant", text }]);
    setReply(null);
    setActivity("");
  };

  const send = (event: FormEvent) => {
    event.preventDefault();
    void ask(draft);
  };

  return (
    <section aria-label="Architect chat" className="flex w-80 shrink-0 flex-col border-r bg-white max-md:w-full max-md:border-r-0">
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-sm" aria-live="polite">
        {messages.length === 0 && reply === null && (
          <p className="text-slate-500">Describe what you need and the architect will ask.</p>
        )}
        {messages.map((m, i) => (
          <p
            key={i}
            className={`whitespace-pre-wrap rounded p-2 ${m.author === "user" ? "bg-slate-100" : ""}`}
          >
            <span className="sr-only">{m.author === "user" ? "You: " : "Architect: "}</span>
            {m.text}
          </p>
        ))}
        {reply !== null && <p className="whitespace-pre-wrap p-2">{reply || "Thinking…"}</p>}
        {activity && (
          // Keyed by the step, so each real tool call the stream reports fades in as it starts.
          <p key={activity} className="fade-in text-xs text-slate-500" data-testid="chat-activity">
            Running {activity}…
          </p>
        )}
        {turn && turn.changes.length > 0 && (
          <div className="rounded border p-2" data-testid="turn-changes">
            <h3 className="font-semibold">Changed in this reply</h3>
            <ul className="list-disc pl-4 text-xs">
              {turn.changes.map((c) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
            <button
              className="btn mt-2"
              disabled={turn.versionAfter !== version}
              onClick={() => {
                onReject();
                setTurn(null);
              }}
            >
              Reject these changes
            </button>
          </div>
        )}
        {turn && (
          <p className="text-xs text-slate-500">
            Model cost USD {turn.cost}
            {turn.fallback ? " · answered by the fallback model" : ""}
          </p>
        )}
        {error && (
          <p role="alert" className="rounded bg-red-50 p-2 text-red-800">
            {error}
          </p>
        )}
        <div ref={end} />
      </div>
      {unavailable ? (
        <p role="status" className="border-t p-3 text-sm text-slate-600">
          {unavailable}
        </p>
      ) : (
        <form onSubmit={send} className="border-t p-2">
          {questions.length > 0 && reply === null && (
            <div className="mb-2 flex flex-wrap gap-1" role="group" aria-label="Questions to ask">
              {questions.map((question) => (
                <button key={question} type="button" className="btn text-xs" onClick={() => void ask(question)}>
                  {question}
                </button>
              ))}
            </div>
          )}
          <label htmlFor="chat-input" className="sr-only">
            Message the architect
          </label>
          <textarea
            id="chat-input"
            aria-describedby={notice ? "chat-notice" : undefined}
            className="field h-20 resize-none"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) send(e);
            }}
          />
          <button className="btn-primary mt-1" disabled={reply !== null || !draft.trim()}>
            Send
          </button>
          {notice && (
            <p id="chat-notice" className="mt-2 text-xs text-slate-600">
              {notice}
            </p>
          )}
        </form>
      )}
    </section>
  );
}
