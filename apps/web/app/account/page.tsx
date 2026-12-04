"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { MfaSettings } from "@/components/MfaSettings";

/** Your own data: download all of it, or delete the account (NFR-16). */
export default function Account() {
  const [email, setEmail] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api.me().then((u) => setEmail(u.email), (e: Error) => setError(e.message));
  }, []);

  async function remove(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await api.deleteAccount(confirm);
      window.location.assign("/signin");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <main className="mx-auto max-w-xl p-8">
      <Link className="text-sm underline" href="/projects">
        Projects
      </Link>
      <h1 className="mt-2 text-2xl font-semibold">Your account</h1>
      <p className="mt-1 text-sm">Signed in as {email || "…"}</p>

      <MfaSettings />

      <h2 className="mt-8 font-semibold">Download your data</h2>
      <p className="text-sm">
        One JSON file with every project you can open: your role, the current design, its version
        list, members and chat history.
      </p>
      <a className="btn mt-2 inline-block" href="/api/v1/auth/me/export" download>
        Download my data
      </a>

      <h2 className="mt-8 font-semibold">Delete your account</h2>
      <p className="text-sm">
        This deletes every project you alone own, with its history, and then your account.
        Projects that have another owner stay with them. This cannot be undone.
      </p>
      <form className="mt-2 flex flex-col gap-2" onSubmit={remove}>
        <label htmlFor="confirm" className="text-sm">
          Type your email to confirm
        </label>
        <input
          id="confirm"
          className="field"
          type="email"
          autoComplete="off"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
        />
        <button className="btn self-start text-red-700" disabled={!confirm || confirm !== email}>
          Delete my account
        </button>
      </form>
      {error && (
        <p role="alert" className="mt-2 text-red-700">
          {error}
        </p>
      )}
    </main>
  );
}
