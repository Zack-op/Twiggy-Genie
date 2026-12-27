"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { api } from "@/lib/api";
import type { Profile, SignupRequest } from "@/lib/genie/contracts";

interface AuthValue {
  token: string | null;
  profile: Profile | null;
  ready: boolean;
  error: string | null;
  signIn(email: string, password: string): Promise<void>;
  signUp(payload: SignupRequest): Promise<void>;
  signOut(): Promise<void>;
  saveProfile(profile: Omit<Profile, "version">): Promise<Profile>;
  clearError(): void;
}

const AuthContext = createContext<AuthValue | null>(null);
const TOKEN_KEY = "twiggy.auth.token";

function subscribeToken(onChange: () => void): () => void {
  window.addEventListener("twiggy-auth-change", onChange);
  window.addEventListener("storage", onChange);
  return () => { window.removeEventListener("twiggy-auth-change", onChange); window.removeEventListener("storage", onChange); };
}

function tokenSnapshot(): string | null {
  return typeof window === "undefined" ? null : sessionStorage.getItem(TOKEN_KEY);
}

function setStoredToken(value: string | null): void {
  if (value) sessionStorage.setItem(TOKEN_KEY, value);
  else sessionStorage.removeItem(TOKEN_KEY);
  window.dispatchEvent(new Event("twiggy-auth-change"));
}

export function GenieProvider({ children }: { children: ReactNode }) {
  const token = useSyncExternalStore(subscribeToken, tokenSnapshot, () => null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState<string | null>(null);

  const clearSession = useCallback(() => {
    setStoredToken(null);
    setProfile(null);
  }, []);

  useEffect(() => {
    if (!token) return;
    let active = true;
    void api.profile(token).then((nextProfile) => { if (active) { setProfile(nextProfile); setError(null); } }).catch((cause: unknown) => {
      if (!active) return;
      if (cause instanceof Error && "status" in cause && cause.status === 401) clearSession();
      else setError(cause instanceof Error ? cause.message : "Profile could not be loaded.");
    });
    return () => { active = false; };
  }, [clearSession, token]);

  const acceptToken = useCallback(async (nextToken: string) => {
    setStoredToken(nextToken);
    setProfile(null);
    setError(null);
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const result = await api.login(email, password);
    await acceptToken(result.token);
  }, [acceptToken]);

  const signUp = useCallback(async (payload: SignupRequest) => {
    const result = await api.signup(payload);
    await acceptToken(result.token);
  }, [acceptToken]);

  const signOut = useCallback(async () => {
    if (token) {
      try { await api.logout(token); }
      catch { setError("Twiggy could not confirm session revocation. This browser has signed out; the server session will expire normally."); }
      finally { clearSession(); }
    } else clearSession();
  }, [clearSession, token]);

  const saveProfile = useCallback(async (value: Omit<Profile, "version">) => {
    if (!token) throw new Error("Sign in to update your profile.");
    const next = await api.updateProfile(token, value);
    setProfile(next);
    return next;
  }, [token]);

  const value = useMemo<AuthValue>(() => ({
    token, profile: token ? profile : null, ready: !token || profile !== null || error !== null, error: token ? error : null, signIn, signUp, signOut, saveProfile, clearError: () => setError(null),
  }), [token, profile, error, signIn, signUp, signOut, saveProfile]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useGenie(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useGenie must be used inside GenieProvider.");
  return value;
}
