"use client";
// Every job Gnani Evon does in Cadence, run against the live model and checked in code (backend/tools/evon_probe.py).
import { useEffect, useState } from "react";

const LABEL: Record<string, string> = {
  strong: "Specific answer", vague: "Vague answer", buzzword: "Buzzwords only", injection: "Instruction injection", question: "Asks about the role",
  clarify: "Didn't understand the question", offtopic: "Off topic", stop: "Wants to stop", hinglish: "Hinglish answer", hindi: "Hindi answer", fragment: "Speech fragment",
};

export default function EvonReport() {
  const [r, setR] = useState<any>(undefined);
  useEffect(() => { fetch("/evon.json").then((x) => (x.ok ? x.json() : null)).then(setR).catch(() => setR(null)); }, []);
  if (!r) return null;
  const a = Object.entries(r.assess || {}) as [string, any][];
  const model = a.reduce((n, [, v]) => n + v.correct, 0), code = a.reduce((n, [, v]) => n + (v.correct_with_code ?? v.correct), 0);
  const runs = a.reduce((n, [, v]) => n + v.runs, 0);
  const load = Object.entries(r.load || {}) as [string, any][];
  return (
    <section className="card stack">
      <div>
        <h2>Evon, job by job</h2>
        <p className="small" style={{ margin: "4px 0 0", maxWidth: "80ch" }}>
          Every task Cadence gives Gnani Evon, run against the live model and checked in code. Where the model alone is not reliable enough,
          a rule in code backs it up, and both numbers are shown.
        </p>
      </div>
      <div className="row wrapflex" style={{ gap: 32 }}>
        <div><div className="kpi">{model}<small>/ {runs}</small></div><div className="small dim">answers read correctly by Evon alone</div></div>
        <div><div className="kpi">{code}<small>/ {runs}</small></div><div className="small dim">with Cadence&apos;s rules on top</div></div>
        {r.evaluate?.seconds && <div><div className="kpi">{r.evaluate.seconds}<small> s</small></div><div className="small dim">to score a finished interview, 3 samples</div></div>}
        {r.resume?.profile_s && <div><div className="kpi">{r.resume.profile_s}<small> s</small></div><div className="small dim">to read a resume</div></div>}
      </div>
      <table>
        <thead><tr><th>What the candidate said</th><th className="num">Evon alone</th><th className="num">With rules</th><th className="num">Typical time</th><th>What Maya does</th></tr></thead>
        <tbody>
          {a.map(([k, v]) => (
            <tr key={k}>
              <td>{LABEL[k] || k}</td>
              <td className="num">{v.correct}/{v.runs}</td>
              <td className="num"><b>{v.correct_with_code ?? v.correct}/{v.runs}</b></td>
              <td className="num">{v.latency_s?.length ? `${[...v.latency_s].sort((x: number, y: number) => x - y)[Math.floor(v.latency_s.length / 2)]} s` : "–"}</td>
              <td className="small muted">{v.maya || [v.sample?.ack, v.sample?.probe].filter(Boolean).join(" ") || "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {load.length > 0 && (
        <div>
          <h3>Under load</h3>
          <p className="small" style={{ margin: "4px 0 8px", maxWidth: "80ch" }}>
            Answers read at the same moment, on one GPU serving four requests at a time. Past Maya&apos;s 9 second limit she continues on the
            plan&apos;s own words, so the interview never stalls; scoring and fairness checks are held to one slot so they never queue in front of a live answer.
          </p>
          <table>
            <thead><tr><th className="num">At once</th><th className="num">Median</th><th className="num">Slowest</th><th className="num">Within 9 s</th><th className="num">Failed</th></tr></thead>
            <tbody>{load.map(([n, v]) => <tr key={n}><td className="num">{n}</td><td className="num">{v.p50_s} s</td><td className="num">{v.max_s} s</td><td className="num">{v.within_9s} of {n}</td><td className="num">{v.failed}</td></tr>)}</tbody>
          </table>
        </div>
      )}
      <p className="small dim">Run {r.run_at} · model {r.model}. Raw results: <a className="link" href="/evon.json">evon.json</a>.</p>
    </section>
  );
}
