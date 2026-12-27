"use client";

import Link from "next/link";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { useGenie } from "@/components/genie-provider";
import type { Diet, Profile } from "@/lib/genie/contracts";

export default function ProfilePage() {
  const { token, profile, ready, error } = useGenie();
  const router = useRouter();
  useEffect(() => { if (ready && !token) router.replace("/login"); }, [ready, router, token]);
  if (!ready || !profile) return <main className="auth-page">{error ? <div className="notice notice-error" role="alert">{error} <Link href="/">Return to Genie</Link></div> : <div className="loading-panel"><span className="spinner" /> Loading your profile…</div>}</main>;
  return <ProfileForm profile={profile} />;
}

function ProfileForm({ profile }: { profile: Profile }) {
  const { saveProfile } = useGenie();
  const [city, setCity] = useState(profile.city);
  const [diet, setDiet] = useState<Diet>(profile.diet);
  const [allergens, setAllergens] = useState(profile.allergens.join(", "));
  const [budget, setBudget] = useState(String(profile.budget));
  const [address, setAddress] = useState(profile.address ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(null); setMessage(null);
    try {
      const next = await saveProfile({ city: city.trim(), diet, allergens: allergens.split(",").map((value) => value.trim()).filter(Boolean), budget: Number(budget), address: address.trim() || null });
      setMessage(`Preferences saved · profile version ${next.version}. Any older order preview must be refreshed.`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Preferences could not be saved."); }
    finally { setBusy(false); }
  };

  return <main className="auth-page"><section className="auth-card auth-card-wide"><p className="eyebrow">Your Genie preferences</p><h1>Make it yours.</h1><p className="auth-lede">Twiggy uses these preferences for safety checks and ordering. Your budget remains the default agent order limit.</p>
    {error && <div className="notice notice-error" role="alert">{error}</div>}{message && <div className="notice notice-success" role="status">{message}</div>}
    <form className="stacked-form" onSubmit={submit}>
      <div className="form-grid"><label>Delivery city<input required maxLength={80} value={city} onChange={(event) => setCity(event.target.value)} /></label><label>Diet<select value={diet} onChange={(event) => setDiet(event.target.value as Diet)}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non-vegetarian</option></select></label></div>
      <label>Allergens <span className="field-hint">comma separated</span><input value={allergens} onChange={(event) => setAllergens(event.target.value)} /></label>
      <div className="form-grid"><label>Default order budget <span className="field-hint">INR</span><input type="number" min="0" step="1" required value={budget} onChange={(event) => setBudget(event.target.value)} /></label><label>Delivery address<input value={address} maxLength={1000} onChange={(event) => setAddress(event.target.value)} /></label></div>
      <div className="profile-version">Current profile version <strong>{profile.version}</strong></div>
      <div className="form-actions"><Link className="button button-outline" href="/">Back to Genie</Link><button className="button button-dark" disabled={busy}>{busy ? "Saving…" : "Save preferences"}</button></div>
    </form>
  </section></main>;
}
