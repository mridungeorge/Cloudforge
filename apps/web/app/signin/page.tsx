"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";

export default function SignIn() {
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await (creating ? api.signUp : api.logIn)(email, password);
      router.push("/");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <main className="mx-auto max-w-sm p-8">
      <h1 className="mb-1 text-2xl font-semibold">CloudForge</h1>
      <p className="mb-6 text-sm text-slate-600">
        {creating ? "Create an account to start designing." : "Sign in to your designs."}
      </p>
      <form className="flex flex-col gap-3" onSubmit={submit}>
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
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
        <button className="btn-primary">{creating ? "Create account" : "Sign in"}</button>
      </form>
      <button className="mt-4 text-sm underline" onClick={() => setCreating(!creating)}>
        {creating ? "I already have an account" : "Create an account"}
      </button>
    </main>
  );
}
