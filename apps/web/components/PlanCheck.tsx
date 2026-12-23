"use client";

import { useState, type ChangeEvent } from "react";
import type { IrNode } from "@/lib/ir";
import { ACTION_WORDS, dataAtRisk, readPlan, type PlanAction, type PlannedResource, type PlanView } from "@/lib/plan";

const MAX_BYTES = 100_000_000;

function Resources({ title, list }: { title: string; list: PlannedResource[] }) {
  return (
    <details className="border-t py-1">
      <summary className="cursor-pointer">{title}</summary>
      <ul className="py-1 pl-4 text-xs">
        {list.map((r) => (
          <li key={r.address} className="break-all">
            <code>{r.address}</code> {ACTION_WORDS[r.action]}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Shows a Terraform plan on the diagram. The file stays in this browser. */
export function PlanCheck({
  nodes,
  view,
  onView,
  onClose,
}: {
  nodes: IrNode[];
  view: PlanView | null;
  onView: (view: PlanView | null) => void;
  onClose: () => void;
}) {
  const [error, setError] = useState("");
  const open = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError("");
    try {
      if (file.size > MAX_BYTES) throw new Error("That file is over 100 MB.");
      onView(readPlan(await file.text(), nodes));
    } catch (e) {
      onView(null);
      setError((e as Error).message);
    }
  };
  const name = (id: string) => nodes.find((n) => n.id === id)?.name ?? "The whole design";
  const risky = view ? dataAtRisk(view, nodes) : [];
  const total = view ? Object.values(view.counts).reduce((a, b) => a + b, 0) : 0;

  return (
    <section aria-label="Terraform plan" className="max-h-[45vh] overflow-y-auto border-b bg-white px-3 py-2 text-sm">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Terraform plan on this design</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="mb-2 text-xs text-slate-600">
        In an environment&apos;s folder run <code>terraform plan -out tfplan</code>, then{" "}
        <code>terraform show -json tfplan &gt; plan.json</code>. The file is read in this browser and never uploaded: a
        plan can contain passwords.
      </p>
      <label className="btn inline-block cursor-pointer">
        {view ? "Open another plan" : "Open plan.json"}
        <input type="file" accept=".json,application/json" className="sr-only" aria-label="Terraform plan file" onChange={open} />
      </label>
      {error && <p role="alert" className="mt-2 text-red-700">{error}</p>}
      {view && (
        <div className="mt-2" role="status">
          {risky.length > 0 && (
            <p className="mb-2 rounded border border-red-700 p-2 font-medium text-red-800">
              Data at risk: {risky.map((n) => n.name).join(", ")} would be deleted or replaced. Check your backups before
              you apply.
            </p>
          )}
          <p>
            {total === 0
              ? "Nothing to change: what is running matches the code."
              : (Object.keys(ACTION_WORDS) as PlanAction[])
                  .filter((a) => view.counts[a] > 0)
                  .map((a) => `${view.counts[a]} ${ACTION_WORDS[a]}`)
                  .join(", ")}
          </p>
          {view.drift.size > 0 && (
            <div className="mt-2">
              <h3 className="font-medium">Changed outside Terraform</h3>
              <p className="text-xs text-slate-600">Someone or something changed these by hand. Applying may undo it.</p>
              {[...view.drift].map(([id, list]) => (
                <Resources key={id} title={`${name(id)}: ${list.length}`} list={list} />
              ))}
            </div>
          )}
          {total > 0 && (
            <div className="mt-2">
              <h3 className="font-medium">By part</h3>
              {[...view.parts].map(([id, part]) => (
                <Resources key={id} title={`${name(id)}: ${part.resources.length}, ${ACTION_WORDS[part.action]}`} list={part.resources} />
              ))}
              {view.shared.length > 0 && <Resources title={`The whole design: ${view.shared.length}`} list={view.shared} />}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
