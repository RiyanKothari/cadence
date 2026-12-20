"use client";
import { LANGS, langList, langName } from "@/lib/langs";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import Nav from "@/components/Nav";
import Gate from "@/components/Gate";
import { api } from "@/lib/api";

type Crit = { name: string; description: string; weight: number; must_have: boolean };

function Create({ onDone }: { onDone: (id: string) => void }) {
  const [title, setTitle] = useState("");
  const [jd, setJd] = useState("");
  const [facts, setFacts] = useState("");
  const [company, setCompany] = useState("");
  const [posted, setPosted] = useState(true);
  const [proctoring, setProctoring] = useState("camera");
  const [anyLang, setAnyLang] = useState(true);
  const [offered, setOffered] = useState<string[]>(LANGS.map(([c]) => c));
  const [resumeMode, setResumeMode] = useState("optional");
  const [lang, setLang] = useState("en-IN");
  const [dur, setDur] = useState(12);
  const [crit, setCrit] = useState<Crit[]>([]);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [critSource, setCritSource] = useState("");

  async function suggest() {
    setBusy("suggest");
    setErr("");
    try {
      const r = await api("/api/criteria/suggest", { method: "POST", admin: true, body: JSON.stringify({ title, job_description: jd }) });
      setCrit(r.criteria);
      setCritSource(r.source || "");
    }
    catch { setErr("Could not suggest criteria."); }
    setBusy("");
  }
  async function create() {
    setBusy("create");
    try {
      const iv = await api("/api/interviews", { method: "POST", admin: true, body: JSON.stringify({ title, job_description: jd, language: lang, duration_min: dur, criteria: crit, role_facts: facts, resume_mode: resumeMode, languages: anyLang ? [lang, ...offered.filter((c) => c !== lang)] : [lang], company, posted, proctoring }) });
      onDone(iv.id);
    } catch (e: any) { setErr(`Could not create the interview: ${e?.message || "the server refused it"}.`); setBusy(""); }
  }
  const set = (i: number, k: keyof Crit, v: any) => setCrit(crit.map((c, j) => (j === i ? { ...c, [k]: v } : c)));

  return (
    <div className="card stack fade-in">
      <div><h2>New interview</h2><p className="small" style={{ margin: "4px 0 0" }}>One link for every candidate. Maya writes a question plan from the role and criteria; you can edit it before sharing.</p></div>
      <div className="grid g3">
        <div style={{ gridColumn: "span 2" }}><label htmlFor="role">Role</label><input id="role" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Backend Engineer Intern" /></div>
        <div className="grid g2">
          <div><label htmlFor="lang">Language</label><select id="lang" value={lang} onChange={(e) => setLang(e.target.value)}>{LANGS.map(([c, l]) => <option key={c} value={c}>{l}</option>)}</select></div>
          <div><label htmlFor="minutes">Minutes</label><input id="minutes" type="number" min={5} max={45} value={dur} onChange={(e) => setDur(+e.target.value)} /></div>
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "1fr 1fr", alignItems: "end" }}>
        <div><label htmlFor="company">Company</label><input id="company" value={company} onChange={(e) => setCompany(e.target.value)} placeholder="Shown to candidates on the job board" /></div>
        <label className="check small"><input type="checkbox" checked={posted} onChange={(e) => setPosted(e.target.checked)} /> List it on the candidate job board (candidates sign in and apply)</label>
      </div>
      <div>
        <label htmlFor="proctoring">Proctoring</label>
        <select id="proctoring" value={proctoring} onChange={(e) => setProctoring(e.target.value)}>
          <option value="camera">Camera and screen: face, gaze, phone and other people in view; tabs, displays, typing</option>
          <option value="basic">Screen only: tabs, displays, full screen, typing</option>
          <option value="off">Off</option>
        </select>
        <div className="hint">Runs on the candidate&apos;s device; no video is recorded. Findings are notes for you, never a score.</div>
      </div>
      <div>
        <label className="check small"><input type="checkbox" checked={anyLang} onChange={(e) => setAnyLang(e.target.checked)} /> Let each candidate choose their language at the start (same topics and scoring in every language)</label>
        {anyLang && (
          <div className="row wrapflex" role="group" aria-label="Languages offered" style={{ gap: 12, marginTop: 6 }}>
            {LANGS.map(([c, l]) => (
              <label key={c} className="check small"><input type="checkbox" checked={c === lang || offered.includes(c)} disabled={c === lang}
                onChange={() => setOffered(offered.includes(c) ? offered.filter((x) => x !== c) : [...offered, c])} /> {l}</label>
            ))}
          </div>
        )}
      </div>
      <div><label htmlFor="jd">Job description (optional, used to suggest criteria and questions)</label><textarea id="jd" className="autogrow" value={jd} onChange={(e) => setJd(e.target.value)} /></div>
      <div>
        <label htmlFor="resume-mode">Candidate resumes</label>
        <select id="resume-mode" value={resumeMode} onChange={(e) => setResumeMode(e.target.value)}>
          <option value="optional">Ask for a resume and tailor questions to it (optional for the candidate)</option>
          <option value="required">Require a resume and tailor questions to it</option>
          <option value="off">Don&apos;t ask for a resume; same wording for everyone</option>
        </select>
        <div className="hint">Tailoring changes only the example each question is about. The criteria, rubric and difficulty stay the same for every candidate.</div>
      </div>
      <div><label htmlFor="facts">Role facts Maya may share (optional, one per line)</label>
        <textarea id="facts" className="autogrow" value={facts} onChange={(e) => setFacts(e.target.value)} placeholder={"The role is hybrid, three days a week in the Bengaluru office.\nShortlisted candidates have one live technical round within a week."} />
        <div className="hint">At the end, candidates can ask about the role. Maya answers only with these lines, word for word; anything else (and pay, unless you list it) is passed to you rather than guessed.</div></div>
      <div className="row between">
        <label style={{ margin: 0 }}>Evaluation criteria</label>
        <div className="row">
          <button className="btn sm" disabled={!title || !!busy} onClick={suggest}>{busy === "suggest" ? "Thinking…" : "Suggest from the role"}</button>
          <button className="btn sm" onClick={() => setCrit([...crit, { name: "", description: "", weight: 3, must_have: false }])}>Add criterion</button>
        </div>
      </div>
      {crit.map((c, i) => (
        <div key={i} className="grid" style={{ gridTemplateColumns: "1.2fr 2fr 112px 112px 80px", alignItems: "center" }}>
          <input aria-label={`Criterion ${i + 1} name`} value={c.name} onChange={(e) => set(i, "name", e.target.value)} placeholder="Criterion" />
          <input aria-label={`Criterion ${i + 1}: what good looks like`} value={c.description} onChange={(e) => set(i, "description", e.target.value)} placeholder="What good looks like" />
          <select aria-label={`Criterion ${i + 1} weight`} value={c.weight} onChange={(e) => set(i, "weight", +e.target.value)}>{[1, 2, 3, 4, 5].map((w) => <option key={w} value={w}>weight {w}</option>)}</select>
          <label className="check small"><input type="checkbox" checked={c.must_have} onChange={(e) => set(i, "must_have", e.target.checked)} /> must-have</label>
          <button className="btn sm ghost" aria-label={`Remove ${c.name || "criterion"}`} onClick={() => setCrit(crit.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      {crit.length > 0 && critSource === "model" && <p className="small dim" style={{ margin: 0 }}>Written by Evon for this role and job description. Edit anything before you create the link.</p>}
      {crit.length > 0 && critSource === "default" && <div className="notice warn">The language model didn&apos;t answer, so these are Cadence&apos;s general criteria, not ones written for this role. Edit them, or try again in a minute.</div>}
      {!crit.length && <p className="small dim" style={{ margin: 0 }}>Leave empty and Cadence will propose criteria from the role.</p>}
      <div className="row">
        <button className="btn primary" disabled={!title || !!busy} onClick={create}>{busy === "create" ? "Writing the question plan…" : "Create interview link"}</button>
        {err && <span className="err">{err}</span>}
      </div>
    </div>
  );
}

const REC: Record<string, string> = { advance: "Advance", review: "Review", reject: "Reject" };
const ago = (iso: string) => {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
};

// Finished interviews, newest first. Undecided ones are the recruiter's to-do list; decided ones stay visible below them.
function Inbox() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [showAll, setShowAll] = useState(false);
  useEffect(() => {
    const load = () => api("/api/inbox", { admin: true }).then(setRows).catch(() => setRows([]));
    load();
    const t = setInterval(load, 15000);   // an evaluation finishing a minute after the call shows up without a reload
    return () => clearInterval(t);
  }, []);
  if (!rows || !rows.length) return null;
  const open = rows.filter((r) => !r.decision);
  const list = showAll ? rows : open.slice(0, 8);
  return (
    <section className="card stack" aria-labelledby="inbox-h">
      <div className="row between">
        <div><h2 id="inbox-h">{open.length ? `Waiting for your decision · ${open.length}` : "All caught up"}</h2>
          <p className="small" style={{ margin: "2px 0 0" }}>Finished interviews. Maya recommends; you decide.</p></div>
        {rows.length > open.length && <button className="btn sm ghost" onClick={() => setShowAll(!showAll)}>{showAll ? "Only undecided" : `Show decided too (${rows.length - open.length})`}</button>}
      </div>
      {!list.length && <p className="small dim" style={{ margin: 0 }}>Every finished interview has a decision.</p>}
      {!!list.length && (
        <table>
          <thead><tr><th>Candidate</th><th>Role</th><th>Maya&apos;s read</th><th>Decision</th><th className="num">Finished</th></tr></thead>
          <tbody>
            {list.map((r) => (
              <tr key={r.id} className="click" onClick={() => (window.location.href = `/recruiter/sessions/${r.id}`)}>
                <td><Link href={`/recruiter/sessions/${r.id}`}><b>{r.name || "Candidate"}</b></Link>
                  {r.status === "abandoned" && <span className="small dim"> · ended early</span>}
                  {r.flags > 0 && <span className="pill warn" style={{ marginLeft: 6 }}>{r.flags} note{r.flags > 1 ? "s" : ""}</span>}</td>
                <td className="muted">{r.role}</td>
                <td style={{ whiteSpace: "nowrap" }}>{r.recommendation ? <><span className={`pill ${r.recommendation}`}>{REC[r.recommendation] || r.recommendation}</span>
                  {r.overall != null && <span className="small dim"> {Number(r.overall).toFixed(1)}/4</span>}</>
                  : <span className="small dim">{r.evaluation === "failed" ? "Couldn't score; read it yourself" : "Scoring…"}</span>}</td>
                <td>{r.decision ? <span className={`pill ${r.decision}`}>{r.decision[0].toUpperCase() + r.decision.slice(1)}</span> : <span className="small" style={{ color: "var(--warn)", fontWeight: 600 }}>To decide</span>}</td>
                <td className="num small muted">{ago(r.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export default function Recruiter() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [creating, setCreating] = useState(false);
  const router = useRouter();
  useEffect(() => { api("/api/interviews", { admin: true }).then(setRows).catch(() => setRows([])); }, []);
  return (
    <>
      <Nav />
      <Gate>
        <main className="wrap stack" style={{ paddingBottom: 56 }}>
          <div className="row between page-head">
            <div><h1 style={{ fontSize: 36 }}>Interviews</h1><p className="small">Each interview is one role with one shareable link.</p></div>
            <button className="btn primary" onClick={() => setCreating(!creating)}>{creating ? "Cancel" : "New interview"}</button>
          </div>
          {creating && <Create onDone={(id) => router.push(`/recruiter/interviews/${id}`)} />}
          {!creating && <Inbox />}
          <h2 style={{ margin: "8px 0 -4px" }}>Roles</h2>
          <div className="card" style={{ padding: "6px 18px" }}>
            <table>
              <thead><tr><th>Role</th><th>Language</th><th>Length</th><th>Criteria</th><th className="num">Candidates</th></tr></thead>
              <tbody>
                {(rows || []).map((r) => (
                  <tr key={r.id} className="click" onClick={() => router.push(`/recruiter/interviews/${r.id}`)}>
                    <td><Link href={`/recruiter/interviews/${r.id}`}>{r.title}</Link></td>
                    <td className="muted">{langName(r.language)}</td>
                    <td className="muted">{r.duration_min} min</td>
                    <td className="muted">{r.criteria.map((c: any) => c.name).join(", ")}</td>
                    <td className="num">{r.candidates}</td>
                  </tr>
                ))}
                {!rows && <tr><td colSpan={5} className="dim">Loading interviews…</td></tr>}
                {rows && !rows.length && <tr><td colSpan={5} className="dim">No interviews yet. Create one to get a link you can send to candidates.</td></tr>}
              </tbody>
            </table>
          </div>
        </main>
      </Gate>
    </>
  );
}
