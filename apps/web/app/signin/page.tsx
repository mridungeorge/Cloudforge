"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AuthPage } from "@/components/AuthPage";
import { api, type SignInOptions } from "@/lib/api";

type Step = "password" | "create" | "code" | "forgot" | "sent";

const COPY: Record<Step, { title: string; text: string; button: string; busy: string }> = {
  password: {
    title: "Sign in to your designs",
    text: "",
    button: "Sign in",
    busy: "Signing in…",
  },
  create: {
    title: "Create your account",
    text: "Use the email address your invitation was sent to.",
    button: "Create account",
    busy: "Creating your account…",
  },
  code: {
    title: "Check your authenticator app",
    text: "Enter the six-digit code it shows for CloudForge.",
    button: "Continue",
    busy: "Checking the code…",
  },
  forgot: {
    title: "Reset your password",
    text: "We will email you a link to set a new password.",
    button: "Send link",
    busy: "Sending…",
  },
  sent: {
    title: "Check your email",
    text: "If there is an account for that email, a reset link is on its way. It works for one hour.",
    button: "",
    busy: "",
  },
};

export default function SignIn() {
  const router = useRouter();
  const [step, setStep] = useState<Step>("password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Until the API answers, offer only sign in: most visitors here already have an account.
  const [options, setOptions] = useState<SignInOptions>({ invite_only: true, password_reset: false });
  useEffect(() => {
    api.signInOptions().then(setOptions, () => {});
  }, []);
  const creating = step === "create";
  const copy =
    step === "create" && !options.invite_only
      ? { ...COPY.create, title: "Create an account to start designing", text: "" }
      : COPY[step];

  function go(next: Step) {
    setError("");
    setStep(next);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      if (step === "create") {
        await api.signUp(email, password);
      } else if (step === "password") {
        const result = await api.logIn(email, password);
        if (result.mfa_required) {
          go("code");
          return;
        }
      } else if (step === "code") {
        await api.mfaVerify(code);
      } else if (step === "forgot") {
        await api.recover(email);
        go("sent");
        return;
      }
      router.push("/projects");
    } catch (e) {
      const text = (e as Error).message;
      setError(text.charAt(0).toUpperCase() + text.slice(1));
    } finally {
      setBusy(false);
    }
  }

  const described = error ? "form-error" : undefined;

  return (
    <AuthPage>
      <div aria-live="polite">
        <h1>{copy.title}</h1>
        {copy.text && <p className="mt-3 text-slate-600">{copy.text}</p>}
      </div>
      {step !== "sent" && (
        <form method="post" className="mt-8 flex flex-col gap-5" onSubmit={submit}>
          {error && (
            <p id="form-error" role="alert" className="alert">
              {error}
            </p>
          )}
          {step === "code" ? (
            <div className="flex flex-col gap-2">
              <label htmlFor="code">Authentication code</label>
              <input
                id="code"
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9 ]{6,7}"
                required
                autoFocus
                className="field"
                aria-describedby={described}
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              <label htmlFor="email">Email</label>
              <input
                id="email"
                name="email"
                type="email"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                required
                className="field"
                aria-describedby={described}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
          )}
          {(step === "password" || creating) && (
            <div className="flex flex-col gap-2">
              <label htmlFor="password">Password</label>
              <input
                id="password"
                name="password"
                type="password"
                autoComplete={creating ? "new-password" : "current-password"}
                required
                minLength={creating ? 12 : undefined}
                className="field"
                aria-describedby={creating ? "password-help" : described}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              {creating && (
                <p id="password-help" className="text-sm text-slate-600">
                  At least 12 characters
                </p>
              )}
            </div>
          )}
          <button className="btn-primary" disabled={busy}>
            {busy ? copy.busy : copy.button}
          </button>
        </form>
      )}
      <div className="mt-6 flex flex-wrap gap-x-6">
        {step === "password" && (
          <>
            <button type="button" className="link min-h-11" onClick={() => go("create")}>
              {options.invite_only ? "Have an invitation? Create your account" : "Create an account"}
            </button>
            {options.password_reset && (
              <button type="button" className="link min-h-11" onClick={() => go("forgot")}>
                Forgot your password?
              </button>
            )}
          </>
        )}
        {step !== "password" && step !== "code" && (
          <button type="button" className="link min-h-11" onClick={() => go("password")}>
            Back to sign in
          </button>
        )}
      </div>
      {step === "password" && options.invite_only && (
        <p className="mt-8 border-t border-slate-200 pt-6 text-sm text-slate-600">
          CloudForge is open by invitation while it is in trial. To ask for access or a password
          reset, contact the owner of this site.
        </p>
      )}
    </AuthPage>
  );
}
