"use client";

import { useEffect, useState } from "react";
import {
  api,
  type Critique,
  type DeepReview,
  type Extraction,
  type Op,
} from "@/lib/api";
import { chatStatus } from "@/lib/chat";

interface Props {
  projectId: string;
  version: number;
  onApply: (ops: Op[], baseVersion: number) => void;
  onClose: () => void;
}

type Tab = "brief" | "critique" | "review";

const LABELS: Record<string, string> = {
  workload_type: "Workload",
  users_peak_concurrent: "Peak concurrent users",
  requests_per_second_peak: "Peak requests per second",
  data_size_gb: "Data size (GB)",
  availability_target_pct: "Availability target (%)",
  rto_minutes: "RTO (minutes)",
  rpo_minutes: "RPO (minutes)",
  data_classification: "Data classification",
  data_residency: "Data residency",
  budget_monthly_usd: "Monthly budget (USD)",
  team_ops_maturity: "Team operations maturity",
};

/** The fixed-workflow model tasks: read a brief, critique the design, write a deep review.
 * None of them changes the design; a proposal is applied only when the user accepts it. */
export function Assistant({ projectId, version, onApply, onClose }: Props) {
  const [tab, setTab] = useState<Tab>("brief");
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [extraction, setExtraction] = useState<Extraction | null>(null);
  const [accepted, setAccepted] = useState<Record<string, boolean>>({});
  const [critique, setCritique] = useState<Critique | null>(null);
  const [review, setReview] = useState<DeepReview | null>(null);

  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    chatStatus().then((s) => setNotice(s.notice), () => {});
  }, []);

  async function go<T>(work: () => Promise<T>, done: (value: T) => void) {
    setBusy(true);
    setError("");
    try {
      done(await work());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const fresh = (found: { version: number } | null) => found && found.version === version;

  return (
    <section aria-label="Assistant tools" className="max-h-[28rem] overflow-hidden border-b bg-white">
      <div className="flex items-center gap-2 border-b p-2" role="tablist">
        {(
          [
            ["brief", "Read a brief"],
            ["critique", "Critique"],
            ["review", "Deep review"],
          ] as [Tab, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            className={`btn ${tab === key ? "bg-blue-50 font-semibold" : ""}`}
            onClick={() => setTab(key)}
          >
            {label}
          </button>
        ))}
        <span className="flex-1" />
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && (
        <p role="alert" className="px-3 py-1 text-sm text-red-700">
          {error}
        </p>
      )}
      <div className="max-h-96 overflow-y-auto p-3 text-sm" aria-busy={busy}>
        {notice && (
          <p id="assistant-notice" className="mb-2 text-xs text-slate-600">
            {notice}
          </p>
        )}
        {tab === "brief" && (
          <>
            <label htmlFor="brief" className="font-semibold">
              Paste a brief, RFP or notes
            </label>
            <textarea
              id="brief"
              aria-describedby={notice ? "assistant-notice" : undefined}
              className="field mt-1 h-28 w-full"
              value={brief}
              maxLength={200000}
              onChange={(e) => setBrief(e.target.value)}
            />
            <label htmlFor="brief-file" className="mt-1 block text-xs text-slate-600">
              Or upload a text file (.txt, .md or .csv; save a PDF or Word file as text first)
            </label>
            <input
              id="brief-file"
              type="file"
              accept=".txt,.md,.markdown,.csv,text/plain,text/markdown,text/csv"
              className="text-xs"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (!file) return;
                const text = await file.text();
                setBrief(text.slice(0, 200000));
              }}
            />
            <button
              className="btn mt-1"
              disabled={busy || !brief.trim()}
              onClick={() =>
                go(
                  () => api.extractRequirements(projectId, brief),
                  (found) => {
                    setExtraction(found);
                    setAccepted(Object.fromEntries(Object.keys(found.patch).map((k) => [k, true])));
                  },
                )
              }
            >
              {busy ? "Reading…" : "Find requirements"}
            </button>
            {extraction && (
              <div className="mt-2">
                {Object.keys(extraction.patch).length === 0 && (
                  <p>No requirements could be backed by a sentence from the brief.</p>
                )}
                <ul>
                  {Object.entries(extraction.patch).map(([field, value]) => (
                    <li key={field} className="mb-1">
                      <label className="flex items-start gap-2">
                        <input
                          type="checkbox"
                          checked={accepted[field] ?? false}
                          onChange={(e) => setAccepted({ ...accepted, [field]: e.target.checked })}
                        />
                        <span>
                          <span className="font-semibold">{LABELS[field] ?? field}:</span>{" "}
                          {String(value)}
                          <q className="block text-xs text-slate-600">{extraction.evidence[field]}</q>
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
                {extraction.conflicts.map((c) => (
                  <p key={c} className="text-amber-800">
                    Conflict: {c}
                  </p>
                ))}
                {extraction.rejected.length > 0 && (
                  <p className="text-slate-600">
                    Left out because the brief did not support them:{" "}
                    {extraction.rejected.map((f) => LABELS[f] ?? f).join(", ")}
                  </p>
                )}
                {extraction.unplaced.length > 0 && (
                  <p className="text-slate-600">Also mentioned: {extraction.unplaced.join("; ")}</p>
                )}
                <button
                  className="btn mt-1"
                  disabled={!fresh(extraction) || !Object.values(accepted).some(Boolean)}
                  onClick={() => {
                    const patch = Object.fromEntries(
                      Object.entries(extraction.patch).filter(([k]) => accepted[k]),
                    );
                    onApply([{ op: "set_requirements", patch }], extraction.version);
                  }}
                >
                  Apply the ticked requirements
                </button>
                {!fresh(extraction) && (
                  <p className="text-slate-600">The design changed; read the brief again.</p>
                )}
              </div>
            )}
          </>
        )}
        {tab === "critique" && (
          <>
            <p>
              An independent review by a second model, looking for problems the rules cannot see.
              It cannot change the design.
            </p>
            <button
              className="btn mt-1"
              disabled={busy}
              onClick={() => go(() => api.critique(projectId), setCritique)}
            >
              {busy ? "Reviewing…" : "Critique this version"}
            </button>
            {fresh(critique) && critique && (
              <ul className="mt-2">
                {critique.findings.length === 0 && <li>No further findings.</li>}
                {critique.findings.map((f) => (
                  <li key={f.title} className="mb-2">
                    <span className="font-semibold">
                      {f.severity} · {f.lens}: {f.title}
                    </span>
                    <span className="block">{f.detail}</span>
                    {f.node_ids.length > 0 && (
                      <span className="block text-xs text-slate-600">
                        Concerns: {f.node_ids.join(", ")}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        {tab === "review" && (
          <>
            <p>
              A longer written review on request, using the engines and the principles library.
              It takes a minute or two and uses more of the project&apos;s model budget.
            </p>
            <button
              className="btn mt-1"
              disabled={busy}
              onClick={() => go(() => api.deepReview(projectId), setReview)}
            >
              {busy ? "Writing…" : "Write a deep review"}
            </button>
            {review && (
              <div className="mt-2">
                {review.version !== version && (
                  <p className="text-slate-600">This review is of version {review.version}.</p>
                )}
                {review.unsupported.length > 0 && (
                  <p role="alert" className="text-amber-800">
                    These figures were not found in any engine result; do not rely on them:{" "}
                    {review.unsupported.join(", ")}
                  </p>
                )}
                {review.stopped && (
                  <p className="text-amber-800">The review stopped early ({review.stopped}).</p>
                )}
                <pre className="whitespace-pre-wrap font-sans">{review.text}</pre>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
