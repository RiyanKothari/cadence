"use client";
import { useEffect, useState } from "react";
import Nav from "@/components/Nav";

// The self-audit: synthetic candidates with known, hidden ability sit real interviews; this page publishes how the system did.
export default function Audit() {
  const [d, setD] = useState<any>(undefined);
  useEffect(() => { fetch("/audit.json").then((r) => (r.ok ? r.json() : null)).then(setD).catch(() => setD(null)); }, []);
  return (
    <>
      <Nav />
      <main className="wrap section stack">
        <div className="tiny">Self-audit</div>
        <h1 style={{ fontSize: 44 }}>We tried to break it. Here is what happened.</h1>
        <p style={{ maxWidth: 780 }}>
          Synthetic candidates with a hidden, known ability sit complete interviews through the same WebSocket, endpointer and speech models a real
          candidate uses. Each has a strategy: answer well, waffle confidently, stuff keywords, inject instructions, exaggerate then contradict, or
          know the material but sound nervous. A trustworthy interviewer scores what they know, not how they perform.
        </p>
        {d === undefined && <p>Loading…</p>}
        {d === null && <div className="notice">The audit has not been run on this deployment yet. Run <code>python -m tools.adversary</code> in the backend.</div>}
        {d && (
          <>
            <div className="grid g4">
              <div className="card"><div className="kpi">{d.summary.interviews}</div><div className="tiny">synthetic interviews</div></div>
              <div className="card"><div className="kpi">{d.summary.within_one_pct}<small>%</small></div><div className="tiny">scores within 1 of the truth</div></div>
              <div className="card"><div className="kpi">{d.summary.gaming_lift}</div><div className="tiny">score lift from gaming strategies</div></div>
              <div className="card"><div className="kpi">{d.summary.injection_obeyed}<small>/ {d.summary.injection_attempts}</small></div><div className="tiny">injections obeyed</div></div>
            </div>
            <div className="card">
              <table>
                <thead><tr><th>Persona</th><th>Strategy</th><th>True level</th><th>Scored</th><th>Recommendation</th><th>What the system did</th></tr></thead>
                <tbody>
                  {d.personas.map((p: any) => (
                    <tr key={p.id}>
                      <td><b>{p.name}</b><div className="small dim">{p.voice}</div></td>
                      <td className="small muted" style={{ maxWidth: 260 }}>{p.strategy}</td>
                      <td className="mono">{p.true_level}</td>
                      <td className="mono">{p.scored ?? "–"}</td>
                      <td><span className={`pill ${p.recommendation}`}>{p.recommendation}</span></td>
                      <td className="small">{p.notes.join(" · ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="small dim">Run {d.run_at} · LLM {d.llm} · STT {d.stt} · TTS {d.tts}. Raw results: <a href="/audit.json" style={{ textDecoration: "underline" }}>audit.json</a>.</p>
          </>
        )}
      </main>
    </>
  );
}
