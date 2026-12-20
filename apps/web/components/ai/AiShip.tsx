"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { AiExportStatus, AiState, Lens } from "@/lib/ai";
import { aiApi, LENS_NAMES } from "@/lib/ai";

// Export the starter project, hand the hosting to the cloud designer, and attach eval results.
export function AiShip({
  state,
  lens,
  onState,
  onFailedNodes,
}: {
  state: AiState;
  lens: Lens;
  onState: (s: AiState) => void;
  onFailedNodes: (ids: string[]) => void;
}) {
  const [job, setJob] = useState<AiExportStatus | null>(null);
  const [error, setError] = useState("");
  const [paste, setPaste] = useState("");
  const [rows, setRows] = useState<{ at: string; version: number; suite: string; measured: string }[]>([]);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const linked = state.ir.placement.hosting_project;

  useEffect(() => {
    aiApi.evidence(state.id).then(setRows, () => {});
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [state.id]);

  const poll = (id: string) => {
    aiApi.exportStatus(id).then((s) => {
      setJob(s);
      onFailedNodes(s.steps.flatMap((step) => step.node_ids));
      if (s.status === "running") timer.current = setTimeout(() => poll(id), 2000);
    }, (e: Error) => setError(e.message));
  };
  const act = (task: () => Promise<void>) => {
    setError("");
    task().catch((e: Error) => setError(e.message));
  };

  return (
    <>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <section aria-labelledby="ai-export" className="space-y-2">
        <h2 id="ai-export" className="font-semibold">Starter project</h2>
        <p>
          Python wiring for this design on {LENS_NAMES[lens]}, with the blueprint. It is checked in
          a sandbox with a stub model; nothing is deployed and no model is called.
        </p>
        <button
          type="button"
          className="btn-primary"
          disabled={job?.status === "running"}
          onClick={() => act(async () => {
            const started = await aiApi.startExport(state.id, lens);
            setJob(started);
            poll(started.id);
          })}
        >
          Generate and check
        </button>
        {job && (
          <div role="status" className="space-y-1">
            <p>
              {job.status === "running" ? "Checking…" : job.status === "passed" ? "Every check passed." : "A check failed."}
              {job.message && ` ${job.message}`}
            </p>
            <ul>
              {job.steps.map((s) => (
                <li key={s.name}>
                  {s.passed ? "Passed" : "Failed"}: {s.name}
                  {!s.passed && <pre className="mt-1 max-h-40 overflow-auto bg-slate-100 p-1 text-xs">{s.output}</pre>}
                </li>
              ))}
            </ul>
            {job.status === "passed" && (
              <a className="btn inline-block" href={aiApi.downloadUrl(job.id)}>
                Download zip
              </a>
            )}
          </div>
        )}
      </section>

      <section aria-labelledby="ai-hosting" className="space-y-2">
        <h2 id="ai-hosting" className="font-semibold">Hosting</h2>
        {linked ? (
          <p>
            Hosted by <Link className="underline" href={`/p/${linked}`}>its cloud design</Link>.
          </p>
        ) : lens === "direct" ? (
          <p className="text-slate-500">Choose a cloud hosting option to design the hosting.</p>
        ) : (
          <button
            type="button"
            className="btn"
            onClick={() => act(async () => onState((await aiApi.designHosting(state.id, lens)).ai))}
          >
            Design the hosting on {LENS_NAMES[lens]}
          </button>
        )}
      </section>

      <section aria-labelledby="ai-evidence" className="space-y-2">
        <h2 id="ai-evidence" className="font-semibold">Eval results</h2>
        <label className="block">
          <span className="text-xs text-slate-600">
            Paste the cloudforge-ai-lab lines a live run of evals/run.py prints
          </span>
          <textarea className="field h-20 font-mono text-xs" value={paste} onChange={(e) => setPaste(e.target.value)} />
        </label>
        <button
          type="button"
          className="btn"
          disabled={!paste.trim()}
          onClick={() => act(async () => {
            const added = await aiApi.addEvidence(state.id, paste);
            setPaste("");
            setRows(await aiApi.evidence(state.id));
            setError(added.skipped ? `${added.skipped} lines were not results and were dropped.` : "");
          })}
        >
          Attach
        </button>
        <ul>
          {rows.map((r) => (
            <li key={`${r.at}-${r.suite}`}>
              {r.suite} (version {r.version}): {r.measured}
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
