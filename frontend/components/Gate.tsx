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
  return (
    <div className="narrow" style={{ maxWidth: 420, paddingTop: "12vh" }}>
      <h2>Hiring team sign-in</h2>
      <p className="small" style={{ marginTop: 6 }}>Enter the password your team set for Cadence.</p>
      <label htmlFor="pw">Password</label>
      <input id="pw" type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { localStorage.setItem("cadence:admin", pw); check(); } }} />
      <button className="btn primary" style={{ marginTop: 12 }} disabled={!pw} onClick={() => { localStorage.setItem("cadence:admin", pw); check(); }}>Continue</button>
      {err && <p className="err">{err}</p>}
    </div>
  );
}
