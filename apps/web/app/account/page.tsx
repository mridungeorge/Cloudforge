"use client";

import { useEffect, useState, type FormEvent } from "react";
import { AppBar } from "@/components/AppBar";
import { api } from "@/lib/api";
import { MfaSettings } from "@/components/MfaSettings";

/** Your own data: download all of it, or delete the account (NFR-16). */
export default function Account() {
  const [email, setEmail] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.me().then((u) => setEmail(u.email), (e: Error) => setError(e.message));
  }, []);

  async function remove(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api.deleteAccount(confirm);
      window.location.assign("/signin"); // stays busy while the page changes
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <AppBar />
      <main className="page roomy">
        <h1>Your account</h1>
        <p className="mt-2 text-slate-600">Signed in as {email || "…"}</p>

        <MfaSettings />

        <h2 className="mt-10 border-t border-slate-200 pt-8">Download your data</h2>
        <p className="mt-2 text-slate-600">
          One JSON file with every design you can open: your role, the current version, the version
          list, members and chat history.
        </p>
        <a className="btn mt-4" href="/api/v1/auth/me/export" download>
          Download my data
        </a>

        <h2 className="mt-10 border-t border-slate-200 pt-8">Delete your account</h2>
        <p className="mt-2 text-slate-600">
          This deletes every design you alone own, with its history, and then your account.
          Designs that have another owner stay with them. This cannot be undone.
        </p>
        <form className="mt-4 flex max-w-md flex-col gap-2" onSubmit={remove}>
          <label htmlFor="confirm">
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
          <button className="btn mt-2 self-start text-red-700" disabled={busy || !confirm || confirm !== email}>
            Delete my account
          </button>
          {error && (
            <p role="alert" className="alert mt-2">
              {error}
            </p>
          )}
        </form>
      </main>
    </>
  );
}
