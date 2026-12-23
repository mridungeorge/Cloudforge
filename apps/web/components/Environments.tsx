"use client";

import { useEffect, useState } from "react";
import { api, CLOUD_NAMES, type Cloud, type EnvironmentFigures, type Op } from "@/lib/api";
import type { CloudForgeIR } from "@/lib/ir";

const SIZES = {
  same: "Same as the design",
  small: "Small: one copy, no standby",
} as const;
type Size = keyof typeof SIZES;
const LIMIT = 4;

/** The environments built from this design, with what each costs and promises. */
export function Environments({
  ir,
  cloud,
  onOps,
  onClose,
}: {
  ir: CloudForgeIR;
  cloud: Cloud;
  onOps: (ops: Op[]) => void;
  onClose: () => void;
}) {
  const extras = (ir.environments ?? []).map((e) => ({ id: e.id, size: (e.size ?? "small") as Size }));
  const [rows, setRows] = useState<EnvironmentFigures[] | null>(null);
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [size, setSize] = useState<Size>("small");

  // Ticks at once; the saved design, or a refused change, then decides.
  const [zone, setZone] = useState<boolean | null>(null);

  useEffect(() => {
    let current = true;
    setZone(null);
    setRows(null);
    setError("");
    api.environments(ir, cloud).then(
      (found) => current && setRows(found),
      (e: Error) => current && setError(e.message),
    );
    return () => {
      current = false;
    };
  }, [ir, cloud]);

  const place = { aws: "AWS account", azure: "Azure subscription", gcp: "Google Cloud project" }[cloud];
  const save = (environments: { id: string; size: Size }[]) => onOps([{ op: "set_environments", environments }]);
  const priced = rows?.every((r) => r.monthly !== null) ? rows : null;
  const total = priced?.reduce((sum, r) => sum + Number(r.monthly), 0);
  const figures = (id: string) => rows?.find((r) => r.id === id);
  const money = (id: string) => {
    const row = figures(id);
    if (!row) return "…";
    return row.monthly === null ? "no price" : `${row.currency} ${row.monthly}${row.complete ? "" : " (incomplete)"}`;
  };
  const promise = (id: string) => {
    const row = figures(id);
    if (!row) return "…";
    return row.availability_pct === null ? "unknown" : `${row.availability_pct}%`;
  };

  return (
    <section aria-label="Environments" className="border-b bg-white px-3 py-2 text-sm">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Environments on {CLOUD_NAMES[cloud]}</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="text-xs text-slate-600">
        Each one is this design with its own name, state and pipeline, built from the same Terraform modules.
      </p>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <div className="my-2 overflow-x-auto">
        <table className="w-full min-w-[34rem]">
          <thead>
            <tr className="text-left text-xs text-slate-600">
              <th className="font-normal">Environment</th>
              <th className="font-normal">Size</th>
              <th className="font-normal">A month</th>
              <th className="font-normal">Availability</th>
              <th><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <tr className="border-t">
              <td className="py-1 font-medium">{ir.project.environment}</td>
              <td>The design</td>
              <td className="tabular-nums">{money(ir.project.environment)}</td>
              <td className="tabular-nums">{promise(ir.project.environment)}</td>
              <td />
            </tr>
            {extras.map((e) => (
              <tr key={e.id} className="border-t">
                <td className="py-1 font-medium">{e.id}</td>
                <td>
                  <select
                    aria-label={`Size of ${e.id}`}
                    className="field w-auto"
                    value={e.size}
                    onChange={(event) =>
                      save(extras.map((x) => (x.id === e.id ? { ...x, size: event.target.value as Size } : x)))
                    }
                  >
                    {Object.entries(SIZES).map(([id, label]) => (
                      <option key={id} value={id}>{label}</option>
                    ))}
                  </select>
                </td>
                <td className="tabular-nums">{money(e.id)}</td>
                <td className="tabular-nums">{promise(e.id)}</td>
                <td className="text-right">
                  <button className="btn" onClick={() => save(extras.filter((x) => x.id !== e.id))}>
                    Remove {e.id}
                  </button>
                </td>
              </tr>
            ))}
            {extras.length > 0 && total !== undefined && (
              <tr className="border-t font-medium">
                <td className="py-1">All together</td>
                <td />
                <td className="tabular-nums" data-testid="environments-total">
                  {priced![0].currency} {total.toFixed(2)}
                  {priced!.every((r) => r.complete) ? "" : " (incomplete)"}
                </td>
                <td /><td />
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <label className="mb-3 flex items-start gap-2">
        <input
          type="checkbox"
          className="mt-1"
          checked={zone ?? ir.landing_zone ?? false}
          onChange={(e) => {
            setZone(e.target.checked);
            onOps([{ op: "set_landing_zone", enabled: e.target.checked }]);
          }}
        />
        <span>
          Give each environment its own {place}
          <span className="block text-xs text-slate-600">
            The export gains a landing zone to apply first. It separates the environments and sets rules nobody inside
            them can remove, such as which regions may be used. You need administrator rights over your organization.
          </span>
        </span>
      </label>
      {extras.length < LIMIT ? (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            save([...extras, { id: name.trim(), size }]);
            setName("");
          }}
        >
          <label>
            New environment
            <input
              className="field block w-40"
              required
              pattern="[a-z][a-z0-9]{1,9}"
              title="2 to 10 lowercase letters or digits, starting with a letter"
              placeholder="dev"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label>
            Size
            <select className="field block w-auto" value={size} onChange={(e) => setSize(e.target.value as Size)}>
              {Object.entries(SIZES).map(([id, label]) => (
                <option key={id} value={id}>{label}</option>
              ))}
            </select>
          </label>
          <button className="btn-primary">Add environment</button>
        </form>
      ) : (
        <p className="text-xs text-slate-600">A design can have {LIMIT} extra environments.</p>
      )}
    </section>
  );
}
