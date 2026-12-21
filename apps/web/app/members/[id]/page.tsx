"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AppBar } from "@/components/AppBar";
import { api, type Member, type Role } from "@/lib/api";

const ROLES: Role[] = ["viewer", "editor", "owner"];

export default function Members() {
  const { id } = useParams<{ id: string }>();
  const [members, setMembers] = useState<Member[]>([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [error, setError] = useState("");
  const [confirmName, setConfirmName] = useState("");
  const router = useRouter();

  useEffect(() => {
    api.members(id).then(setMembers, (e: Error) => setError(e.message));
  }, [id]);

  async function run(change: () => Promise<unknown>) {
    setError("");
    try {
      await change();
      setMembers(await api.members(id));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function add(event: FormEvent) {
    event.preventDefault();
    run(async () => {
      await api.setMember(id, email, role);
      setEmail("");
    });
  }

  // Brief section 20: an owner can export or delete the project's customer data.
  function remove(event: FormEvent) {
    event.preventDefault();
    run(async () => {
      await api.deleteProject(id, confirmName);
      router.push("/projects");
    });
  }

  return (
    <>
      <AppBar />
      <main className="page roomy">
        <Link className="link inline-block py-2" href={`/p/${id}`}>
          Back to the design
        </Link>
        <h1 className="mt-4">Members</h1>
        <p className="mt-2 text-slate-600">
          Viewers can look, editors can change and export, owners can also manage members.
        </p>
        <ul className="my-8 divide-y divide-slate-200 border-y border-slate-200">
          {members.map((m) => (
            <li key={m.user_id} className="flex items-center justify-between gap-4 px-3 py-2">
              <span className="mr-auto min-w-0 truncate">{m.email}</span>
              <span className="text-sm text-slate-600">{m.role}</span>
              <button
                className="link min-h-11"
                onClick={() => run(() => api.removeMember(id, m.user_id))}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <form className="flex flex-wrap gap-3" onSubmit={add}>
          <input
            aria-label="Member email"
            type="email"
            required
            className="field min-w-60 flex-1 basis-0"
            placeholder="Email they signed up with"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <select
            aria-label="Role"
            className="field w-auto"
            value={role}
            onChange={(e) => setRole(e.target.value as Role)}
          >
            {ROLES.map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
          <button className="btn-primary">Add or change</button>
        </form>
        <section aria-labelledby="data-heading" className="mt-12 border-t border-slate-200 pt-8">
          <h2 id="data-heading">
            Project data
          </h2>
          <p className="mb-4 mt-2 text-slate-600">
            Owners only. The export holds every design version, the chat, model call logs, lab
            evidence, members and the audit log. Chat and model call logs are removed after the
            retention period this deployment sets.
          </p>
          <a className="btn" href={`/api/v1/projects/${encodeURIComponent(id)}/data`} download>
            Export project data
          </a>
          <form className="mt-8 flex flex-wrap items-end gap-3" onSubmit={remove}>
            <label className="flex flex-col gap-2">
              Type the project name to delete it
              <input
                className="field"
                required
                value={confirmName}
                onChange={(e) => setConfirmName(e.target.value)}
              />
            </label>
            <button className="btn border-red-700 text-red-700">Delete project</button>
          </form>
        </section>
        {error && (
          <p role="alert" className="alert mt-6">
            {error}
          </p>
        )}
      </main>
    </>
  );
}
