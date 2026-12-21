"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, type Enrolment } from "@/lib/api";

/** Turn TOTP MFA on or off. Setup shows the key to type into an authenticator app and an
 * otpauth link that phone apps open directly (no QR library; see DECISIONS.md). */
export function MfaSettings() {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api.mfaStatus().then((s) => setEnabled(s.enabled), (e: Error) => setError(e.message));
  }, []);

  async function run(action: () => Promise<void>, done: string) {
    setError("");
    setMessage("");
    try {
      await action();
      setCode("");
      setMessage(done);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const start = () => run(async () => setEnrolment(await api.mfaEnroll()), "");
  const confirm = (event: FormEvent) => {
    event.preventDefault();
    return run(async () => {
      await api.mfaConfirm(enrolment!.factor_id, code);
      setEnrolment(null);
      setEnabled(true);
    }, "Two-step sign-in is on. You will be asked for a code each time you sign in.");
  };
  const off = (event: FormEvent) => {
    event.preventDefault();
    return run(async () => {
      await api.mfaOff(code);
      setEnabled(false);
    }, "Two-step sign-in is off.");
  };

  const codeField = (
    <>
      <label htmlFor="mfa-code">
        Six-digit code from the app
      </label>
      <input
        id="mfa-code"
        className="field"
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9 ]{6,7}"
        required
        value={code}
        onChange={(e) => setCode(e.target.value)}
      />
    </>
  );

  return (
    <section aria-labelledby="mfa-heading" className="mt-10 border-t border-slate-200 pt-8">
      <h2 id="mfa-heading">
        Two-step sign-in
      </h2>
      {enabled === null ? (
        <p className="mt-2 text-slate-600">…</p>
      ) : enabled ? (
        <form className="mt-2 flex max-w-md flex-col gap-3" onSubmit={off}>
          <p className="mt-2 text-slate-600">On. To switch it off, enter a current code.</p>
          {codeField}
          <button className="btn self-start">Switch off</button>
        </form>
      ) : enrolment ? (
        <form className="mt-2 flex max-w-md flex-col gap-3" onSubmit={confirm}>
          <p className="mt-2 text-slate-600">
            In an authenticator app, add an account with this key, or{" "}
            <a className="link" href={enrolment.uri}>
              open it in the app
            </a>{" "}
            on this device. Then enter the code it shows.
          </p>
          <code className="break-all rounded-lg bg-slate-100 p-3" data-testid="mfa-secret">
            {enrolment.secret}
          </code>
          {codeField}
          <button className="btn self-start">Turn on</button>
        </form>
      ) : (
        <>
          <p className="mt-2 text-slate-600">
            Off. With it on, signing in also needs a code from an authenticator app.
          </p>
          <button className="btn mt-4" onClick={start}>
            Set up
          </button>
        </>
      )}
      <p role="status" className="mt-2">
        {message}
      </p>
      {error && (
        <p role="alert" className="alert mt-4">
          {error}
        </p>
      )}
    </section>
  );
}
