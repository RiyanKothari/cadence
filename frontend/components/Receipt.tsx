"use client";
// After the interview the candidate sees exactly what was kept about them, can read their own words, and can
// withdraw consent, which deletes their recording and transcript. Their link is the only credential needed.
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function Receipt({ token }: { token: string }) {
  const [r, setR] = useState<any>(null);
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = () => api(`/api/s/${token}/receipt`).then(setR).catch(() => {});
  useEffect(() => { load(); }, [token]);
  if (!r) return null;
  if (r.status === "withdrawn")
    return <div className="card" style={{ marginTop: 28, textAlign: "left" }}><p style={{ margin: 0 }}>You withdrew your consent. Your recording and transcript have been deleted; the hiring team sees only that this interview was withdrawn.</p></div>;
  const withdraw = async () => {
    setBusy(true);
    await api(`/api/s/${token}/withdraw`, { method: "POST" });
    setBusy(false); setConfirm(false); load();
  };
  return (
    <div className="card" style={{ marginTop: 28, textAlign: "left" }}>
      {r.outcome && (
        <div style={{ marginBottom: 18 }}>
          <div className="small dim" style={{ letterSpacing: ".08em", textTransform: "uppercase", marginBottom: 6 }}>Outcome</div>
          <div style={{ fontSize: 22, fontFamily: "var(--serif)" }}>The hiring team decided: {r.outcome}.</div>
          {r.message && <p style={{ margin: "8px 0 0" }}>{r.message}</p>}
          {r.feedback?.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <div className="small dim" style={{ marginBottom: 6 }}>Feedback, from what you said</div>
              {r.feedback.map((f: any, i: number) => (
                <div key={i} style={{ padding: "6px 0", borderTop: "1px solid var(--line)" }}>
                  <b>{f.criterion}</b><div className="small">{f.note}</div>
                  {f.your_words && <div className="small dim" style={{ fontStyle: "italic" }}>You said: “{f.your_words}”</div>}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      <div className="small dim" style={{ letterSpacing: ".08em", textTransform: "uppercase", marginBottom: 10 }}>What was recorded</div>
      <table className="small"><tbody>
        <tr><td>Consent given</td><td className="mono">{r.consent.at ? new Date(r.consent.at).toLocaleString() : "–"} · v{r.consent.version}</td></tr>
        <tr><td>Interview length</td><td className="mono">{r.minutes} min · {r.topics_covered} of {r.topics} topics</td></tr>
        <tr><td>Your answers</td><td className="mono">{r.answers} (voice kept for {r.audio_kept})</td></tr>
        <tr><td>Voice recording deleted on</td><td className="mono">{r.audio_deleted_on || "–"}</td></tr>
        <tr><td>Review</td><td>{r.review}. The AI does not decide; a person does.</td></tr>
        {r.human_requested && <tr><td>Human interview</td><td>Requested; the hiring team has been told.</td></tr>}
        {r.your_questions?.map((q: any, i: number) => (
          <tr key={`q${i}`}><td>You asked</td><td>“{q.q}” <span className="dim">· {q.answered ? `answered: ${q.answer}` : "passed to the hiring team"}</span></td></tr>
        ))}
      </tbody></table>
      <div className="row" style={{ marginTop: 14, gap: 10, flexWrap: "wrap" }}>
        <button className="btn ghost" onClick={() => setOpen(!open)}>{open ? "Hide" : "Read"} the transcript</button>
        {!confirm && <button className="btn ghost" onClick={() => setConfirm(true)}>Withdraw consent</button>}
        {confirm && (
          <span className="row" style={{ gap: 8 }}>
            <span className="small">This deletes your recording and transcript and cannot be undone.</span>
            <button className="btn danger sm" disabled={busy} onClick={withdraw}>Delete my data</button>
            <button className="btn ghost sm" onClick={() => setConfirm(false)}>Keep it</button>
          </span>
        )}
      </div>
      {open && (
        <div style={{ marginTop: 14, maxHeight: 320, overflow: "auto" }}>
          {r.transcript.map((l: any, i: number) => (
            <p key={i} style={{ margin: "0 0 10px" }}><b className={l.role === "you" ? "" : "dim"}>{l.role === "you" ? "You" : "Maya"}:</b> {l.text}</p>
          ))}
        </div>
      )}
    </div>
  );
}
