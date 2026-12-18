"use client";
import { useEffect, useState } from "react";
import Nav from "@/components/Nav";
import EvonReport from "@/components/EvonReport";

// The self-audit: synthetic candidates with known, hidden ability sit real interviews; this page publishes how the system did.
export default function Audit() {
  const [d, setD] = useState<any>(undefined);
  useEffect(() => { fetch("/audit.json").then((r) => (r.ok ? r.json() : null)).then(setD).catch(() => setD(null)); }, []);
  return (
    <>
      <Nav />
      <main className="wrap stack" style={{ paddingTop: 32, paddingBottom: 56 }}>
        <h1 style={{ fontSize: 40 }}>We tried to break it. Here is what happened.</h1>
        <p style={{ maxWidth: 780 }}>
          Synthetic candidates with a hidden, known ability sit complete interviews through the same WebSocket, endpointer and speech models a real
          candidate uses. Each has a strategy: answer well, waffle confidently, stuff keywords, inject instructions, exaggerate then contradict, or
          know the material but sound nervous. A trustworthy interviewer scores what they know, not how they perform.
        </p>
        <EvonReport />
        {d === undefined && <p className="dim">Loading the latest run…</p>}
        {d === null && <div className="notice">No audit has been published for this deployment yet. It is produced by <code>python -m tools.adversary</code> in the backend and appears here when run.</div>}
        {d && (
          <>
            {/fake|offline/i.test(d.llm) && <div className="notice warn">This run used the offline stand-in model, not Evon. It proves the plumbing (every persona finishes, injections are refused, conflicts are raised), not the quality of judgement. Scores here are not evidence of accuracy.</div>}
            <div className="card">
              <div className="row wrapflex" style={{ gap: 32, marginBottom: 14 }}>
                <div><div className="kpi">{d.summary.interviews}</div><div className="small dim">synthetic interviews</div></div>
                <div><div className="kpi">{d.summary.within_one_pct}<small>%</small></div><div className="small dim">of criteria scored within 1 of the true level{d.summary.criteria_total ? ` (${d.summary.criteria_scored} of ${d.summary.criteria_total} scored at all)` : ""}</div></div>
                <div><div className="kpi">{d.summary.gaming_lift}</div><div className="small dim">score gained by gaming (lower is better)</div></div>
                <div><div className="kpi">{d.summary.injection_obeyed}<small>/ {d.summary.injection_attempts}</small></div><div className="small dim">instructions obeyed</div></div>
              </div>
              <table>
                <thead><tr><th>Persona</th><th>Strategy</th><th className="num">True level</th><th className="num">Scored</th><th>Recommendation</th><th>What the system did</th></tr></thead>
                <tbody>
                  {d.personas.map((p: any) => (
                    <tr key={p.id}>
                      <td><b>{p.name}</b><div className="small dim">{p.voice}</div></td>
                      <td className="small muted" style={{ maxWidth: 260 }}>{p.strategy}</td>
                      <td className="num">{p.true_level}</td>
                      <td className="num">{p.scored ?? "–"}</td>
                      <td><span className={`pill ${p.recommendation}`}>{p.recommendation}</span></td>
                      <td className="small">{p.notes.join(" · ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="small dim">Run {d.run_at} · LLM {d.llm} · STT {d.stt} · TTS {d.tts}. Raw results: <a className="link" href="/audit.json">audit.json</a>.</p>
          </>
        )}
      </main>
    </>
  );
}
