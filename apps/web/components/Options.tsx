"use client";

import { useEffect, useState } from "react";
import type { DesignFigures, DesignOptions, Op } from "@/lib/api";
import { readableChange } from "@/lib/labels";

/** The design as it is beside the same design taken in other directions. */
export function Options({ title, load, onOps, onClose }: {
  title: string;
  /** Works the options out. Keep it stable (useCallback): a new one asks again. */
  load: () => Promise<DesignOptions>;
  onOps: (ops: Op[]) => void;
  onClose: () => void;
}) {
  const [found, setFound] = useState<DesignOptions | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setError("");
    load().then(
      (next) => current && setFound(next),
      (e: Error) => current && setError(e.message),
    );
    return () => {
      current = false;
    };
  }, [load]);

  const columns = found
    ? [
        { id: "now", title: "Your design now", aim: "As it is on the diagram", figures: found.now, changes: [] as string[], not_covered: [] as string[], ops: [] as Op[] },
        ...found.options,
      ]
    : [];
  const cost = (f: DesignFigures) =>
    f.monthly === null ? "no price yet" : `${found!.currency} ${f.monthly}${f.complete ? "" : " (incomplete)"}`;
  const budget = found?.budget ? Number(found.budget) : null;
  const target = found?.availability_target_pct ?? null;
  const row = "border-t align-top";

  return (
    <section aria-label="Design options" className="max-h-[60vh] overflow-auto border-b bg-white px-3 py-2 text-sm">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">{title}</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {!found && !error && <p role="status" className="py-2 text-slate-600">Working out each option…</p>}
      {found?.note && <p className="text-xs text-slate-600">{found.note}</p>}
      {found && (
        // Wider than a phone, so it scrolls inside its own box; the names of the rows stay in view.
        <div role="region" aria-label="Options table" tabIndex={0} className="overflow-x-auto">
        <table className="mt-2 w-full min-w-[56rem] table-fixed">
          <thead>
            <tr className="align-top text-left">
              <th className="sticky left-0 w-32 bg-white"><span className="sr-only">Measure</span></th>
              {columns.map((c) => (
                <th key={c.id} scope="col" className="pr-3 pb-2 font-medium">
                  {c.title}
                  <span className="block text-xs font-normal text-slate-600">{c.aim}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr className={row}>
              <th scope="row" className="sticky left-0 bg-white py-1 pr-2 text-left font-normal text-slate-600">Cost a month</th>
              {columns.map((c) => (
                <td key={c.id} className="py-1 pr-3 tabular-nums">
                  {cost(c.figures)}
                  {budget !== null && c.figures.monthly !== null && Number(c.figures.monthly) > budget && (
                    <span className="block text-xs text-red-700">Over the {found.currency} {budget} budget</span>
                  )}
                </td>
              ))}
            </tr>
            <tr className={row}>
              <th scope="row" className="sticky left-0 bg-white py-1 pr-2 text-left font-normal text-slate-600">Availability</th>
              {columns.map((c) => (
                <td key={c.id} className="py-1 pr-3 tabular-nums">
                  {c.figures.availability_pct === null ? "unknown" : `${c.figures.availability_pct}%`}
                  {target !== null && c.figures.availability_pct !== null && Number(c.figures.availability_pct) < target && (
                    <span className="block text-xs text-red-700">Below the {target}% target</span>
                  )}
                </td>
              ))}
            </tr>
            <tr className={row}>
              <th scope="row" className="sticky left-0 bg-white py-1 pr-2 text-left font-normal text-slate-600">Findings</th>
              {columns.map((c) => (
                <td key={c.id} className="py-1 pr-3">
                  {c.figures.high} high, {c.figures.medium} medium, {c.figures.low} low
                </td>
              ))}
            </tr>
            <tr className={row}>
              <th scope="row" className="sticky left-0 bg-white py-1 pr-2 text-left font-normal text-slate-600">What changes</th>
              {columns.map((c) => (
                <td key={c.id} className="py-1 pr-3 text-xs">
                  {c.id === "now" ? "" : c.changes.length === 0 ? "Nothing: your design already does this." : (
                    <ul className="list-disc pl-4">
                      {c.changes.map((change) => (
                        <li key={change}>{readableChange(change)}</li>
                      ))}
                    </ul>
                  )}
                  {c.not_covered.length > 0 && (
                    <p className="mt-1 text-slate-600">Left to you: {c.not_covered.join(" ")}</p>
                  )}
                </td>
              ))}
            </tr>
            <tr className={row}>
              <th scope="row" className="sticky left-0 bg-white"><span className="sr-only">Choose</span></th>
              {columns.map((c) => (
                <td key={c.id} className="py-2 pr-3">
                  {c.changes.length > 0 && (
                    <button type="button" className="btn" aria-label={`Use: ${c.title}`} onClick={() => onOps(c.ops)}>
                      Use this one
                    </button>
                  )}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
        </div>
      )}
    </section>
  );
}
