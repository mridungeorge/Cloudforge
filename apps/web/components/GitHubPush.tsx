"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, type GitHubStatus, type PushResult } from "@/lib/api";

export const RESUME_KEY = "cloudforge-export-resume";

/** FR-17: push a bundle that passed validation to a GitHub repository, as the person signed
 * in to GitHub, on a new branch with a pull request. */
export function GitHubPush({
  projectId,
  jobId,
  version,
  cloud,
}: {
  projectId: string;
  jobId: string;
  version: number;
  cloud: string;
}) {
  const [status, setStatus] = useState<GitHubStatus | null>(null);
  const [repos, setRepos] = useState<string[]>([]);
  const [repo, setRepo] = useState("");
  const [branch, setBranch] = useState(`cloudforge/${cloud}-v${version}`);
  const [pull, setPull] = useState(true);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<PushResult | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.githubStatus().then(setStatus, (e: Error) => setError(e.message));
  }, []);
  useEffect(() => {
    if (!status?.connected) return;
    api.githubRepos().then(
      (found) => {
        setRepos(found);
        setRepo((now) => now || found[0] || "");
      },
      (e: Error) => setError(e.message),
    );
  }, [status]);

  if (!status?.configured) return null;

  const connect = () => {
    sessionStorage.setItem(RESUME_KEY, JSON.stringify({ projectId, jobId }));
    window.location.assign(
      `/api/v1/github/login?return_to=${encodeURIComponent(`/p/${projectId}`)}`,
    );
  };

  async function push(event: FormEvent) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      setResult(await api.githubPush(jobId, repo, branch, pull));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="w-full rounded border bg-white p-2 text-sm" aria-label="Push to GitHub" role="group">
      {!status.connected ? (
        <button className="btn" onClick={connect}>
          Connect GitHub to push this bundle
        </button>
      ) : result ? (
        <p role="status">
          Pushed to {result.repo} on {result.branch}.{" "}
          <a className="underline" href={result.pull_request_url ?? result.commit_url}>
            {result.pull_request_url ? "Open the pull request" : "See the commit"}
          </a>
        </p>
      ) : (
        <form className="flex flex-wrap items-end gap-2" onSubmit={push}>
          <label className="flex flex-col">
            Repository
            <select className="field" value={repo} onChange={(e) => setRepo(e.target.value)} required>
              {repos.map((r) => (
                <option key={r}>{r}</option>
              ))}
            </select>
          </label>
          <label className="flex flex-col">
            New branch
            <input className="field" value={branch} onChange={(e) => setBranch(e.target.value)} required />
          </label>
          <label className="flex items-center gap-1">
            <input type="checkbox" checked={pull} onChange={(e) => setPull(e.target.checked)} />
            Open a pull request
          </label>
          <button className="btn" disabled={busy || !repo}>
            {busy ? "Pushing…" : "Push to GitHub"}
          </button>
          {!repos.length && (
            <span>
              No repositories yet.{" "}
              {status.install_url && (
                <a className="underline" href={status.install_url}>
                  Install the CloudForge app on one
                </a>
              )}
            </span>
          )}
        </form>
      )}
      {error && (
        <p role="alert" className="text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}
