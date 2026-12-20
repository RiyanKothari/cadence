"use client";
// Sign in or create a candidate account. The profile is filled in once and carried into every application.
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import CandNav from "@/components/CandNav";
import { api, candToken, setCandToken } from "@/lib/api";

function Account() {
  const router = useRouter();
  const next = useSearchParams().get("next") || "/me";
  const [mode, setMode] = useState<"in" | "up">("up");
  const [f, setF] = useState({ name: "", email: "", password: "" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  // Already signed in: go straight on rather than showing a sign-up form.
  useEffect(() => { if (candToken()) api("/api/me", { cand: true }).then(() => router.replace(next.startsWith("/") ? next : "/me")).catch(() => setCandToken("")); }, []);
  async function go() {
    setBusy(true);
    setErr("");
    try {
      const r = await api(mode === "up" ? "/api/auth/register" : "/api/auth/login", { method: "POST", body: JSON.stringify(mode === "up" ? f : { email: f.email, password: f.password }) });
      setCandToken(r.token);
      router.push(next.startsWith("/") ? next : "/me");
    } catch (e: any) {
      setErr(e?.message || "That didn't work. Try again.");
      setBusy(false);
    }
  }
  const ready = f.email.includes("@") && f.password.length >= (mode === "up" ? 8 : 1) && (mode === "in" || f.name.trim());
  return (
    <main className="narrow" style={{ paddingTop: "6vh", paddingBottom: 64 }}>
      <h1 style={{ fontSize: 38 }}>{mode === "up" ? "Create your candidate account" : "Welcome back"}</h1>
      <p>{mode === "up" ? "Add your resume, academics and languages once; every application uses them." : "Sign in to apply and follow your applications."}</p>
      <div className="row" role="tablist" style={{ margin: "14px 0" }}>
        <button role="tab" aria-selected={mode === "up"} className={`btn sm ${mode === "up" ? "on" : ""}`} onClick={() => setMode("up")}>Create account</button>
        <button role="tab" aria-selected={mode === "in"} className={`btn sm ${mode === "in" ? "on" : ""}`} onClick={() => setMode("in")}>Sign in</button>
      </div>
      <form className="card stack" onSubmit={(e) => { e.preventDefault(); if (ready) go(); }}>
        {mode === "up" && <div><label htmlFor="n">Full name</label><input id="n" autoComplete="name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></div>}
        <div><label htmlFor="e">Email</label><input id="e" type="email" autoComplete="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
        <div><label htmlFor="p">Password{mode === "up" ? " (at least 8 characters)" : ""}</label>
          <input id="p" type="password" autoComplete={mode === "up" ? "new-password" : "current-password"} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></div>
        {err && <p className="err" role="alert">{err}</p>}
        <button className="btn primary lg" type="submit" disabled={!ready || busy}>{busy ? "One moment…" : mode === "up" ? "Create account" : "Sign in"}</button>
      </form>
    </main>
  );
}

export default function Page() {
  return <><CandNav /><Suspense><Account /></Suspense></>;
}
