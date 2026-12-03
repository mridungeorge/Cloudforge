"use client";

import { useState } from "react";
import { api, PRIORITIES, type Cloud, type Preview, type Priority } from "@/lib/api";

interface Props {
  projectId: string;
  current: Priority[];
  version: number;
  cloud: Cloud;
  onAccept: (priorities: Priority[], baseVersion: number) => void;
  onClose: () => void;
}

const money = (value: string | null) => (value === null ? "no prices" : `USD ${value}`);
const percent = (value: string | null) => (value === null ? "unknown" : `${value}%`);

export function Priorities({ projectId, current, version, cloud, onAccept, onClose }: Props) {
  const [ranks, setRanks] = useState<(Priority | "")[]>([0, 1, 2].map((i) => current[i] ?? ""));
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const chosen = ranks.filter((r): r is Priority => r !== "");
  // A preview describes one version of the design; it is void once that version moves on.
  const shown = preview?.base_version === version ? preview : null;

  async function look() {
    setError("");
    try {
      setPreview(await api.previewPriorities(projectId, chosen, cloud));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section aria-label="Priorities" className="max-h-80 overflow-y-auto border-b bg-white p-3">
      <div className="flex flex-wrap items-end gap-2">
        {ranks.map((rank, i) => (
          <label key={i} className="text-xs">
            Priority {i + 1}
            <select
              className="field block"
              value={rank}
              onChange={(e) => {
                const next = [...ranks];
                next[i] = e.target.value as Priority | "";
                setRanks(next);
                setPreview(null);
              }}
            >
              <option value="">none</option>
              {Object.entries(PRIORITIES)
                .filter(([id]) => id === rank || !ranks.includes(id as Priority))
                .map(([id, title]) => (
                  <option key={id} value={id}>
                    {title}
                  </option>
                ))}
            </select>
          </label>
        ))}
        <button className="btn" onClick={look}>
          Preview
        </button>
        <button
          className="btn-primary"
          disabled={!shown}
          onClick={() => {
            onAccept(chosen, shown!.base_version);
            onClose();
          }}
        >
          Accept
        </button>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {error}
        </p>
      )}
      {shown && (
        <div className="mt-3 grid gap-3 text-sm md:grid-cols-2" data-testid="preview">
          <div>
            <h3 className="font-semibold">Changes to the design</h3>
            <ul className="list-disc pl-5">
              {shown.changes.map((c) => (
                <li key={c}>{c}</li>
              ))}
              {shown.changes.length === 0 && <li>None. The design already fits this ranking.</li>}
            </ul>
            <p className="mt-2">
              A month: {money(shown.before.monthly_usd)} → {money(shown.after.monthly_usd)}
            </p>
            <p>
              Availability: {percent(shown.before.availability_pct)} →{" "}
              {percent(shown.after.availability_pct)}
            </p>
            <p>
              High-severity findings: {shown.before.high} → {shown.after.high}
            </p>
          </div>
          <div>
            {shown.blockers.length > 0 && (
              <>
                <h3 className="font-semibold text-red-700">Would block export</h3>
                <ul className="list-disc pl-5">
                  {shown.blockers.map((b) => (
                    <li key={b}>{b}</li>
                  ))}
                </ul>
              </>
            )}
            {shown.not_covered.length > 0 && (
              <>
                <h3 className="mt-2 font-semibold">Not done by this change</h3>
                <ul className="list-disc pl-5 text-slate-600">
                  {shown.not_covered.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
