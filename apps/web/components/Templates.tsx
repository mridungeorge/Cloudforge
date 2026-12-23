"use client";

import { useEffect, useState } from "react";
import { api, type Template } from "@/lib/api";

type Choice = Pick<Template, "id" | "title" | "summary" | "use_when" | "parts">;

/** The reference patterns a design can start from. `selected` makes it a choice; without it, a click acts. */
export function Templates({
  onChoose,
  selected,
  blank = false,
  load = api.templates,
}: {
  onChoose: (id: string) => void;
  selected?: string;
  blank?: boolean;
  /** Where the patterns come from: cloud designs unless told otherwise. Must not change between renders. */
  load?: () => Promise<Choice[]>;
}) {
  const [templates, setTemplates] = useState<Choice[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    load().then(setTemplates, (e: Error) => setError(e.message));
  }, [load]);

  if (error) return <p role="alert" className="alert">{error}</p>;
  if (!templates) return <p role="status" className="text-sm text-slate-600">Loading templates…</p>;
  const choices: Choice[] = [
    ...(blank
      ? [{ id: "", title: "Blank design", summary: "Start empty, then describe it in chat or draw it.", use_when: "", parts: [] }]
      : []),
    ...templates,
  ];
  return (
    <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {choices.map((t) => (
        <li key={t.id} className="flex">
          <button
            type="button"
            aria-pressed={selected === undefined ? undefined : selected === t.id}
            className={`flex w-full flex-col gap-1 rounded-lg border bg-white p-4 text-left transition-colors hover:bg-slate-50 ${
              selected === t.id ? "border-blue-600 outline-1 outline-blue-600" : "border-slate-300"
            }`}
            onClick={() => onChoose(t.id)}
          >
            <span className="font-medium">{t.title}</span>
            <span className="text-sm text-slate-600">{t.summary}</span>
            {t.use_when && <span className="mt-1 text-xs text-slate-600">Good for: {t.use_when}</span>}
            {t.parts.length > 0 && <span className="mt-auto pt-2 text-xs text-slate-500">{t.parts.length} kinds of part</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}
