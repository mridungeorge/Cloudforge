"use client";

import { useEffect, useState } from "react";
import type { AiIR, Evaluation, Lens } from "@/lib/ai";
import { aiApi, LENS_NAMES, LENSES, money } from "@/lib/ai";

// The same design under each hosting option (AFR-10). A missing figure stays missing.
export function AiCompare({ ir, version }: { ir: AiIR; version: number }) {
  const [found, setFound] = useState<Record<Lens, Evaluation> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    aiApi.compare(ir).then(
      (r) => setFound(r.lenses),
      (e: Error) => setError(e.message),
    );
    // Recompare when the design changes, not on every render.
  }, [version]);
  if (error) return <p role="alert" className="text-red-700">{error}</p>;
  if (!found) return <p role="status">Comparing hosting options…</p>;
  const rows: [string, (e: Evaluation) => string][] = [
    ["Monthly", (e) => `${money(e.cost.monthly_usd)}${e.cost.complete ? "" : " (incomplete)"}`],
    ["Per 1,000 requests", (e) => money(e.cost.per_1000_requests_usd)],
    ["Availability", (e) => (e.availability.composite_pct ? `${e.availability.composite_pct}%` : "unknown")],
    ["High findings", (e) => String(e.review.high)],
    ["All findings", (e) => String(e.review.findings.length)],
  ];
  return (
    <table className="w-full text-left text-xs">
      <caption className="mb-2 text-left text-sm">This design on each hosting option</caption>
      <thead>
        <tr>
          <th scope="col" />
          {LENSES.map((l) => (
            <th key={l} scope="col">
              {LENS_NAMES[l]}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([title, value]) => (
          <tr key={title} className="border-t">
            <th scope="row" className="py-1 font-medium">
              {title}
            </th>
            {LENSES.map((l) => (
              <td key={l}>{value(found[l])}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
