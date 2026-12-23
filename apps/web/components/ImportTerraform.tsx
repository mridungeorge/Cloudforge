"use client";

import { useState, type ChangeEvent } from "react";
import { api, CLOUD_NAMES, type ProjectState } from "@/lib/api";
import { importTerraform, type Imported } from "@/lib/importer";

const MAX_BYTES = 100_000_000;

/** Starts a design from infrastructure that already exists. The file never leaves this browser. */
export function ImportTerraform({ name, onCreated }: { name: string; onCreated: (project: ProjectState) => void }) {
  const [found, setFound] = useState<Imported | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const open = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError("");
    setFound(null);
    setBusy(true);
    try {
      if (file.size > MAX_BYTES) throw new Error("That file is over 100 MB.");
      const [content, catalog, services, needs] = await Promise.all([file.text(), api.catalog(), api.services(), api.needs()]);
      setFound(importTerraform(content, name.trim() || "Imported design", catalog, services, needs));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const create = async () => {
    setBusy(true);
    setError("");
    try {
      const title = name.trim() || "Imported design";
      const ir = { ...found!.ir, project: { ...found!.ir.project, name: title } };
      onCreated(await api.createProject({ name: title, ir }));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };
  const left = found?.left.reduce((sum, [, count]) => sum + count, 0) ?? 0;

  return (
    <details className="mt-6 w-full rounded-lg border border-slate-300 p-4">
      <summary className="cursor-pointer font-medium">Or start from what you already run</summary>
      <section aria-label="Import Terraform" className="mt-3 space-y-3">
        <p className="max-w-prose text-sm text-slate-600">
          In your Terraform folder run <code>terraform show -json &gt; current.json</code> and open the file here. It is read
          in this browser and not uploaded, because it can contain passwords. Only names, sizes and counts go into the design.
        </p>
        <label className="btn inline-block cursor-pointer">
          {found ? "Open another file" : "Open current.json"}
          <input type="file" accept=".json,application/json" className="sr-only" aria-label="Terraform state file" onChange={open} />
        </label>
        {error && <p role="alert" className="alert">{error}</p>}
        {found && (
          <div role="status" className="space-y-2 text-sm">
            <p className="font-medium">
              Found {found.ir.nodes!.length} parts on {CLOUD_NAMES[found.cloud]}.
            </p>
            <ul className="list-disc pl-5 text-slate-600">
              {found.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
            {left > 0 && (
              <details>
                <summary className="cursor-pointer">{left} supporting resources were not drawn</summary>
                <p className="mt-1 text-xs text-slate-600">
                  Roles, rules and settings that belong to other parts:{" "}
                  {found.left.map(([type, count]) => `${type} (${count})`).join(", ")}.
                </p>
              </details>
            )}
            <button type="button" className="btn-primary" disabled={busy} onClick={create}>
              Create the design
            </button>
          </div>
        )}
      </section>
    </details>
  );
}
