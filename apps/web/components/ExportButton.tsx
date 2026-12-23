"use client";

// Starts validation and offers the zip only if every step passed.
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { api, CLOUD_NAMES, type BlueprintDelta, type BundleDiff, type Cloud } from "@/lib/api";
import { GitHubPush, RESUME_KEY } from "./GitHubPush";

interface ExportStatus {
  id: string;
  version: number;
  status: "running" | "passed" | "failed";
  steps: { name: string; passed: boolean; output: string; node_ids?: string[] }[];
  message: string | null;
}

export function ExportButton({ projectId, cloud }: { projectId: string; cloud: Cloud }) {
  const [job, setJob] = useState<ExportStatus | null>(null);
  const [error, setError] = useState("");
  const [narrate, setNarrate] = useState(false);
  const [diff, setDiff] = useState<BundleDiff | null>(null);
  const [since, setSince] = useState(1);
  const [delta, setDelta] = useState<BlueprintDelta | null>(null);
  const [comparing, setComparing] = useState(false);
  const [starting, setStarting] = useState(false);
  const running = starting || job?.status === "running";
  // Set when the button goes away (another cloud, another page), so its polling stops.
  const gone = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
    };
  }, []);

  // After connecting GitHub the page reloads; bring back the bundle that was about to be pushed.
  useEffect(() => {
    const saved = sessionStorage.getItem(RESUME_KEY);
    if (!saved) return;
    sessionStorage.removeItem(RESUME_KEY);
    const { projectId: savedProject, jobId } = JSON.parse(saved) as {
      projectId: string;
      jobId: string;
    };
    if (savedProject !== projectId) return;
    fetch(`/api/v1/exports/${encodeURIComponent(jobId)}`, { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((body: ExportStatus | null) => body && setJob(body))
      .catch(() => {}); // the bundle can be exported again
  }, [projectId]);

  const start = async () => {
    if (running) return; // a double click must not start two exports
    setStarting(true);
    setError("");
    setJob(null);
    const url = `/api/v1/projects/${encodeURIComponent(projectId)}/export?cloud=${cloud}${
      narrate ? "&narrate=true" : ""
    }`;
    let body: ExportStatus | null = null;
    let misses = 0;
    try {
      let response = await fetch(url, { method: "POST" });
      for (;;) {
        const read = await response.json().catch(() => null);
        if (!response.ok) {
          setJob(null);
          setError(typeof read?.detail === "string" ? read.detail : "The export failed.");
          return;
        }
        body = read as ExportStatus;
        if (gone.current) return;
        setJob(body);
        if (body.status !== "running") return;
        await new Promise((resolve) => setTimeout(resolve, 3000));
        if (gone.current) return;
        // A dropped connection while the sandbox works is retried a few times before giving up.
        for (;;) {
          try {
            response = await fetch(`/api/v1/exports/${encodeURIComponent(body.id)}`, { cache: "no-store" });
            misses = 0;
            break;
          } catch (e) {
            if (++misses >= 5) throw e;
            await new Promise((resolve) => setTimeout(resolve, 3000));
          }
        }
      }
    } catch {
      if (gone.current) return;
      setJob(null);
      setError("Lost touch with CloudForge while checking the bundle. Export again to retry.");
    } finally {
      if (!gone.current) setStarting(false);
    }
  };

  // FR-20: compare the cloudforge.json of a bundle already in use with what would be built now.
  const compare = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError("");
    setDiff(null);
    try {
      setDiff(await api.bundleDiff(projectId, cloud, JSON.parse(await file.text())));
    } catch (e) {
      setError(e instanceof SyntaxError ? "That file is not JSON." : (e as Error).message);
    }
  };

  // Brief section 14: Archify's delta comparison of the architecture diagram between versions.
  const showDelta = async () => {
    setError("");
    setDelta(null);
    setComparing(true);
    try {
      setDelta(await api.blueprintDelta(projectId, cloud, since));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setComparing(false);
    }
  };

  return (
    <span className="flex flex-wrap items-center gap-2">
      <span className="w-full text-xs text-slate-600">
        Terraform, server setup, a local test lab and the design document for {CLOUD_NAMES[cloud]}.
      </span>
      <button className="btn-primary" disabled={running} onClick={start}>
        {running ? "Checking the design…" : "Export design"}
      </button>
      <label className="flex items-center gap-1 text-xs" title="One model call per section">
        <input type="checkbox" checked={narrate} onChange={(e) => setNarrate(e.target.checked)} />
        Add AI-written section introductions
      </label>
      <label className="btn cursor-pointer text-xs">
        Compare with an earlier export
        <input
          type="file"
          accept=".json,application/json"
          className="sr-only"
          aria-label="Choose the cloudforge.json of an earlier bundle"
          onChange={compare}
        />
      </label>
      <span className="flex items-center gap-1 text-xs">
        <label htmlFor="delta-since">Diagram changes since version</label>
        <input
          id="delta-since"
          type="number"
          min={1}
          value={since}
          onChange={(e) => setSince(Math.max(1, Number(e.target.value) || 1))}
          className="w-14 rounded border px-1"
        />
        <button className="btn text-xs" disabled={comparing} onClick={showDelta}>
          {comparing ? "Comparing…" : "Show changes"}
        </button>
      </span>
      <span role="status" className="text-sm">
        {error}
        {job?.status === "passed" && (
          <a className="underline" href={`/api/v1/exports/${job.id}/download`}>
            Download {CLOUD_NAMES[cloud]} v{job.version}
          </a>
        )}
        {job?.status === "failed" && (
          <span
            className="text-red-700"
            title={job.steps.find((s) => !s.passed)?.output ?? job.message ?? ""}
          >
            Validation failed:{" "}
            {job.steps
              .filter((s) => !s.passed)
              .map((s) => (s.node_ids?.length ? `${s.name} (${s.node_ids.join(", ")})` : s.name))
              .join(", ") || job.message}
          </span>
        )}
      </span>
      {job?.status === "passed" && (
        <GitHubPush projectId={projectId} jobId={job.id} version={job.version} cloud={cloud} />
      )}
      {delta && (
        <details open className="w-full rounded border bg-white p-2 text-sm">
          <summary>
            Architecture, version {delta.from_version} → {delta.to_version}
            {delta.summary.summary &&
              `: components ${delta.summary.summary.components?.added ?? 0} added, ${
                delta.summary.summary.components?.removed ?? 0
              } removed, ${delta.summary.summary.components?.changed ?? 0} changed`}
          </summary>
          {/* Archify's page runs its own scripts, so it gets no access to this origin. */}
          <iframe
            title={`Architecture changes since version ${delta.from_version}`}
            sandbox="allow-scripts"
            srcDoc={delta.html}
            className="h-[60vh] w-full border"
          />
          <button className="btn mt-1" onClick={() => setDelta(null)}>
            Close
          </button>
        </details>
      )}
      {diff && (
        <details open className="w-full rounded border bg-white p-2 text-sm">
          <summary>
            Catalog {diff.from_version} → {diff.to_version}: {diff.changed.length} changed,{" "}
            {diff.added.length} added, {diff.removed.length} removed
          </summary>
          <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap font-sans">
            {diff.markdown}
          </pre>
          <button className="btn mt-1" onClick={() => setDiff(null)}>
            Close
          </button>
        </details>
      )}
    </span>
  );
}
