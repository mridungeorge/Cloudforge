"use client";

// The same design on every cloud, side by side. Every figure comes from the engines.
import { useEffect, useState } from "react";
import { CLOUD_NAMES, type Cloud, type Kind } from "@/lib/api";
import type { CloudForgeIR } from "@/lib/ir";
import { Rate, type Evaluation } from "./Summary";

interface Comparison {
  clouds: Partial<Record<Cloud, Evaluation>>;
  unavailable: Partial<Record<Cloud, string>>;
}

const ORDER: Cloud[] = ["aws", "azure", "gcp"];

function Column({ result, reason }: { result: Evaluation; reason?: string }) {
  const { cost, availability, review } = result;
  const money = (value: string) => `${cost!.currency} ${value}`;
  return (
    <>
      {cost ? (
        <dl>
          <dt className="text-xs text-slate-500">A month, on demand</dt>
          <dd className="text-lg">
            {money(cost.totals.on_demand)}
            {!cost.complete && <span className="text-sm text-red-700"> (incomplete)</span>}
          </dd>
          {cost.fx && (
            <dd className="text-xs">
              <Rate fx={cost.fx} />
            </dd>
          )}
          <dd className="text-xs">
            1 year commitment {money(cost.totals.reserved_1y)}, 3 years{" "}
            {money(cost.totals.reserved_3y)}
          </dd>
        </dl>
      ) : (
        <p>{reason ?? "No prices for this region."}</p>
      )}
      <p title={availability.caveat}>
        Availability{" "}
        {availability.composite_pct === null ? "unknown" : `${availability.composite_pct}%`}
        {availability.target_pct !== null && ` · target ${availability.target_pct}%`}
        {availability.meets_target === false && <strong className="text-red-700"> · not met</strong>}
      </p>
      <p>
        Findings: {review.high} high, {review.medium} medium, {review.low} low
      </p>
      <ul className="list-disc pl-4 text-xs">
        {availability.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
        {availability.paths
          .filter((path) => path.meets_target === false)
          .map((path) => (
            <li key={path.nodes.join(">")}>
              {path.nodes.join(" → ")}: {path.composite_pct}%.{" "}
              {path.cheapest_change
                ? `Cheapest fix: ${path.cheapest_change.description}, ${path.cheapest_change.composite_pct}%` +
                  (path.cheapest_change.extra_usd_month === null
                    ? ""
                    : `, ${cost?.currency ?? "USD"} ${path.cheapest_change.extra_usd_month} a month more`) +
                  (path.cheapest_change.meets_target ? "" : " (still short of the target)")
                : "No redundancy change improves this path."}
            </li>
          ))}
        {availability.single_points_of_failure.map((point) => (
          <li key={`${point.node_id}-${point.reason}`}>
            Single point of failure: {point.node_id || "placement"}, {point.reason}
          </li>
        ))}
      </ul>
      {cost && (
        <details className="text-xs">
          <summary>Price assumptions</summary>
          <ul className="list-disc pl-4">
            {cost.assumptions.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

export function Compare({
  ir,
  kinds,
  onClose,
}: {
  ir: CloudForgeIR;
  kinds: Map<string, Kind>;
  onClose: () => void;
}) {
  const [result, setResult] = useState<Comparison | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    setResult(null);
    fetch("/api/v1/engines/compare", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(ir),
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("This design cannot be compared yet.");
        return (await response.json()) as Comparison;
      })
      .then(
        (body) => current && (setResult(body), setError("")),
        (e: Error) => current && setError(e.message),
      );
    return () => {
      current = false;
    };
  }, [ir]);

  const used = [...new Set((ir.nodes ?? []).map((n) => n.kind))];
  const differences = used.flatMap((name) => {
    const kind = kinds.get(name);
    return kind?.notes ? [`${kind.title}: ${kind.notes}`] : [];
  });

  return (
    <section
      aria-label="Compare clouds"
      className="max-h-[60vh] overflow-y-auto border-b bg-white px-3 py-2 text-sm"
    >
      <div className="flex justify-between">
        <h2 className="font-semibold">Compare clouds</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="grid grid-cols-3 gap-3">
        {ORDER.map((cloud) => (
          <div key={cloud} className="border-l pl-2" data-testid={`compare-${cloud}`}>
            <h3 className="font-medium">{CLOUD_NAMES[cloud]}</h3>
            {result?.clouds[cloud] ? (
              <Column result={result.clouds[cloud]} reason={result.unavailable[cloud]} />
            ) : (
              <p className="text-slate-500">{result?.unavailable[cloud] ?? "…"}</p>
            )}
          </div>
        ))}
      </div>
      <h3 className="mt-2 font-medium">Services</h3>
      <table className="w-full text-xs">
        <tbody>
          {used.map((name) => (
            <tr key={name} className="border-t">
              <th className="text-left font-normal text-slate-500">{kinds.get(name)?.title}</th>
              {ORDER.map((cloud) => (
                <td key={cloud}>{kinds.get(name)?.clouds[cloud].service}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {differences.length > 0 && (
        <>
          <h3 className="mt-2 font-medium">Notable differences</h3>
          <ul className="list-disc pl-4 text-xs">
            {differences.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
