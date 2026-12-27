"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { useGenie } from "@/components/genie-provider";
import type { Diet } from "@/lib/genie/contracts";

export default function SignupPage() {
  const { signUp } = useGenie();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [city, setCity] = useState("");
  const [diet, setDiet] = useState<Diet>("veg");
  const [allergens, setAllergens] = useState("");
  const [budget, setBudget] = useState("500");
  const [address, setAddress] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(null);
    try {
      await signUp({ email: email.trim(), password, city: city.trim(), diet, allergens: allergens.split(",").map((value) => value.trim()).filter(Boolean), budget: Number(budget), address: address.trim() || null });
      router.replace("/");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Account creation failed."); }
    finally { setBusy(false); }
  };
  return <main className="auth-page"><section className="auth-card auth-card-wide"><p className="eyebrow">A more thoughtful way to order</p><h1>Make room for Genie.</h1><p className="auth-lede">Set up the Twiggy profile Genie uses to respect your preferences.</p>
    {error && <div className="notice notice-error" role="alert">{error}</div>}
    <form className="stacked-form" onSubmit={submit}>
      <label>Email<input type="email" autoComplete="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <label>Password<input type="password" autoComplete="new-password" required minLength={8} maxLength={256} value={password} onChange={(event) => setPassword(event.target.value)} /><small>Use at least 8 characters.</small></label>
      <div className="form-grid"><label>Delivery city<input required minLength={1} maxLength={80} value={city} onChange={(event) => setCity(event.target.value)} placeholder="City in the Twiggy service area" /></label>
        <label>Diet<select value={diet} onChange={(event) => setDiet(event.target.value as Diet)}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non-vegetarian</option></select></label></div>
      <label>Allergens <span className="field-hint">comma separated</span><input value={allergens} onChange={(event) => setAllergens(event.target.value)} placeholder="e.g. peanuts, sesame" /></label>
      <div className="form-grid"><label>Default order budget <span className="field-hint">INR</span><input type="number" min="0" step="1" required value={budget} onChange={(event) => setBudget(event.target.value)} /></label>
        <label>Delivery address <span className="field-hint">optional</span><input value={address} onChange={(event) => setAddress(event.target.value)} maxLength={1000} /></label></div>
      <button className="button button-dark button-wide" disabled={busy}>{busy ? "Creating account…" : "Create account"}</button>
    </form><p className="auth-switch">Already have an account? <Link href="/login">Sign in</Link></p>
  </section></main>;
}
