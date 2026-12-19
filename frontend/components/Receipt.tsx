"use client";
// After the interview the candidate sees exactly what was kept about them, can read their own words, and can
// withdraw consent, which deletes their recording and transcript. Their link is the only credential needed.
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function Receipt({ token }: { token: string }) {
  const [r, setR] = useState<any>(null);
  const [err, setErr] = useState(false);
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = () => api(`/api/s/${token}/receipt`).then((x) => { setR(x); setErr(false); }).catch(() => setErr(true));
  useEffect(() => { load(); }, [token]);
  if (err) return <div className="notice warn" style={{ marginTop: 24 }}>We couldn&apos;t load your interview record just now. Reload this page in a moment.</div>;
  if (!r) return <p className="dim" style={{ marginTop: 24 }}>Loading your record…</p>;
  if (r.status === "withdrawn")
    return (
      <section className="panel" style={{ padding: 20, marginTop: 24 }}>
        <h3>Your consent is withdrawn</h3>
        <p style={{ margin: "8px 0 0" }}>Your recording and transcript have been deleted. The hiring team sees only that this interview was withdrawn.</p>
      </section>
    );
  const withdraw = async () => {
    setBusy(true);
    try { await api(`/api/s/${token}/withdraw`, { method: "POST" }); } finally { setBusy(false); setConfirm(false); load(); }
  };
  return (
    <>
      {r.outcome && (
        <section className="panel" style={{ padding: 22, marginTop: 24, borderColor: r.outcome === "moving forward" ? "#A9CBB1" : "var(--line2)" }}>
          <h2 style={{ fontSize: 24 }}>The hiring team decided: {r.outcome}.</h2>
          {r.message && <p style={{ margin: "10px 0 0", color: "var(--ink)" }}>{r.message}</p>}
          {r.feedback?.length > 0 && (
            <div style={{ marginTop: 16 }}>
              <h3>Feedback, based on what you said</h3>
              {r.feedback.map((f: any, i: number) => (
                <div key={i} style={{ padding: "12px 0", borderTop: i ? "1px solid var(--line)" : undefined }}>
                  <div style={{ fontWeight: 600 }}>{f.criterion}</div>
                  <div className="small muted">{f.note}</div>
                  {f.your_words && <div className="quote small">You said: &ldquo;{f.your_words}&rdquo;</div>}
                  {f.stronger && <div className="small" style={{ marginTop: 4 }}>What would have made it stronger: {f.stronger}</div>}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <section className="panel" style={{ padding: 22, marginTop: 18 }}>
        <h3>What was recorded</h3>
        <table className="kv small" style={{ marginTop: 8 }}><tbody>
          <tr><td>Consent given</td><td>{r.consent.at ? new Date(r.consent.at).toLocaleString() : "–"}</td></tr>
          <tr><td>Interview length</td><td>{r.minutes} min · {r.topics_covered} of {r.topics} topics</td></tr>
          <tr><td>Your answers</td><td>{r.answers} · voice kept for {r.audio_kept}</td></tr>
          <tr><td>Voice recordings deleted on</td><td>{r.audio_deleted_on || "–"}</td></tr>
          {!r.practice && <tr><td>Review</td><td>{r.review === "decided" ? "Decided by a person" : "With the hiring team. A person decides, not the AI."}</td></tr>}
          {r.human_requested && <tr><td>Human interview</td><td>Requested. The hiring team has been told.</td></tr>}
          {r.your_questions?.map((q: any, i: number) => (
            <tr key={`q${i}`}><td>You asked</td><td>&ldquo;{q.q}&rdquo;<div className="dim">{q.answered ? `Answered: ${q.answer}` : "Passed to the hiring team to answer"}</div></td></tr>
          ))}
        </tbody></table>

        <div className="row wrapflex" style={{ marginTop: 16, gap: 10 }}>
          <button className="btn sm" onClick={() => setOpen(!open)} aria-expanded={open}>{open ? "Hide" : "Read"} your transcript</button>
          {!confirm && <button className="btn sm danger" onClick={() => setConfirm(true)}>Withdraw consent</button>}
        </div>
        {confirm && (
          <div className="notice bad" style={{ marginTop: 12 }} role="alertdialog" aria-label="Confirm withdrawal">
            <p style={{ margin: "0 0 10px", color: "var(--ink)" }}>This deletes your recording and transcript{r.practice ? ", and your report with them" : ". The hiring team will only see that you withdrew"}. It can&apos;t be undone.</p>
            <div className="row">
              <button className="btn sm danger" disabled={busy} onClick={withdraw}>{busy ? "Deleting…" : "Delete my recording and transcript"}</button>
              <button className="btn sm" onClick={() => setConfirm(false)}>Keep it</button>
            </div>
          </div>
        )}
        {open && (
          <div style={{ marginTop: 14, maxHeight: 340, overflow: "auto", borderTop: "1px solid var(--line)", paddingTop: 10 }}>
            {r.transcript.map((l: any, i: number) => (
              <p key={i} style={{ margin: "0 0 10px", color: "var(--ink)", maxWidth: "none" }}>
                <b style={{ color: l.role === "you" ? "var(--cand)" : "var(--maya)" }}>{l.role === "you" ? "You" : "Maya"}:</b> {l.text}
              </p>
            ))}
          </div>
        )}
      </section>
    </>
  );
}
