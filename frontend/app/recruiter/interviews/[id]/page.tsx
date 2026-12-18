"use client";
import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Nav from "@/components/Nav";
import Gate from "@/components/Gate";
import { api, fmtTime } from "@/lib/api";

export default function InterviewPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [iv, setIv] = useState<any>(null);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [copied, setCopied] = useState(false);
  const load = () => api(`/api/interviews/${id}`, { admin: true }).then(setIv);
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, [id]);
  if (!iv) return <><Nav /><Gate><div className="wrap"><p>Loading…</p></div></Gate></>;
  const link = typeof window !== "undefined" ? `${location.origin}/i/${iv.slug}` : "";
  const cmap = Object.fromEntries(iv.criteria.map((c: any) => [c.id, c]));
  async function save() {
    await api(`/api/interviews/${id}`, { method: "PATCH", admin: true, body: JSON.stringify({ questions: edit }) });
    setEdit({});
    load();
  }
  return (
    <>
      <Nav />
      <Gate>
        <main className="wrap section stack">
          <div className="tiny">{iv.language === "hi-IN" ? "Hindi / Hinglish" : "English"} · {iv.duration_min} minutes</div>
          <h1 style={{ fontSize: 40 }}>{iv.title}</h1>
          <div className="card row between wrapflex">
            <div><div className="tiny">Candidate link</div><div className="mono" style={{ fontSize: 16, marginTop: 4 }}>{link}</div></div>
            <div className="row">
              <button className="btn" onClick={() => { navigator.clipboard.writeText(link); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>{copied ? "Copied" : "Copy link"}</button>
              <a className="btn ghost" href={link} target="_blank">Open as candidate</a>
            </div>
          </div>

          <div className="split">
            <div className="card">
              <div className="row between"><h3>Candidates</h3><span className="small dim">updates live</span></div>
              <table style={{ marginTop: 10 }}>
                <thead><tr><th>Name</th><th>Status</th><th>Time</th><th>Recommendation</th><th>Decision</th></tr></thead>
                <tbody>
                  {iv.sessions.map((s: any) => (
                    <tr key={s.id} className="click" onClick={() => router.push(`/recruiter/sessions/${s.id}`)}>
                      <td>{s.name}{s.flags?.length ? <span className="pill bad" style={{ marginLeft: 8 }}>integrity flag</span> : null}</td>
                      <td>{s.live ? <span className="pill live"><span className="dot pulse" />live now</span> : <span className="muted">{s.status}</span>}</td>
                      <td className="muted mono">{fmtTime(s.interview_s)}</td>
                      <td>{s.recommendation ? <span className={`pill ${s.recommendation}`}>{s.recommendation} · {s.overall ?? "–"}</span> : <span className="dim small">{s.evaluation === "pending" ? "evaluating…" : "–"}</span>}</td>
                      <td>{s.decision ? <span className={`pill ${s.decision === "advance" ? "advance" : s.decision === "reject" ? "reject" : "review"}`}>{s.decision}</span> : <span className="dim">–</span>}</td>
                    </tr>
                  ))}
                  {!iv.sessions.length && <tr><td colSpan={5} className="dim">No candidates yet. Share the link.</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="card stack">
              <h3>Question plan</h3>
              <p className="small" style={{ margin: 0 }}>Must-haves are asked first. If time runs short the lowest-weight topic is skipped, never rushed, and a skipped topic never counts against the candidate.</p>
              {iv.plan.map((p: any, i: number) => {
                const c = cmap[p.criterion_id];
                return (
                  <div key={p.id}>
                    <div className="row small" style={{ marginBottom: 6 }}>
                      <span className="pill violet">{i + 1}</span><b>{c?.name}</b>
                      {c?.must_have && <span className="pill warn">must-have</span>}
                      <span className="dim">~{Math.round(p.budget_s / 60)} min · up to {p.max_probes} follow-up{p.max_probes > 1 ? "s" : ""}</span>
                    </div>
                    <textarea style={{ minHeight: 64 }} value={edit[p.id] ?? p.question} onChange={(e) => setEdit({ ...edit, [p.id]: e.target.value })} />
                  </div>
                );
              })}
              {Object.keys(edit).length > 0 && <button className="btn primary" onClick={save}>Save questions</button>}
              <p className="small dim" style={{ margin: 0 }}>Maya words each question naturally and asks follow-ups based on what the candidate actually says.</p>
            </div>
          </div>
        </main>
      </Gate>
    </>
  );
}
