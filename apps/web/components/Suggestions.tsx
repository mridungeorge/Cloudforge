"use client";

import { useEffect, useState } from "react";
import { api, CLOUD_NAMES, type Cloud, type DesignFigures, type Op, type Suggestion, type SuggestionList } from "@/lib/api";
import type { CloudForgeIR } from "@/lib/ir";
import { compareFigures } from "@/lib/suggestions";

const FIRST_IDEAS = 3;

export function Points({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <h4 className="text-xs font-medium">{title}</h4>
      <ul className="list-disc pl-4 text-xs text-slate-600">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

export function Measured({ now, item, currency, onApply }: {
  now: DesignFigures;
  item: Suggestion;
  currency: string | null;
  onApply: () => void;
}) {
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-slate-300 p-3">
      <h3 className="font-medium">{item.title}</h3>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs tabular-nums">
        {compareFigures(now, item.after, currency).map((c) => (
          <li key={c.text} className={c.better === null ? "text-slate-600" : c.better ? "text-emerald-800" : "text-red-700"}>
            {c.text}
          </li>
        ))}
      </ul>
      <Points title={item.kind === "fix" ? "Why" : "What you gain"} items={item.benefits} />
      <Points title="What to weigh up" items={item.trade_offs} />
      <button type="button" className="btn mt-auto self-start" onClick={onApply} aria-label={`Apply: ${item.title}`}>
        Apply
      </button>
    </li>
  );
}

/** What would make this design better: measured changes first, then other services worth a look. */
export function Suggestions({ ir, cloud, onOps, onClose }: {
  ir: CloudForgeIR;
  cloud: Cloud;
  onOps: (ops: Op[]) => void;
  onClose: () => void;
}) {
  const [found, setFound] = useState<SuggestionList | null>(null);
  const [error, setError] = useState("");
  const [all, setAll] = useState(false);

  useEffect(() => {
    let current = true;
    setError("");
    api.suggestions(ir, cloud).then(
      (list) => current && setFound(list),
      (e: Error) => current && setError(e.message),
    );
    return () => {
      current = false;
    };
  }, [ir, cloud]);

  const ideas = found ? (all ? found.ideas : found.ideas.slice(0, FIRST_IDEAS)) : [];
  return (
    <section aria-label="Suggestions" className="max-h-[60vh] overflow-y-auto border-b bg-white px-3 py-2 text-sm">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Suggestions for this design on {CLOUD_NAMES[cloud]}</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {!found && !error && <p role="status" className="py-2 text-slate-600">Trying changes on a copy of your design…</p>}
      {found && (
        <>
          <p className="mb-2 text-xs text-slate-600">
            Each change was made on a copy of your design, then priced and checked. Undo takes an applied one back.
          </p>
          {found.suggestions.length === 0 ? (
            <p className="py-1 text-slate-600">No measured change to suggest for this design.</p>
          ) : (
            <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              {found.suggestions.map((s) => (
                <Measured key={s.id} now={found.now} item={s} currency={found.currency} onApply={() => onOps(s.ops)} />
              ))}
            </ul>
          )}
          {ideas.length > 0 && (
            <>
              <h3 className="mt-4 font-semibold">Other services worth a look</h3>
              <p className="mb-2 text-xs text-slate-600">
                Chosen from what your design contains. Each says whether the app can build it yet.
              </p>
              <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {ideas.map((idea) => (
                  <li key={idea.need} className="flex flex-col gap-2 rounded-lg border border-dashed border-slate-400 p-3">
                    <h4 className="font-medium">{idea.title}</h4>
                    <p className="text-xs text-slate-600">{idea.what}</p>
                    <Points title="What you gain" items={[idea.benefit]} />
                    <Points title="What to weigh up" items={[idea.trade_off]} />
                    <p className="text-xs">
                      {idea.services.map((s, i) => (
                        <span key={s.id}>
                          {i > 0 && ", "}
                          <a className="underline" href={s.url} target="_blank" rel="noreferrer" title={s.summary}>
                            {s.name}
                          </a>
                        </span>
                      ))}
                    </p>
                    <p className="text-xs text-slate-600">
                      {idea.supported ? "Built and exported by this app." : "No price or Terraform here yet."}
                    </p>
                    <button
                      type="button"
                      className="btn mt-auto self-start"
                      onClick={() => onOps(idea.ops)}
                      aria-label={`Add ${idea.services[0].name}`}
                    >
                      Add to the diagram
                    </button>
                  </li>
                ))}
              </ul>
              {found.ideas.length > FIRST_IDEAS && (
                <button type="button" className="btn mt-3" onClick={() => setAll(!all)}>
                  {all ? "Show fewer" : `Show ${found.ideas.length - FIRST_IDEAS} more`}
                </button>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
