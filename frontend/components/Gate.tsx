"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

// Recruiter pages call the API with a shared password when the server sets one. Minimal by design.
export default function Gate({ children }: { children: React.ReactNode }) {
  const [ok, setOk] = useState<boolean | null>(null);
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const check = () => api("/api/interviews", { admin: true }).then(() => setOk(true)).catch((e) => { setOk(false); setErr(e.status === 401 ? (localStorage.getItem("cadence:admin") ? "That password didn't work." : "") : "Can't reach the Cadence API. Check that the backend is running."); });
  useEffect(() => { check(); }, []);
  if (ok === null) return <div className="wrap page-head"><p className="dim">Loading…</p></div>;
  if (ok) return <>{children}</>;
  const go = () => { localStorage.setItem("cadence:admin", pw); check(); };
  return (
    <div className="narrow fade-in" style={{ maxWidth: 440, paddingTop: "12vh", paddingBottom: 64 }}>
      <form className="card stack" onSubmit={(e) => { e.preventDefault(); if (pw) go(); }}>
        <div>
          <h2>Hiring team sign-in</h2>
          <p className="small" style={{ margin: "4px 0 0" }}>Interviews, candidate reviews and decisions. Enter the password your team set for Cadence.</p>
        </div>
        <div><label htmlFor="pw">Password</label>
          <input id="pw" type="password" autoFocus autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} /></div>
        {err && <p className="err" role="alert" style={{ margin: 0 }}>{err}</p>}
        <button className="btn primary lg" type="submit" disabled={!pw}>Sign in</button>
      </form>
      <p className="small dim" style={{ marginTop: 14 }}>Looking for a job instead? <a href="/jobs">See open roles</a>.</p>
    </div>
  );
}
