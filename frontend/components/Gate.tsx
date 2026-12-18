"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

// Recruiter pages call the API with a shared password when the server sets one. Minimal by design.
export default function Gate({ children }: { children: React.ReactNode }) {
  const [ok, setOk] = useState<boolean | null>(null);
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const check = () => api("/api/interviews", { admin: true }).then(() => setOk(true)).catch((e) => { setOk(false); if (e.status !== 401) setErr("Cannot reach the API."); });
  useEffect(() => { check(); }, []);
  if (ok === null) return <div className="wrap"><p>Loading…</p></div>;
  if (ok) return <>{children}</>;
  return (
    <div className="wrap" style={{ maxWidth: 420, paddingTop: "12vh" }}>
      <h2>Hiring team sign-in</h2>
      <p className="small">Enter the recruiter password.</p>
      <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { localStorage.setItem("cadence:admin", pw); check(); } }} />
      <button className="btn primary" style={{ marginTop: 12 }} onClick={() => { localStorage.setItem("cadence:admin", pw); check(); }}>Continue</button>
      {err && <p className="err">{err}</p>}
    </div>
  );
}
