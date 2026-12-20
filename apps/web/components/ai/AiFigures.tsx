"use client";

import type { Op } from "@/lib/api";
import type { AiIR, Evaluation, Finding } from "@/lib/ai";
import { money } from "@/lib/ai";

const SEVERITY = { high: "High", medium: "Medium", low: "Low" } as const;

export function Review({
  evaluation,
  ir,
  onOps,
  onSelect,
}: {
  evaluation: Evaluation;
  ir: AiIR;
  onOps: (ops: Op[]) => void;
  onSelect: (nodeId: string) => void;
}) {
  const { review } = evaluation;
  const name = (id: string | null) => ir.nodes.find((n) => n.id === id)?.name;
  if (review.findings.length === 0) {
    return (
      <p>
        No findings. That does not make the design safe, accurate or compliant; the evals measure
        quality.
      </p>
    );
  }
  return (
    <>
      <p>
        {review.high} high, {review.medium} medium, {review.low} low.
      </p>
      <ul className="space-y-3">
        {review.findings.map((f: Finding, i) => (
          <li key={`${f.rule_id}-${f.node_id}-${i}`} className="rounded border bg-white p-2">
            <p>
              <span className={`font-semibold ${f.severity === "high" ? "text-red-700" : ""}`}>
                {SEVERITY[f.severity]}
              </span>{" "}
              · {f.lens} · {f.title}
            </p>
            <p className="text-slate-600">{f.detail}</p>
            <div className="mt-1 flex flex-wrap gap-2">
              {f.node_id && name(f.node_id) && (
                <button type="button" className="btn" onClick={() => onSelect(f.node_id!)}>
                  Show {name(f.node_id)}
                </button>
              )}
              {f.fix && (
                <button type="button" className="btn-primary" onClick={() => onOps(f.fix!)}>
                  Apply fix
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

export function Cost({ evaluation }: { evaluation: Evaluation }) {
  const { cost } = evaluation;
  return (
    <>
      <p>
        <strong>{money(cost.monthly_usd)}</strong> a month at list prices
        {cost.complete ? "." : ", incomplete: some lines have no price."} Range{" "}
        {money(cost.low_usd)} to {money(cost.high_usd)}.
        {cost.per_1000_requests_usd !== null &&
          ` ${money(cost.per_1000_requests_usd)} per 1,000 requests.`}
      </p>
      <table className="w-full text-left text-xs">
        <thead>
          <tr>
            <th className="py-1">Line</th>
            <th>Quantity</th>
            <th>Monthly</th>
          </tr>
        </thead>
        <tbody>
          {cost.lines.map((l, i) => (
            <tr key={`${l.node_id}-${i}`} className="border-t align-top">
              <td className="py-1">
                {l.label}
                {l.source_url && (
                  <>
                    {" "}
                    <a className="underline" href={l.source_url} target="_blank" rel="noreferrer">
                      source
                    </a>
                  </>
                )}
                {l.note && <span className="block text-slate-500">{l.note}</span>}
              </td>
              <td>
                {Number(l.quantity).toLocaleString("en-US")} {l.unit}
              </td>
              <td>{money(l.monthly_usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-xs text-slate-500">An estimate from the stated usage, not a quote.</p>
    </>
  );
}

export function Budgets({ evaluation, ir }: { evaluation: Evaluation; ir: AiIR }) {
  const name = (id: string) => ir.nodes.find((n) => n.id === id)?.name ?? id;
  return (
    <>
      <h2 className="font-semibold">Context</h2>
      {evaluation.context.length === 0 && <p className="text-slate-500">No models yet.</p>}
      <ul className="space-y-1">
        {evaluation.context.map((c) => (
          <li key={c.node_id}>
            <strong>{name(c.node_id)}</strong> ({c.model ?? "no model on this option"}):{" "}
            {c.input_tokens.toLocaleString("en-US")} input tokens
            {c.window !== null && ` of ${c.window.toLocaleString("en-US")}`}. {c.detail}
          </li>
        ))}
      </ul>
      <h2 className="font-semibold">Latency</h2>
      <ul className="space-y-1">
        {evaluation.latency.paths.map((p) => (
          <li key={p.entry}>
            From <strong>{name(p.entry)}</strong>:{" "}
            {p.total_ms === null ? "unknown" : `${p.total_ms.toLocaleString("en-US")} ms`}
            {p.unknown.length > 0 && `; no figure for ${p.unknown.map(name).join(", ")}`}
            {p.meets_total === false && " (misses the target)"}
          </li>
        ))}
      </ul>
      <ul className="list-disc pl-4 text-xs text-slate-500">
        {evaluation.latency.assumptions.map((a) => (
          <li key={a}>{a}</li>
        ))}
      </ul>
      <h2 className="font-semibold">Availability</h2>
      <p>
        {evaluation.availability.composite_pct === null
          ? "Unknown: a service on the path publishes no SLA."
          : `${evaluation.availability.composite_pct}% from published SLAs.`}{" "}
        <span className="text-xs text-slate-500">{evaluation.availability.note}</span>
      </p>
    </>
  );
}
