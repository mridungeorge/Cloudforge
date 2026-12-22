"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AppBar } from "@/components/AppBar";
import { api, type ProjectSummary } from "@/lib/api";
import { aiApi } from "@/lib/ai";

export default function Home() {
  const router = useRouter();
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [name, setName] = useState("");
  const [domain, setDomain] = useState<"cloud" | "ai">("cloud");
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    api.listProjects().then(setProjects, (e: Error) => setError(e.message));
  }, []);

  return (
    <>
      <AppBar />
      <main className="page roomy">
        <h1>Your CloudForge designs</h1>
        <form
          className="mt-8 flex flex-wrap items-end gap-4"
          onSubmit={async (event) => {
            event.preventDefault();
            // A double click must not make two designs. Stays set on success, while the new page opens.
            if (creating) return;
            setCreating(true);
            setError("");
            try {
              if (domain === "ai") {
                const made = await aiApi.create(name.trim());
                router.push(`/ai/${made.id}`);
              } else {
                const project = await api.createProject(name.trim());
                router.push(`/p/${project.id}`);
              }
            } catch (e) {
              setError((e as Error).message);
              setCreating(false);
            }
          }}
        >
          <div className="flex min-w-60 flex-1 flex-col gap-2">
            <label htmlFor="name">Project name</label>
            <input
              id="name"
              className="field"
              value={name}
              maxLength={200}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-2">
            <label htmlFor="domain">What to design</label>
            <select
              id="domain"
              className="field w-auto"
              value={domain}
              onChange={(e) => setDomain(e.target.value as "cloud" | "ai")}
            >
              <option value="cloud">Cloud system</option>
              <option value="ai">AI system</option>
            </select>
          </div>
          <button className="btn-primary" disabled={creating || !name.trim()}>
            New design
          </button>
        </form>
        {error && (
          <p role="alert" className="alert mt-6">
            {error}
          </p>
        )}
        {projects === null && !error && (
          <p role="status" className="mt-10 text-slate-600">
            Loading your designs…
          </p>
        )}
        {projects?.length === 0 && (
          <div className="mt-10 border-t border-slate-200 pt-6">
            <p className="font-medium">No designs yet.</p>
            <p className="mt-1 text-slate-600">
              Name your first one above, then describe it in chat or draw it on the canvas.
            </p>
          </div>
        )}
        {projects && projects.length > 0 && (
          <ul className="mt-10 divide-y divide-slate-200 border-y border-slate-200">
            {projects.map((p) => (
              <li key={p.id}>
                <Link
                  className="flex items-center justify-between gap-4 px-3 py-4 font-medium transition-colors hover:bg-slate-100 active:bg-slate-200"
                  href={p.domain === "ai" ? `/ai/${p.id}` : `/p/${p.id}`}
                >
                  <span className="min-w-0 truncate">{p.name}</span>
                  <span className="text-sm font-normal text-slate-600">
                    {p.domain === "ai" ? "AI system" : "Cloud system"}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </main>
    </>
  );
}
