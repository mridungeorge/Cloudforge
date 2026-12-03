"use client";

// Starts validation and offers the zip only if every step passed.
import { useState } from "react";
import { CLOUD_NAMES, type Cloud } from "@/lib/api";

interface ExportStatus {
  id: string;
  version: number;
  status: "running" | "passed" | "failed";
  steps: { name: string; passed: boolean; output: string }[];
  message: string | null;
}

export function ExportButton({ projectId, cloud }: { projectId: string; cloud: Cloud }) {
  const [job, setJob] = useState<ExportStatus | null>(null);
  const [error, setError] = useState("");
  const running = job?.status === "running";

  const start = async () => {
    setError("");
    setJob(null);
    const url = `/api/v1/projects/${encodeURIComponent(projectId)}/export?cloud=${cloud}`;
    let response = await fetch(url, { method: "POST" });
    for (;;) {
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(typeof body?.detail === "string" ? body.detail : "The export failed.");
        return;
      }
      setJob(body as ExportStatus);
      if (body.status !== "running") return;
      await new Promise((resolve) => setTimeout(resolve, 3000));
      response = await fetch(`/api/v1/exports/${body.id}`, { cache: "no-store" });
    }
  };

  return (
    <span className="flex items-center gap-2">
      <button
        className="btn"
        disabled={running || cloud === "gcp"}
        title={cloud === "gcp" ? "Google Cloud Terraform is not built yet" : undefined}
        onClick={start}
      >
        {running ? "Validating…" : "Export Terraform"}
      </button>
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
              .map((s) => s.name)
              .join(", ") || job.message}
          </span>
        )}
      </span>
    </span>
  );
}
