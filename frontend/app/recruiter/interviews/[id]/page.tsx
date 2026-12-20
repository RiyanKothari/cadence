"use client";
import { LANGS, langList, langName } from "@/lib/langs";
import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Nav from "@/components/Nav";
import Gate from "@/components/Gate";
import { API, adminKey, api, fmtTime } from "@/lib/api";

export default function InterviewPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [iv, setIv] = useState<any>(null);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [copied, setCopied] = useState(false);
  const [facts, setFacts] = useState<string | null>(null);
  const [resumeMode, setResumeMode] = useState<string | null>(null);
  const load = () => api(`/api/interviews/${id}`, { admin: true }).then(setIv);
  const [replanning, setReplanning] = useState(false);
  const [replanErr, setReplanErr] = useState("");
  async function replan() {
    setReplanning(true);
    setReplanErr("");
    try { await api(`/api/interviews/${id}/replan`, { method: "POST", admin: true }); await load(); setEdit({}); }
    catch (e: any) { setReplanErr(e?.message || "Couldn't rewrite the plan."); }
    setReplanning(false);
  }
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, [id]);
  if (!iv) return <><Nav /><Gate><div className="wrap page-head"><p>Loading the interview…</p></div></Gate></>;
  const link = typeof window !== "undefined" ? `${location.origin}/i/${iv.slug}` : "";
  const cmap = Object.fromEntries(iv.criteria.map((c: any) => [c.id, c]));
  const scored = [...(iv.sessions || [])].filter((x: any) => x.recommendation).sort((a: any, b: any) => (b.overall ?? -1) - (a.overall ?? -1));
  async function togglePosted() {
    await api(`/api/interviews/${id}`, { method: "PATCH", admin: true, body: JSON.stringify({ posted: !iv.posted }) });
    load();
  }
  async function toggleOpen() {
    await api(`/api/interviews/${id}`, { method: "PATCH", admin: true, body: JSON.stringify({ is_open: iv.is_open === false }) });
    load();
  }
  async function removeRole() {
    const n = (iv.sessions || []).length;
    if (!confirm(`Delete "${iv.title}"${n ? ` and its ${n} interview${n > 1 ? "s" : ""} (transcripts and evaluations)` : ""}? This can't be undone.`)) return;
    try { await api(`/api/interviews/${id}`, { method: "DELETE", admin: true }); router.push("/recruiter"); }
    catch (e: any) { alert(e?.message || "Couldn't delete this role."); }
  }
  async function exportCsv() {
    const r = await fetch(`${API}/api/interviews/${id}/export.csv`, { headers: { "X-Admin": adminKey() } });
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = (r.headers.get("Content-Disposition")?.match(/filename="(.+)"/)?.[1]) || "candidates.csv";
    a.click();
    URL.revokeObjectURL(url);
  }
  async function save() {
    await api(`/api/interviews/${id}`, { method: "PATCH", admin: true, body: JSON.stringify({ questions: edit, ...(facts !== null ? { role_facts: facts } : {}), ...(resumeMode !== null ? { resume_mode: resumeMode } : {}) }) });
    setEdit({});
    setFacts(null);
    setResumeMode(null);
    load();
  }
  return (
    <>
      <Nav />
      <Gate>
        <main className="wrap stack" style={{ paddingBottom: 56 }}>
          <div className="page-head">
            <h1 style={{ fontSize: 36 }}>{iv.title}</h1>
            <p className="small">{langList(iv.languages || [iv.language])} · {iv.duration_min} minutes · {iv.criteria.length} criteria · {{ off: "no resumes", optional: "resumes optional, questions tailored", required: "resume required, questions tailored" }[iv.resume_mode as string] || "resumes optional"}</p>
          </div>
          <div className="card row between wrapflex">
            <div><label style={{ marginBottom: 2 }}>Link to send candidates</label><div style={{ fontSize: 16, fontWeight: 600 }}>{link}</div></div>
            <div className="row">
              <button className="btn" onClick={() => { navigator.clipboard.writeText(link); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>{copied ? "Copied" : "Copy link"}</button>
              <a className="btn ghost" href={link} target="_blank" rel="noreferrer">Try it as a candidate</a>
              <button className="btn ghost" onClick={togglePosted} aria-pressed={!!iv.posted}>{iv.posted ? "Remove from job board" : "List on job board"}</button>
              <button className="btn ghost" onClick={toggleOpen} aria-pressed={iv.is_open === false}>{iv.is_open === false ? "Reopen the link" : "Close to new candidates"}</button>
              <button className="btn ghost danger" onClick={removeRole}>Delete role</button>
            </div>
            {iv.is_open === false && <p className="small" style={{ margin: "8px 0 0", width: "100%" }}>This link is closed: new candidates see that it no longer takes applicants. Anyone who already joined can still finish.</p>}
          </div>

          <div className="stack">
            <div className="card">
              <div className="row between"><h2>Candidates</h2><span className="small dim">refreshes every 5 s</span></div>
              <table style={{ marginTop: 10 }}>
                <thead><tr><th>Name</th><th>Status</th><th className="num">Time</th><th>AI recommendation</th><th>Your decision</th></tr></thead>
                <tbody>
                  {(iv.sessions || []).map((s: any) => (
                    <tr key={s.id} className="click" onClick={() => router.push(`/recruiter/sessions/${s.id}`)}>
                      <td>{s.name}{s.flags?.length ? <span className="pill bad" style={{ marginLeft: 8 }}>integrity flag</span> : null}</td>
                      <td>{s.live ? <span className="pill live"><span className="dot pulse" />live now</span> : <span className="muted">{s.status}</span>}</td>
                      <td className="muted num">{fmtTime(s.interview_s)}</td>
                      <td>{s.recommendation ? <span className={`pill ${s.recommendation}`}>{s.recommendation} · {s.overall ?? "–"}</span> : <span className="dim small">{s.evaluation === "pending" ? "evaluating…" : "–"}</span>}</td>
                      <td>{s.decision ? <span className={`pill ${s.decision === "advance" ? "advance" : s.decision === "reject" ? "reject" : "review"}`}>{s.decision}</span> : <span className="dim">–</span>}</td>
                    </tr>
                  ))}
                  {!(iv.sessions || []).length && <tr><td colSpan={5} className="dim">No candidates yet. Send them the link above; they appear here the moment they join.</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="card stack">
              <div className="row between wrapflex">
                <h2>Question plan</h2>
                {(Object.keys(edit).length > 0 || facts !== null || resumeMode !== null) && <button className="btn primary sm" onClick={save}>Save changes</button>}
              </div>
              {iv.plan.some((p: any) => p.source === "template") && (
                <div className="notice warn row between wrapflex" style={{ gap: 12 }}>
                  <span>{iv.plan.every((p: any) => p.source === "template") ? "These are" : "Some of these are"} Cadence&apos;s general questions: the language model didn&apos;t answer when this interview was created. Rewrite them for this role, or edit them by hand.</span>
                  <button className="btn sm primary" disabled={replanning} onClick={replan}>{replanning ? "Rewriting…" : "Rewrite with Evon"}</button>
                </div>
              )}
              {replanErr && <p className="err" role="alert" style={{ margin: 0 }}>{replanErr}</p>}
              <p className="small" style={{ margin: 0, maxWidth: "75ch" }}>Must-haves are asked first. If time runs short the lowest-weight topic is skipped, never rushed, and a skipped topic never counts against the candidate. Maya asks each question as written, then follows up on what the candidate actually says.</p>
              {iv.plan.map((p: any, i: number) => {
                const c = cmap[p.criterion_id];
                return (
                  <div key={p.id} className="plan-row">
                    <div>
                      <div style={{ fontWeight: 600 }}>{i + 1}. {c?.name}</div>
                      {c?.description && <div className="small dim" style={{ margin: "3px 0 6px" }}>{c.description}</div>}
                      <div className="row wrapflex small" style={{ gap: 6 }}>
                        {c?.must_have && <span className="pill warn">must-have</span>}
                        <span className="pill">~{Math.round(p.budget_s / 60)} min</span>
                        <span className="pill">up to {p.max_probes} follow-up{p.max_probes > 1 ? "s" : ""}</span>
                      </div>
                    </div>
                    <textarea className="autogrow" aria-label={`Question for ${c?.name}`} value={edit[p.id] ?? p.question} onChange={(e) => setEdit({ ...edit, [p.id]: e.target.value })} />
                  </div>
                );
              })}
              <div className="hr" />
              <div className="grid g2" style={{ alignItems: "start" }}>
              <div>
                <label htmlFor="facts">Role facts Maya may share</label>
                <textarea id="facts" className="autogrow" value={facts ?? iv.role_facts ?? ""} onChange={(e) => setFacts(e.target.value)} placeholder={"One fact per line, e.g.\nThe role is hybrid, three days a week in Bengaluru."} />
                <div className="hint">Candidates can ask about the role at the end. Maya answers only with these lines; anything else is passed to you.</div>
              </div>
              <div>
                <label htmlFor="resume-mode">Candidate resumes</label>
                <select id="resume-mode" value={resumeMode ?? iv.resume_mode ?? "optional"} onChange={(e) => setResumeMode(e.target.value)}>
                  <option value="optional">Ask for a resume and tailor questions to it (optional)</option>
                  <option value="required">Require a resume and tailor questions to it</option>
                  <option value="off">Don&apos;t ask for a resume</option>
                </select>
                <div className="hint">Applies to candidates who join from now on. Tailoring changes only the example a question is about, never the criteria or rubric.</div>
              </div>
              </div>
              {(Object.keys(edit).length > 0 || facts !== null || resumeMode !== null) && <div><button className="btn primary" onClick={save}>Save changes</button></div>}
            </div>
          </div>
          {scored.length > 0 && (
            <div className="card">
              <div className="row between wrapflex">
                <div><h2>Compare candidates</h2><p className="small" style={{ margin: 0 }}>Same criteria, same 1 to 4 scale, sorted by the weighted score. Click a row for the evidence.</p></div>
                <button className="btn sm" onClick={exportCsv}>Download as CSV</button>
              </div>
              <div style={{ overflowX: "auto" }}>
                <table style={{ marginTop: 10 }}>
                  <thead><tr><th>Candidate</th>{iv.criteria.map((c: any) => <th key={c.id} className="num" title={c.description}>{c.name}{c.must_have ? " *" : ""}</th>)}<th className="num">Overall</th><th>AI</th><th>You</th></tr></thead>
                  <tbody>
                    {scored.map((x: any) => (
                      <tr key={x.id} className="click" onClick={() => router.push(`/recruiter/sessions/${x.id}`)}>
                        <td>{x.name}</td>
                        {iv.criteria.map((c: any) => {
                          const v = x.scores?.[c.id];
                          return <td key={c.id} className="num" style={{ background: v == null ? undefined : `color-mix(in srgb, var(--cand) ${v * 18}%, transparent)` }}>{v ?? <span className="dim" title="not reached">–</span>}</td>;
                        })}
                        <td className="num"><b>{x.overall ?? "–"}</b></td>
                        <td><span className={`pill ${x.recommendation}`}>{x.recommendation}</span></td>
                        <td>{x.decision || <span className="dim">–</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="small dim" style={{ margin: "8px 0 0" }}>* must-have. A dash means the topic was not reached, which never counts against the candidate.</p>
            </div>
          )}
        </main>
      </Gate>
    </>
  );
}
