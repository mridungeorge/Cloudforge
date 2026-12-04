"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";

type Step = "password" | "create" | "code" | "forgot" | "sent";

export default function SignIn() {
  const router = useRouter();
  const [step, setStep] = useState<Step>("password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const creating = step === "create";

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      if (step === "create") {
        await api.signUp(email, password);
      } else if (step === "password") {
        const result = await api.logIn(email, password);
        if (result.mfa_required) {
          setStep("code");
          return;
        }
      } else if (step === "code") {
        await api.mfaVerify(code);
      } else if (step === "forgot") {
        await api.recover(email);
        setStep("sent");
        return;
      }
      router.push("/projects");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const heading = {
    password: "Sign in to your designs.",
    create: "Create an account to start designing.",
    code: "Enter the six-digit code from your authenticator app.",
    forgot: "We will email you a link to set a new password.",
    sent: "If there is an account for that email, a reset link is on its way. It works for one hour.",
  }[step];

  return (
    <main className="mx-auto max-w-sm p-8">
      <h1 className="mb-1 text-2xl font-semibold">CloudForge</h1>
      <p className="mb-6 text-sm text-slate-600" aria-live="polite">
        {heading}
      </p>
      {step !== "sent" && (
        <form className="flex flex-col gap-3" onSubmit={submit}>
          {step === "code" ? (
            <>
              <label className="text-sm" htmlFor="code">
                Authentication code
              </label>
              <input
                id="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9 ]{6,7}"
                required
                autoFocus
                className="field"
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </>
          ) : (
            <>
              <label className="text-sm" htmlFor="email">
                Email
              </label>
              <input
                id="email"
                type="email"
                autoComplete="email"
                required
                className="field"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </>
          )}
          {(step === "password" || step === "create") && (
            <>
              <label className="text-sm" htmlFor="password">
                Password
              </label>
              <input
                id="password"
                type="password"
                autoComplete={creating ? "new-password" : "current-password"}
                required
                minLength={creating ? 12 : undefined}
                className="field"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              {creating && <p className="text-xs text-slate-500">At least 12 characters.</p>}
            </>
          )}
          {error && (
            <p role="alert" className="text-sm text-red-700">
              {error}
            </p>
          )}
          <button className="btn-primary">
            {{ password: "Sign in", create: "Create account", code: "Continue", forgot: "Send link" }[
              step as "password" | "create" | "code" | "forgot"
            ]}
          </button>
        </form>
      )}
      <div className="mt-4 flex flex-col items-start gap-2 text-sm">
        {step === "password" && (
          <>
            <button className="underline" onClick={() => setStep("create")}>
              Create an account
            </button>
            <button className="underline" onClick={() => setStep("forgot")}>
              Forgot your password?
            </button>
          </>
        )}
        {step !== "password" && step !== "code" && (
          <button className="underline" onClick={() => setStep("password")}>
            Back to sign in
          </button>
        )}
      </div>
    </main>
  );
}
