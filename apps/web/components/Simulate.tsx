"use client";

import { useEffect, useState } from "react";
import type { Cloud } from "@/lib/api";
import type { CloudForgeIR } from "@/lib/ir";

// The simulate panel (FR-12): path trace, failure drill and load slider. Every figure comes from
// the engines through /v1/engines/simulate; nothing here is computed in the browser.

type Hop = {
  node_id: string;
  kind: string;
  availability_pct: string | null;
  configuration: string;
  source_url: string | null;
  failed: boolean;
  note: string | null;
};
type TracedPath = { entry: string; hops: Hop[]; composite_pct: string | null; survives: boolean };
type Scaling = {
  node_id: string;
  kind: string;
  instances: string;
  min_instances: number;
  max_instances: number;
  at_max: boolean;
};
type Simulation = {
  failed: string[];
  failure_reasons: Record<string, string>;
  paths: TracedPath[];
  scaling: Scaling[];
  monthly_usd: string | null;
  baseline_monthly_usd: string | null;
  notes: string[];
};

const FACTORS = [0.25, 0.5, 1, 2, 4, 10, 100];
const money = (v: string | null) => (v === null ? "no prices" : `US$${Number(v).toFixed(2)}`);

export function Simulate({
  ir,
  cloud,
  onTrace,
  onClose,
}: {
  ir: CloudForgeIR;
  cloud: Cloud;
  onTrace: (t: { on: string[]; failed: string[] }) => void;
  onClose: () => void;
}) {
  const [failedNodes, setFailedNodes] = useState<string[]>([]);
  const [failedZone, setFailedZone] = useState(false);
  const [step, setStep] = useState(FACTORS.indexOf(1));
  const [picked, setPicked] = useState(0);
  const [result, setResult] = useState<Simulation | null>(null);
  const [error, setError] = useState("");
  const factor = FACTORS[step];
  const names = new Map((ir.nodes ?? []).map((n) => [n.id, n.name ?? n.id]));
  const named = (id: string) => names.get(id) ?? id;

  useEffect(() => {
    let current = true;
    fetch(`/api/v1/engines/simulate?cloud=${cloud}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        ir,
        failed_nodes: failedNodes,
        failed_zone: failedZone,
        load_factor: String(factor),
      }),
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("This design cannot be simulated yet.");
        return (await response.json()) as Simulation;
      })
      .then(
        (body) => current && (setResult(body), setError("")),
        (e: Error) => current && setError(e.message),
      );
    return () => {
      current = false;
    };
  }, [ir, cloud, failedNodes, failedZone, factor]);

  const path = result?.paths[Math.min(picked, (result?.paths.length ?? 1) - 1)];
  useEffect(() => {
    onTrace({ on: path ? path.hops.map((h) => h.node_id) : [], failed: result?.failed ?? [] });
  }, [path, result, onTrace]);

  const toggle = (id: string) =>
    setFailedNodes((now) => (now.includes(id) ? now.filter((n) => n !== id) : [...now, id]));

  return (
    <section
      aria-label="Simulate"
      className="max-h-[60vh] overflow-y-auto border-b bg-white px-3 py-2 text-sm"
    >
      <div className="flex justify-between">
        <h2 className="font-semibold">Simulate</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="grid grid-cols-3 gap-4">
        <div>
          <h3 className="font-medium">Request path</h3>
          <label htmlFor="sim-path" className="sr-only">
            Entry point
          </label>
          <select
            id="sim-path"
            className="field"
            value={picked}
            onChange={(e) => setPicked(Number(e.target.value))}
          >
            {(result?.paths ?? []).map((p, i) => (
              <option key={i} value={i}>
                {p.hops.map((h) => named(h.node_id)).join(" → ")}
              </option>
            ))}
          </select>
          {path && (
            <ol className="mt-1" data-testid="sim-hops">
              {path.hops.map((h) => (
                <li
                  key={h.node_id}
                  data-node={h.node_id}
                  className={h.failed ? "text-red-700" : ""}
                >
                  {named(h.node_id)}: {h.availability_pct ? `${h.availability_pct}%` : h.note}
                  {h.failed && " (failed)"}
                </li>
              ))}
              <li className="font-medium">
                Composite: {path.composite_pct ? `${path.composite_pct}%` : "unknown"} —{" "}
                <span role="status">{path.survives ? "path survives" : "path is down"}</span>
              </li>
            </ol>
          )}
        </div>
        <div>
          <h3 className="font-medium">Failure drill</h3>
          <label className="block">
            <input
              type="checkbox"
              checked={failedZone}
              onChange={(e) => setFailedZone(e.target.checked)}
            />{" "}
            Fail one zone
          </label>
          <fieldset>
            <legend className="text-slate-600">Fail a node</legend>
            {(ir.nodes ?? []).map((n) => (
              <label key={n.id} className="block">
                <input
                  type="checkbox"
                  data-testid={`fail-${n.id}`}
                  checked={failedNodes.includes(n.id)}
                  onChange={() => toggle(n.id)}
                />{" "}
                {n.name ?? n.id}
              </label>
            ))}
          </fieldset>
          {result && (
            <p className="mt-1">
              {result.paths.filter((p) => p.survives).length} of {result.paths.length} paths
              survive.
            </p>
          )}
          {result &&
            Object.entries(result.failure_reasons).map(([id, why]) => (
              <p key={id} className="text-red-700">
                {named(id)}: {why}
              </p>
            ))}
        </div>
        <div>
          <h3 className="font-medium">Load</h3>
          <label htmlFor="sim-load">Traffic: {factor}× today&apos;s</label>
          <input
            id="sim-load"
            type="range"
            min={0}
            max={FACTORS.length - 1}
            value={step}
            aria-valuetext={`${factor} times today's traffic`}
            onChange={(e) => setStep(Number(e.target.value))}
            className="block w-full"
          />
          {result && (
            <>
              <p>
                Monthly: {money(result.monthly_usd)} (today {money(result.baseline_monthly_usd)})
              </p>
              <ul>
                {result.scaling.map((s) => (
                  <li key={s.node_id}>
                    {named(s.node_id)}: {s.instances} of {s.min_instances}–{s.max_instances}
                    {s.at_max && " — at its maximum"}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </div>
      {result?.notes.map((n) => (
        <p key={n} className="mt-1 text-slate-600">
          {n}
        </p>
      ))}
    </section>
  );
}
