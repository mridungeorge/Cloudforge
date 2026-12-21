"use client";

import { useEffect, useMemo, useState } from "react";
import { api, CLOUD_NAMES, type Cloud, type LibraryEntry, type Preview } from "@/lib/api";

interface Props {
  projectId: string;
  version: number;
  cloud: Cloud;
  onApply: (entry: string, baseVersion: number) => void;
  onClose: () => void;
}

const GROUPS: Record<string, string> = {
  availability: "Availability and scale",
  resilience: "Resilience patterns",
  data: "Data",
  recovery: "Recovery",
  security: "Security",
  operations: "Delivery and operations",
  cost: "Cost",
};

const money = (value: string | null) => (value === null ? "no prices" : `USD ${value}`);
const percent = (value: string | null) => (value === null ? "unknown" : `${value}%`);

export function Library({ projectId, version, cloud, onApply, onClose }: Props) {
  const [entries, setEntries] = useState<LibraryEntry[]>([]);
  const [chosen, setChosen] = useState<string>("");
  const [query, setQuery] = useState("");
  const [preview, setPreview] = useState<{ entry: string; result: Preview } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.library().then(setEntries, (e: Error) => setError(e.message));
  }, []);

  const shown = useMemo(() => {
    const words = query.toLowerCase();
    return entries.filter(
      (e) => !words || `${e.title} ${e.problem} ${e.group}`.toLowerCase().includes(words),
    );
  }, [entries, query]);
  const entry = entries.find((e) => e.id === chosen);
  // A preview describes one version of the design; it is void once that version moves on.
  const current =
    preview && preview.entry === chosen && preview.result.base_version === version
      ? preview.result
      : null;

  async function look(id: string) {
    setError("");
    try {
      setPreview({ entry: id, result: await api.previewEntry(projectId, id, cloud) });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section aria-label="Principles library" className="max-h-96 overflow-hidden border-b bg-white">
      <div className="flex items-center gap-2 border-b p-2">
        <input
          className="field flex-1"
          placeholder="Search principles"
          aria-label="Search principles"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && (
        <p role="alert" className="px-3 py-1 text-sm text-red-700">
          {error}
        </p>
      )}
      <div className="grid max-h-80 grid-cols-1 md:grid-cols-3">
        <nav aria-label="Entries" className="overflow-y-auto border-r p-2 text-sm">
          {Object.entries(GROUPS).map(([group, title]) => {
            const inGroup = shown.filter((e) => e.group === group);
            if (!inGroup.length) return null;
            return (
              <div key={group} className="mb-2">
                <h3 className="text-xs font-semibold text-slate-600 first-letter:uppercase">{title}</h3>
                <ul>
                  {inGroup.map((e) => (
                    <li key={e.id}>
                      <button
                        className={`w-full rounded px-1 text-left hover:bg-slate-100 ${
                          e.id === chosen ? "bg-blue-50 font-semibold" : ""
                        }`}
                        aria-current={e.id === chosen}
                        onClick={() => setChosen(e.id)}
                      >
                        {e.title}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </nav>
        <article className="overflow-y-auto p-3 text-sm md:col-span-2" data-testid="entry">
          {!entry && <p className="text-slate-500">Choose a principle to read it.</p>}
          {entry && (
            <>
              <h2 className="text-base font-semibold">{entry.title}</h2>
              <p className="mt-1">{entry.problem}</p>
              <p className="mt-1">
                <span className="font-semibold">Not for:</span> {entry.avoid_when}
              </p>
              <p className="mt-1">
                <span className="font-semibold">Impact:</span> cost {entry.impact.cost},
                complexity {entry.impact.complexity}. {entry.impact.note}
              </p>
              {entry.in_practice && (
                <p className="mt-1">
                  <span className="font-semibold">In practice:</span> {entry.in_practice}
                </p>
              )}
              <p className="mt-1">
                <span className="font-semibold">On {CLOUD_NAMES[cloud]}:</span>{" "}
                {entry.clouds[cloud]}
              </p>
              <p className="mt-1 text-xs">
                Sources:{" "}
                {entry.links.map((link, i) => (
                  <span key={link.url}>
                    {i > 0 && " · "}
                    <a className="underline" href={link.url} target="_blank" rel="noreferrer">
                      {link.title}
                    </a>
                  </span>
                ))}
              </p>
              <div className="mt-2 flex gap-2">
                <button className="btn" onClick={() => look(entry.id)}>
                  Preview on this design
                </button>
                <button
                  className="btn-primary"
                  disabled={!current}
                  onClick={() => onApply(entry.id, current!.base_version)}
                >
                  Apply
                </button>
              </div>
              {current && (
                <div className="mt-2" data-testid="entry-preview">
                  <ul className="list-disc pl-5">
                    {current.changes.map((c) => (
                      <li key={c}>{c}</li>
                    ))}
                  </ul>
                  <p className="mt-1">
                    A month: {money(current.before.monthly_usd)} →{" "}
                    {money(current.after.monthly_usd)}; availability{" "}
                    {percent(current.before.availability_pct)} →{" "}
                    {percent(current.after.availability_pct)}
                  </p>
                  {current.not_covered.length > 0 && (
                    <ul className="mt-1 list-disc pl-5 text-slate-600">
                      {current.not_covered.map((n) => (
                        <li key={n}>{n}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </>
          )}
        </article>
      </div>
    </section>
  );
}
