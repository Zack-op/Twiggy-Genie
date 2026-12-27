"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useGenie } from "@/components/genie-provider";

export function SiteHeader() {
  const { token, profile, ready, signOut } = useGenie();
  const router = useRouter();
  return (
    <header className="site-header">
      <div className="nav-wrap">
        <Link className="brand" href="/" aria-label="Twiggy Genie home"><span className="brand-mark" aria-hidden="true">✦</span><span>twiggy<span className="brand-dot">.</span></span></Link>
        <div className="header-location"><span className="location-pin" aria-hidden="true">⌖</span><span>{profile?.city ?? "Your food, thoughtfully found"}</span></div>
        <nav className="main-nav" aria-label="Account navigation">
          {ready && token ? <>
            <Link className="nav-link" href="/profile">Preferences</Link>
            <button className="nav-account" onClick={async () => { await signOut(); router.replace("/login"); }}>Sign out</button>
          </> : ready ? <><Link className="nav-link" href="/login">Sign in</Link><Link className="nav-cta" href="/signup">Create account</Link></> : <span className="nav-skeleton" aria-label="Loading session" />}
        </nav>
      </div>
    </header>
  );
}
