"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { AuthPage } from "@/components/AuthPage";
import { api, ApiError } from "@/lib/api";

/** Set a new password from an emailed link. The token is in the URL fragment, which the
 * browser never sends to a server; local links use #token=, Supabase uses #access_token=. */
export default function Reset() {
  const [token, setToken] = useState("");
  const [password, setPassword] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  // Accounts with two-step sign-in also give a code from their authenticator app.
  const [needsCode, setNeedsCode] = useState(false);
  const [code, setCode] = useState("");

  useEffect(() => {
    const found = new URLSearchParams(window.location.hash.slice(1));
    setToken(found.get("token") ?? found.get("access_token") ?? "");
    history.replaceState(null, "", window.location.pathname); // keep it out of history
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await api.resetPassword(token, password, needsCode ? code : undefined);
      setDone(true);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setNeedsCode(true);
      setError((e as Error).message);
    }
  }

  return (
    <AuthPage>
      <h1>Set a new password</h1>
      {done ? (
        <p role="status" className="mt-4">
          Your password is changed and every session is signed out.{" "}
          <Link className="link" href="/signin">
            Sign in
          </Link>
        </p>
      ) : (
        <form method="post" className="mt-8 flex flex-col gap-3" onSubmit={submit}>
          <label htmlFor="password">
            New password
          </label>
          <input
            id="password"
            name="password"
            aria-describedby="password-help"
            type="password"
            autoComplete="new-password"
            required
            minLength={12}
            className="field"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <p id="password-help" className="text-sm text-slate-600">
            At least 12 characters
          </p>
          {needsCode && (
            <>
              <label htmlFor="code">Authentication code</label>
              <input
                id="code"
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9 ]{6,7}"
                required
                className="field"
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </>
          )}
          {!token && (
            <p role="alert" className="alert">
              This page needs the link from the email.
            </p>
          )}
          {error && (
            <p role="alert" className="alert">
              {error}
            </p>
          )}
          <button className="btn-primary" disabled={!token}>
            Set password
          </button>
        </form>
      )}
    </AuthPage>
  );
}
