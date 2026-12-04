"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type Metrics } from "@/lib/api";

const DAYS = [1, 7, 30, 90];

const rate = (value: string | null) =>
  value === null ? "no data" : `${(Number(value) * 100).toFixed(1)}%`;
const ms = (value: number | null) => (value === null ? "no data" : `${value} ms`);

function Table({ title, rows }: { title: string; rows: Record<string, string> }) {
  const entries = Object.entries(rows);
  return (
    <section className="mt-4">
      <h2 className="font-semibold">{title}</h2>
      {entries.length === 0 ? (
        <p className="text-sm text-slate-600">No calls.</p>
      ) : (
        <table className="mt-1 w-full text-sm">
          <thead>
            <tr>
              <th className="border px-2 text-left">Key</th>
              <th className="border px-2 text-right">USD</th>
            </tr>
          </thead>
          <tbody>
            {entries.map(([key, value]) => (
              <tr key={key}>
                <td className="border px-2">{key}</td>
                <td className="border px-2 text-right tabular-nums">{value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** Model use across every project, for operators only (brief section 18). */
export default function Operations() {
  const [days, setDays] = useState(7);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setError("");
    api.metrics(days).then(setMetrics, (e: Error) => setError(e.message));
  }, [days]);

  return (
    <main className="mx-auto max-w-4xl p-6">
      <Link className="text-sm underline" href="/projects">
        Projects
      </Link>
      <h1 className="mt-2 text-xl font-semibold">Model operations</h1>
      <label className="mt-2 block text-sm">
        Period{" "}
        <select className="field" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {DAYS.map((d) => (
            <option key={d} value={d}>
              last {d} day{d > 1 ? "s" : ""}
            </option>
          ))}
        </select>
      </label>
      {error && (
        <p role="alert" className="mt-2 text-red-700">
          {error}
        </p>
      )}
      {metrics && (
        <>
          {metrics.alerts.length > 0 && (
            <ul role="alert" className="mt-3 rounded border border-amber-400 bg-amber-50 p-2">
              {metrics.alerts.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          )}
          <dl className="mt-3 grid grid-cols-2 gap-2 text-sm md:grid-cols-4">
            {(
              [
                ["Calls", String(metrics.calls)],
                ["Cache hit rate", rate(metrics.cache_hit_rate)],
                ["Tool error rate", rate(metrics.tool_error_rate)],
                ["Refusal rate", rate(metrics.refusal_rate)],
                ["Fallback rate", rate(metrics.fallback_rate)],
                ["p95 first token", ms(metrics.p95_first_token_ms)],
                ["p95 turn", ms(metrics.p95_turn_ms)],
                [
                  "Median cost per turn",
                  metrics.median_cost_usd_per_turn === null
                    ? "no data"
                    : `USD ${metrics.median_cost_usd_per_turn}`,
                ],
              ] as [string, string][]
            ).map(([label, value]) => (
              <div key={label} className="rounded border p-2">
                <dt className="text-xs text-slate-600">{label}</dt>
                <dd className="font-semibold tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-3 text-sm">
            Latest live eval:{" "}
            {metrics.evals
              ? `${metrics.evals.passed} of ${metrics.evals.total} passed on ${metrics.evals.model} (${metrics.evals.prompt_version}), ${metrics.evals.at}`
              : "none recorded yet"}
          </p>
          <Table title="Cost by day" rows={metrics.cost_usd_by_day} />
          <Table title="Cost by task" rows={metrics.cost_usd_by_task} />
          <Table title="Cost by project" rows={metrics.cost_usd_by_project} />
        </>
      )}
    </main>
  );
}
