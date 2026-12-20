"use client";

import { useEffect, useState } from "react";
import type {
  AiEntry,
  AiPattern,
  AiPreview,
  AiPriority,
  AiProfile,
  AiState,
  Lens,
  Lesson,
} from "@/lib/ai";
import { aiApi, money } from "@/lib/ai";

type Run = (task: () => Promise<AiState | void>) => void;

function PreviewBox({ preview, onApply }: { preview: AiPreview; onApply: () => void }) {
  return (
    <div className="rounded border bg-white p-2" role="status">
      {preview.changes.length > 0 ? (
        <ul className="list-disc pl-4">
          {preview.changes.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
      ) : (
        <p>No setting changes.</p>
      )}
      {preview.not_covered.map((n) => (
        <p key={n} className="text-xs text-slate-500">
          {n}
        </p>
      ))}
      <p className="text-xs">
        Cost {money(preview.before.monthly_usd)} → {money(preview.after.monthly_usd)}; high findings{" "}
        {preview.before.high} → {preview.after.high}.
      </p>
      {preview.blockers.length > 0 && (
        <p className="text-xs text-red-700">Blocks export: {preview.blockers.join("; ")}</p>
      )}
      <button type="button" className="btn-primary mt-1" onClick={onApply}>
        Apply as one version
      </button>
    </div>
  );
}

export function AiGuide({ state, lens, run }: { state: AiState; lens: Lens; run: Run }) {
  const [patterns, setPatterns] = useState<AiPattern[]>([]);
  const [profiles, setProfiles] = useState<AiProfile[]>([]);
  const [entries, setEntries] = useState<AiEntry[]>([]);
  const [credits, setCredits] = useState<{ title: string; url: string }[]>([]);
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [ranking, setRanking] = useState<AiPriority[]>(state.ir.requirements.priorities ?? []);
  const [preview, setPreview] = useState<{ key: string; value: AiPreview } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    aiApi.patterns().then(setPatterns, () => {});
    aiApi.profiles().then(setProfiles, () => {});
    aiApi.library().then((l) => {
      setEntries(l.entries);
      setCredits(l.credits);
    }, () => {});
  }, []);
  useEffect(() => {
    aiApi.learningPath(state.id, lens).then((p) => setLessons(p.lessons), () => {});
  }, [state.id, state.version, lens]);

  const show = (key: string, made: Promise<AiPreview>) => {
    setError("");
    made.then((value) => setPreview({ key, value }), (e: Error) => setError(e.message));
  };
  const apply = (task: () => Promise<AiState>) => {
    setPreview(null);
    run(task);
  };
  const toggle = (id: AiPriority) =>
    setRanking((r) => (r.includes(id) ? r.filter((p) => p !== id) : r.length < 3 ? [...r, id] : r));

  return (
    <>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <section aria-labelledby="ai-patterns" className="space-y-2">
        <h2 id="ai-patterns" className="font-semibold">Reference patterns</h2>
        {patterns.map((p) => (
          <details key={p.id} className="rounded border bg-white p-2">
            <summary className="cursor-pointer">{p.title}</summary>
            <p>{p.summary}</p>
            <p className="text-xs">Use when: {p.use_when}</p>
            <p className="text-xs">Avoid when: {p.avoid_when}</p>
            {p.reference && (
              <p className="text-xs">
                Design reference:{" "}
                <a className="underline" href={p.reference.url} target="_blank" rel="noreferrer">
                  {p.reference.title}
                </a>{" "}
                ({p.reference.licence}); ideas only, no code.
              </p>
            )}
            <button
              type="button"
              className="btn mt-1"
              onClick={() => apply(() => aiApi.applyPattern(state.id, state.version, p.id))}
            >
              Add to the design
            </button>
          </details>
        ))}
      </section>

      <section aria-labelledby="ai-priorities" className="space-y-2">
        <h2 id="ai-priorities" className="font-semibold">Priorities (up to three, in order)</h2>
        <fieldset className="space-y-1">
          <legend className="sr-only">Priorities</legend>
          {profiles.map((p) => (
            <label key={p.id} className="flex items-start gap-2">
              <input type="checkbox" checked={ranking.includes(p.id)} onChange={() => toggle(p.id)} />
              <span>
                {ranking.includes(p.id) && `${ranking.indexOf(p.id) + 1}. `}
                {p.title}: <span className="text-slate-600">{p.optimises_for}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <button
          type="button"
          className="btn"
          onClick={() => show("ranking", aiApi.previewPriorities(state.id, ranking, lens))}
        >
          Preview
        </button>
        {preview?.key === "ranking" && (
          <PreviewBox
            preview={preview.value}
            onApply={() => apply(() => aiApi.applyPriorities(state.id, ranking, preview.value.base_version))}
          />
        )}
      </section>

      <section aria-labelledby="ai-library" className="space-y-2">
        <h2 id="ai-library" className="font-semibold">Principles library</h2>
        {entries.map((e) => (
          <details key={e.id} className="rounded border bg-white p-2">
            <summary className="cursor-pointer">{e.title}</summary>
            <p>{e.problem}</p>
            <p className="text-xs">Avoid when: {e.avoid_when}</p>
            <p className="text-xs">
              Cost {e.impact.cost}, complexity {e.impact.complexity}. {e.impact.note}
            </p>
            {e.in_practice && <p className="text-xs">{e.in_practice}</p>}
            <p className="text-xs">
              {e.links.map((l) => (
                <a key={l.url} className="mr-2 underline" href={l.url} target="_blank" rel="noreferrer">
                  {l.title}
                </a>
              ))}
            </p>
            <button
              type="button"
              className="btn mt-1"
              onClick={() => show(e.id, aiApi.previewEntry(state.id, e.id, lens))}
            >
              Preview
            </button>
            {preview?.key === e.id && (
              <PreviewBox
                preview={preview.value}
                onApply={() => apply(() => aiApi.applyEntry(state.id, e.id, preview.value.base_version))}
              />
            )}
          </details>
        ))}
      </section>

      <section aria-labelledby="ai-lessons" className="space-y-2">
        <h2 id="ai-lessons" className="font-semibold">Learning path</h2>
        {lessons.length === 0 && <p className="text-slate-500">Add components to see their lessons.</p>}
        <ol className="list-decimal space-y-1 pl-5">
          {lessons.map((l) => (
            <li key={l.id}>
              <a className="underline" href={l.url} target="_blank" rel="noreferrer">
                {l.id} {l.title}
              </a>{" "}
              <span className="text-xs text-slate-500">({l.why.join("; ")})</span>
            </li>
          ))}
        </ol>
        <p className="text-xs text-slate-500">
          Credits:{" "}
          {credits.map((c) => (
            <a key={c.url} className="mr-2 underline" href={c.url} target="_blank" rel="noreferrer">
              {c.title}
            </a>
          ))}
        </p>
      </section>
    </>
  );
}
