"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AppBar } from "@/components/AppBar";
import { ImportTerraform } from "@/components/ImportTerraform";
import { Templates } from "@/components/Templates";
import { api, type Catalog, type ProjectSummary } from "@/lib/api";
import { aiApi, aiTemplates } from "@/lib/ai";

export default function Home() {
  const router = useRouter();
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [name, setName] = useState("");
  const [domain, setDomain] = useState<"cloud" | "ai">("cloud");
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [template, setTemplate] = useState("");
  const [region, setRegion] = useState("au_east");
  const [environment, setEnvironment] = useState("prod");
  const [regions, setRegions] = useState<Catalog["regions"]>({});

  useEffect(() => {
    api.listProjects().then(setProjects, (e: Error) => setError(e.message));
    api.catalog().then((c) => setRegions(c.regions), (e: Error) => setError(e.message));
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
                // The design exists now: open it even if the pattern fails, so a retry here
                // cannot make a second one. The empty design offers the patterns again.
                try {
                  if (template) await aiApi.applyPattern(made.id, made.version, template);
                } finally {
                  router.push(`/ai/${made.id}`);
                }
              } else {
                const project = await api.createProject({
                  name: name.trim(),
                  region,
                  environment,
                  ...(template ? { template } : {}),
                });
                router.push(`/p/${project.id}`);
              }
            } catch (e) {
              setError((e as Error).message);
              setCreating(false);
            }
          }}
        >
          <div className="flex min-w-60 flex-1 flex-col gap-2">
            <label htmlFor="name">Design name</label>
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
              onChange={(e) => {
                setDomain(e.target.value as "cloud" | "ai");
                setTemplate(""); // the two have different patterns
              }}
            >
              <option value="cloud">Cloud system</option>
              <option value="ai">AI system</option>
            </select>
          </div>
          {domain === "cloud" && (
            <>
              <div className="flex max-w-full min-w-0 flex-col gap-2">
                <label htmlFor="region">Region</label>
                <select id="region" className="field w-auto max-w-full" value={region} onChange={(e) => setRegion(e.target.value)}>
                  {Object.entries(regions).map(([id, r]) => (
                    <option key={id} value={id}>
                      {r.title}
                      {r.priced ? "" : " (no prices yet)"}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex flex-col gap-2">
                <label htmlFor="environment">Environment</label>
                <select
                  id="environment"
                  className="field w-auto"
                  value={environment}
                  onChange={(e) => setEnvironment(e.target.value)}
                >
                  <option value="prod">Production</option>
                  <option value="staging">Staging</option>
                  <option value="dev">Development</option>
                </select>
              </div>
            </>
          )}
          <button className="btn-primary" disabled={creating || !name.trim()}>
            New design
          </button>
          <fieldset className="w-full">
            <legend className="mb-2">Start from</legend>
            <Templates
              key={domain}
              blank
              selected={template}
              onChoose={setTemplate}
              load={domain === "ai" ? aiTemplates : undefined}
            />
          </fieldset>
        </form>
        {domain === "cloud" && <ImportTerraform name={name} onCreated={(project) => router.push(`/p/${project.id}`)} />}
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
              Name your first one above and pick a starting point. You can change every part of it later.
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
