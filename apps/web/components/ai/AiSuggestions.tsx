"use client";

import { useEffect, useState } from "react";
import type { Op } from "@/lib/api";
import { aiApi, LENS_NAMES, type AiIR, type AiSuggestionList, type Lens } from "@/lib/ai";
import { Measured, Points } from "../Suggestions";

/** What would make this AI design better: measured changes first, then practices worth a look. */
export function AiSuggestions({ ir, lens, onOps, onClose }: {
  ir: AiIR;
  lens: Lens;
  onOps: (ops: Op[]) => void;
  onClose: () => void;
}) {
  const [found, setFound] = useState<AiSuggestionList | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setError("");
    aiApi.suggestions(ir, lens).then(
      (list) => current && setFound(list),
      (e: Error) => current && setError(e.message),
    );
    return () => {
      current = false;
    };
  }, [ir, lens]);

  return (
    <section aria-label="Suggestions" className="max-h-[60vh] overflow-y-auto border-b bg-white px-3 py-2 text-sm">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Suggestions for this design on {LENS_NAMES[lens]}</h2>
        <button type="button" className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {!found && !error && <p role="status" className="py-2 text-slate-600">Trying changes on a copy of your design…</p>}
      {found && (
        <>
          <p className="mb-2 text-xs text-slate-600">
            Each change was made on a copy of your design, then priced and checked. Answer quality is not measured
            here: only your evals can show it.{found.note && ` ${found.note}`}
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
          {found.ideas.length > 0 && (
            <>
              <h3 className="mt-4 font-semibold">Practices worth a look</h3>
              <p className="mb-2 text-xs text-slate-600">Chosen from what your design contains. They have no figures here.</p>
              <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {found.ideas.map((idea) => (
                  <li key={idea.entry} className="flex flex-col gap-2 rounded-lg border border-dashed border-slate-400 p-3">
                    <h4 className="font-medium">{idea.title}</h4>
                    <Points title="The problem it solves" items={[idea.problem]} />
                    <Points title="How" items={idea.in_practice ? [idea.in_practice] : []} />
                    <Points title="What to weigh up" items={[idea.impact, `Skip it when: ${idea.avoid_when}`]} />
                    <p className="text-xs">
                      {idea.links.map((link, i) => (
                        <span key={link.url}>
                          {i > 0 && ", "}
                          <a className="underline" href={link.url} target="_blank" rel="noreferrer">
                            {link.title}
                          </a>
                        </span>
                      ))}
                    </p>
                    {idea.ops.length > 0 && (
                      <button
                        type="button"
                        className="btn mt-auto self-start"
                        onClick={() => onOps(idea.ops)}
                        aria-label={`Apply: ${idea.title}`}
                      >
                        Apply
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </section>
  );
}
