"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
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
    <main className="mx-auto max-w-xl p-8">
      <Link className="text-sm underline" href={`/p/${id}`}>
        Back to the design
      </Link>
      <h1 className="my-4 text-2xl font-semibold">Members</h1>
      <p className="mb-4 text-sm text-slate-600">
        Viewers can look, editors can change and export, owners can also manage members.
      </p>
      <ul className="mb-6 divide-y rounded border bg-white">
        {members.map((m) => (
          <li key={m.user_id} className="flex items-center justify-between gap-2 px-3 py-2">
            <span>{m.email}</span>
            <span className="text-sm text-slate-500">{m.role}</span>
            <button
              className="text-sm underline"
              onClick={() => run(() => api.removeMember(id, m.user_id))}
            >
              Remove
            </button>
          </li>
        ))}
      </ul>
      <form className="flex gap-2" onSubmit={add}>
        <input
          aria-label="Member email"
          type="email"
          required
          className="field"
          placeholder="Email they signed up with"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <select
          aria-label="Role"
          className="field"
          value={role}
          onChange={(e) => setRole(e.target.value as Role)}
        >
          {ROLES.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
        <button className="btn-primary whitespace-nowrap">Add or change</button>
      </form>
      <section aria-labelledby="data-heading" className="mt-10 border-t pt-6">
        <h2 id="data-heading" className="text-lg font-semibold">
          Project data
        </h2>
        <p className="mb-3 text-sm text-slate-600">
          Owners only. The export holds every design version, the chat, model call logs, lab
          evidence, members and the audit log. Chat and model call logs are removed after the
          retention period this deployment sets.
        </p>
        <a className="btn" href={`/api/v1/projects/${encodeURIComponent(id)}/data`} download>
          Export project data
        </a>
        <form className="mt-4 flex flex-wrap items-end gap-2" onSubmit={remove}>
          <label className="flex flex-col text-sm">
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
        <p role="alert" className="mt-3 text-sm text-red-700">
          {error}
        </p>
      )}
    </main>
  );
}
