"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, type ProjectSummary } from "@/lib/api";
import { aiApi } from "@/lib/ai";

export default function Home() {
  const router = useRouter();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [name, setName] = useState("");
  const [domain, setDomain] = useState<"cloud" | "ai">("cloud");
  const [error, setError] = useState("");

  useEffect(() => {
    api.listProjects().then(setProjects, (e: Error) => setError(e.message));
  }, []);

  return (
    <main className="mx-auto max-w-xl p-8">
      <div className="mb-4 flex items-center justify-between">
        <h1 className="text-2xl font-semibold">CloudForge</h1>
        <Link className="ml-auto mr-3 text-sm underline" href="/account">
          Account
        </Link>
        <button
          className="text-sm underline"
          onClick={() => api.logOut().then(() => router.push("/signin"))}
        >
          Sign out
        </button>
      </div>
      <form
        className="mb-6 flex gap-2"
        onSubmit={async (event) => {
          event.preventDefault();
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
          }
        }}
      >
        <label className="sr-only" htmlFor="name">
          Project name
        </label>
        <input
          id="name"
          className="field"
          placeholder="Project name"
          value={name}
          maxLength={200}
          onChange={(e) => setName(e.target.value)}
        />
        <label className="sr-only" htmlFor="domain">
          What to design
        </label>
        <select
          id="domain"
          className="field w-auto"
          value={domain}
          onChange={(e) => setDomain(e.target.value as "cloud" | "ai")}
        >
          <option value="cloud">Cloud system</option>
          <option value="ai">AI system</option>
        </select>
        <button className="btn-primary whitespace-nowrap" disabled={!name.trim()}>
          New design
        </button>
      </form>
      {error && (
        <p role="alert" className="mb-4 text-sm text-red-700">
          {error}
        </p>
      )}
      <ul className="divide-y rounded border bg-white">
        {projects.map((p) => (
          <li key={p.id}>
            <Link
              className="flex justify-between px-3 py-2 hover:bg-slate-100"
              href={p.domain === "ai" ? `/ai/${p.id}` : `/p/${p.id}`}
            >
              {p.name}
              <span className="text-xs text-slate-500">{p.domain === "ai" ? "AI" : "Cloud"}</span>
            </Link>
          </li>
        ))}
        {projects.length === 0 && <li className="px-3 py-2 text-slate-500">No designs yet.</li>}
      </ul>
    </main>
  );
}
