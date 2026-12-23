"use client";

// Cost, availability and findings for the design on screen. Every figure comes from the engines.
import { useEffect, useRef, useState } from "react";
import { CLOUD_NAMES, type Cloud, type Op } from "@/lib/api";
import type { CloudForgeIR } from "@/lib/ir";
import { costChange } from "@/lib/motion";
import { TweenedAmount } from "./TweenedAmount";

export interface Line {
  node_id: string;
  id: string;
  label: string;
  on_demand: string | null;
  source_url: string | null;
}

export interface Finding {
  rule_id: string;
  severity: "high" | "medium" | "low";
  node_id: string | null;
  title: string;
  detail: string;
  fix: Op[] | null;
  // Published controls this check helps with; never a claim that the design complies.
  controls?: { framework: string; control: string; title: string }[];
}

export interface Converted {
  currency: string;
  rate: string;
  rate_date: string;
  source: string;
  source_url: string;
  stale: boolean;
  totals: { on_demand: string; reserved_1y: string; reserved_3y: string };
}

export interface Evaluation {
  cost: {
    fx?: Converted | null;
    currency: string;
    label: string;
    complete: boolean;
    unavailable: string[];
    totals: { on_demand: string; reserved_1y: string; reserved_3y: string };
    lines: Line[];
    assumptions: string[];
    prices_fetched_at: string;
    prices_stale: boolean;
  } | null;
  availability: {
    composite_pct: string | null;
    target_pct: number | null;
    meets_target: boolean | null;
    caveat: string;
    sla_checked_on: string;
    notes: string[];
    single_points_of_failure: { node_id: string; reason: string }[];
    paths: {
      nodes: string[];
      composite_pct: string | null;
      weakest: string | null;
      meets_target: boolean | null;
      cheapest_change: {
        description: string;
        composite_pct: string;
        extra_usd_month: string | null;
        meets_target: boolean;
      } | null;
      components: {
        node_id: string;
        availability_pct: string | null;
        configuration: string;
        source_url: string | null;
        basis: string | null;
      }[];
    }[];
    recovery: {
      node_id: string;
      rpo_minutes: number | null;
      rpo_met: boolean | null;
      mechanism: string;
      source_url: string | null;
    }[];
  };
  review: { high: number; medium: number; low: number; findings: Finding[] };
}

export function Summary({
  ir,
  cloud,
  onOps,
  onResult,
}: {
  ir: CloudForgeIR;
  cloud: Cloud;
  onOps: (ops: Op[]) => void;
  onResult?: (result: Evaluation | null) => void;
}) {
  const [result, setResult] = useState<Evaluation | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<"cost" | "findings" | null>(null);
  // The last total for this cloud and currency, so the next one can show what an edit changed.
  const last = useRef<{ key: string; total: string } | null>(null);
  const [before, setBefore] = useState<{ total: string; change: string | null } | null>(null);
  const [updating, setUpdating] = useState(false);
  const shownCloud = useRef(cloud);

  useEffect(() => {
    let current = true;
    // Never show one cloud's figures under another cloud's name while loading. After an edit to
    // the same cloud the last figures stay up, marked as updating, so the bar does not collapse.
    if (shownCloud.current !== cloud) {
      shownCloud.current = cloud;
      setResult(null);
    }
    setUpdating(true);
    setError("");
    fetch(`/api/v1/engines/evaluate?cloud=${cloud}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(ir),
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("This design cannot be evaluated yet.");
        return (await response.json()) as Evaluation;
      })
      .then(
        (body) => {
          if (!current) return;
          // Set the previous total with the new result, so the tween starts from it.
          if (body.cost) {
            const key = `${cloud} ${body.cost.currency}`;
            const total = body.cost.totals.on_demand;
            const previous = last.current?.key === key ? last.current.total : null;
            if (previous !== total) {
              setBefore(
                previous === null ? null : { total: previous, change: costChange(previous, total) },
              );
            }
            last.current = { key, total };
          }
          setResult(body);
          setError("");
          setUpdating(false);
        },
        (e: Error) => current && (setResult(null), setError(e.message), setUpdating(false)),
      );
    return () => {
      current = false;
    };
  }, [ir, cloud]);

  useEffect(() => {
    onResult?.(result);
  }, [result, onResult]);

  if (!result) {
    return (
      <div className="border-b bg-white px-3 py-1 text-sm text-slate-500" data-testid="summary">
        {error || "…"}
      </div>
    );
  }
  const { cost, availability, review } = result;
  const toggle = (panel: "cost" | "findings") => setOpen(open === panel ? null : panel);

  return (
    <div className="border-b bg-white text-sm" data-testid="summary">
      {/* One line on phones, scrolled sideways, so the figures don't push the diagram down. */}
      <div className="flex flex-wrap items-center gap-4 px-3 py-1 max-md:flex-nowrap max-md:overflow-x-auto max-md:py-2 max-md:whitespace-nowrap max-md:*:shrink-0">
        <span className="text-slate-500">{CLOUD_NAMES[cloud]}</span>
        {updating && (
          <span className="text-xs text-slate-500" role="status">
            Updating…
          </span>
        )}
        <button className="underline" aria-expanded={open === "cost"} onClick={() => toggle("cost")}>
          {cost ? (
            <>
              {cost.currency} <TweenedAmount value={cost.totals.on_demand} from={before?.total ?? null} />{" "}
              a month{cost.complete ? "" : " (incomplete)"}
            </>
          ) : (
            "No prices for this region"
          )}
        </button>
        {cost && before?.change && (
          <span
            key={`${before.total} ${cost.totals.on_demand}`}
            className="fade-in text-slate-600"
            data-testid="cost-change"
          >
            {before.change.slice(0, 1)} {cost.currency} {before.change.slice(1)} with your last change
          </span>
        )}
        {cost?.fx && <Rate fx={cost.fx} />}
        {cost && (
          <span
            className={cost.prices_stale ? "font-medium text-red-700" : "text-slate-500"}
            data-testid="prices-date"
          >
            prices fetched {cost.prices_fetched_at.slice(0, 10)}
            {cost.prices_stale && " · older than 8 days"}
          </span>
        )}
        <span title={availability.caveat}>
          Availability{" "}
          {availability.composite_pct === null ? "unknown" : `${availability.composite_pct}%`}
          {availability.target_pct !== null && ` · target ${availability.target_pct}%`}
          {availability.meets_target === false && (
            <strong className="text-red-700"> · not met</strong>
          )}
        </span>
        <button
          className="underline"
          aria-expanded={open === "findings"}
          onClick={() => toggle("findings")}
        >
          Findings: {review.high} high, {review.medium} medium, {review.low} low
        </button>
      </div>
      {open === "cost" && cost && (
        <div className="fade-in max-h-56 overflow-y-auto border-t px-3 py-2" data-testid="cost-panel">
          <p className="text-xs text-slate-500">
            {cost.label}. One year commitment {cost.currency} {cost.totals.reserved_1y}, three years{" "}
            {cost.currency} {cost.totals.reserved_3y}.
          </p>
          <table className="w-full">
            <tbody>
              {cost.lines.map((line, i) => (
                <tr key={i} className="border-t">
                  <td>{line.node_id}</td>
                  <td>{line.label}</td>
                  <td className="text-right">{line.on_demand ?? "price unavailable"}</td>
                  <td className="pl-2">
                    {line.source_url && (
                      <a className="underline" href={line.source_url} rel="noreferrer">
                        source
                      </a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open === "findings" && (
        <ul className="fade-in max-h-56 overflow-y-auto border-t px-3 py-2" data-testid="findings-panel">
          {review.findings.map((f, i) => (
            <li key={i} className="flex items-start gap-2 border-t py-1">
              <span className="w-16 shrink-0 text-xs first-letter:uppercase">{f.severity}</span>
              <span className="flex-1">
                <strong>{f.title}</strong>
                {f.node_id && ` (${f.node_id})`}. {f.detail}
              </span>
              {f.fix && (
                <button className="btn" onClick={() => onOps(f.fix!)}>
                  Apply fix
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The total in a display currency, never without the date and source of its rate. */
export function Rate({ fx }: { fx: Converted }) {
  return (
    <span className={fx.stale ? "text-red-700" : "text-slate-500"} data-testid="converted">
      about {fx.currency} {fx.totals.on_demand} at {fx.rate},{" "}
      <a className="underline" href={fx.source_url} rel="noreferrer" title={fx.source}>
        rate of {fx.rate_date}
      </a>
      {fx.stale && " · out of date"}
    </span>
  );
}
