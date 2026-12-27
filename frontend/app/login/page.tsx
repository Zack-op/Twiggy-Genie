"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { useGenie } from "@/components/genie-provider";

export default function LoginPage() {
  const { signIn } = useGenie();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(null);
    try { await signIn(email.trim(), password); router.replace("/"); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Sign in failed."); }
    finally { setBusy(false); }
  };
  return <main className="auth-page"><section className="auth-card"><p className="eyebrow">Welcome back</p><h1>Sign in to Genie.</h1><p className="auth-lede">Your preferences and Twiggy ordering session are ready when you are.</p>
    {error && <div className="notice notice-error" role="alert">{error}</div>}
    <form className="stacked-form" onSubmit={submit}>
      <label>Email<input type="email" autoComplete="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <label>Password<span className="password-wrap"><input type={showPassword ? "text" : "password"} autoComplete="current-password" required maxLength={256} value={password} onChange={(event) => setPassword(event.target.value)} /><button type="button" className="password-toggle" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? "Hide password" : "Show password"}>{showPassword ? "Hide" : "Show"}</button></span></label>
      <button className="button button-dark button-wide" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
    </form><p className="auth-switch">New to Twiggy? <Link href="/signup">Create an account</Link></p>
  </section></main>;
}
