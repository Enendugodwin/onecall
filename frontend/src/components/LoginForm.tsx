"use client";

import { useState } from "react";
import type { FormEvent, ReactNode } from "react";

export function LoginForm({
  title,
  subtitle,
  submitLabel = "Sign in",
  demoHint,
  onSubmit,
}: {
  title: string;
  subtitle: string;
  submitLabel?: string;
  demoHint?: ReactNode;
  onSubmit: (email: string, password: string) => Promise<void>;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onSubmit(email.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="card card-pad w-full max-w-md space-y-5">
      <div className="space-y-1.5">
        <h1 className="text-xl font-semibold tracking-tight text-mist-50">{title}</h1>
        <p className="muted">{subtitle}</p>
      </div>
      {error ? (
        <p
          role="alert"
          className="rounded-xl border border-alert-400/40 bg-alert-500/10 px-3.5 py-2.5 text-sm text-alert-300"
        >
          {error}
        </p>
      ) : null}
      <div>
        <label className="label" htmlFor="login-email">
          Email
        </label>
        <input
          id="login-email"
          className="field"
          type="email"
          autoComplete="username"
          placeholder="name@onecall.demo"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          required
        />
      </div>
      <div>
        <label className="label" htmlFor="login-password">
          Password
        </label>
        <input
          id="login-password"
          className="field"
          type="password"
          autoComplete="current-password"
          placeholder="••••••••••••"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          required
        />
      </div>
      <button className="btn-primary w-full" type="submit" disabled={busy}>
        {busy ? "Signing in…" : submitLabel}
      </button>
      {demoHint ? (
        <div className="rounded-xl border border-white/[0.07] bg-white/[0.02] px-3.5 py-3 text-xs leading-relaxed text-mist-400">
          {demoHint}
        </div>
      ) : null}
    </form>
  );
}
