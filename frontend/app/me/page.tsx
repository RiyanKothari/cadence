"use client";
// The candidate's own page: the profile every application uses, and where each application stands.
import { LANGS, langList, langName } from "@/lib/langs";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import CandNav from "@/components/CandNav";
import { API, api, candToken } from "@/lib/api";

const KEYS: [string, string, string][] = [["degree", "Degree", "B.Tech Computer Science"], ["institution", "Institution", ""], ["year", "Year", "2027"],
  ["score", "CGPA / %", ""], ["coursework", "Relevant coursework", "Databases, operating systems"], ["achievements", "Achievements", "Hackathons, ranks, papers"]];

export default function Me() {
  const router = useRouter();
  const [me, setMe] = useState<any>(null);
  const [apps, setApps] = useState<any[]>([]);
  const [saved, setSaved] = useState("");
  const [err, setErr] = useState("");
  const [uploading, setUploading] = useState(false);
  useEffect(() => {
    if (!candToken()) { router.push("/account?next=/me"); return; }
    api("/api/me", { cand: true }).then(setMe).catch(() => router.push("/account?next=/me"));
    api("/api/me/applications", { cand: true }).then(setApps).catch(() => {});
  }, []);
  if (!me) return <><CandNav /><main className="wrap" style={{ paddingTop: 36 }}><p className="dim">Loading…</p></main></>;
  const setA = (k: string, v: string) => setMe({ ...me, academics: { ...me.academics, [k]: v } });
  const toggleLang = (c: string) => setMe({ ...me, languages: me.languages.includes(c) ? me.languages.filter((x: string) => x !== c) : [...me.languages, c] });
  async function save() {
    setErr("");
    try {
      setMe(await api("/api/me", { method: "PUT", cand: true, body: JSON.stringify({ name: me.name, academics: me.academics, languages: me.languages }) }));
      setSaved("Saved.");
      setTimeout(() => setSaved(""), 1800);
    } catch (e: any) { setErr(e?.message || "Couldn't save."); }
  }
  async function upload(file: File) {
    setErr("");
    setUploading(true);
    const fd = new FormData();
    fd.append("file", file);
    const r = await fetch(`${API}/api/me/resume`, { method: "POST", body: fd, headers: { Authorization: `Bearer ${candToken()}` } });
    const d = await r.json().catch(() => ({}));
    setUploading(false);
    if (r.ok) setMe(d); else setErr(typeof d.detail === "string" ? d.detail : "That file couldn't be read.");
  }
  // What's still missing, so the first interview is tailored rather than generic.
  const todo = [!me.resume_words && "your resume (Maya tailors questions to it)", !me.languages.length && "the languages you're comfortable in",
    !me.academics?.degree && "your degree"].filter(Boolean) as string[];
  const STEP: Record<string, string> = { created: "Interview not started", consented: "Interview not started", live: "Interview in progress",
    completed: "Interview done · with the hiring team", abandoned: "Ended early · with the hiring team", withdrawn: "Withdrawn" };
  const DEC: Record<string, [string, string]> = { "moving forward": ["good", "Moving forward"], "not moving forward": ["bad", "Not moving forward"] };
  return (
    <>
      <CandNav />
      <main className="wrap stack" style={{ paddingTop: 36, paddingBottom: 64 }}>
        <h1 style={{ fontSize: 36 }}>Hi {me.name.split(" ")[0]}</h1>
        {todo.length > 0 && <div className="notice warn" role="status">Before your next interview, add {todo.join(", ")}.</div>}
        <div className="split">
          <section className="card stack">
            <div className="row between"><h2>Your applications</h2><Link className="btn sm" href="/jobs">Find roles</Link></div>
            {!apps.length && <p className="small" style={{ margin: 0 }}>None yet. <Link href="/jobs">Browse open roles</Link>, or <Link href="/practice">practise first</Link>.</p>}
            {apps.map((a) => (
              <div key={a.token} className="row between wrapflex" style={{ borderTop: "1px solid var(--line)", paddingTop: 10 }}>
                <div><b>{a.title}</b> <span className="small dim">{a.company}</span>
                  <div className="small" style={{ marginTop: 3 }}>{a.outcome && DEC[a.outcome] ? <span className={`pill ${DEC[a.outcome][0]}`}>{DEC[a.outcome][1]}</span>
                    : a.outcome ? `Decided: ${a.outcome}` : STEP[a.status] || a.step}</div></div>
                <Link className={`btn sm ${a.status === "created" || a.status === "consented" || a.status === "live" ? "primary" : ""}`} href={`/s/${a.token}`}>
                  {a.status === "created" || a.status === "consented" ? "Start the interview" : a.status === "live" ? "Continue" : "See your record"}</Link>
              </div>
            ))}
          </section>
          <section className="card stack">
            <h2>Your profile</h2>
            <p className="small" style={{ margin: 0 }}>Used for every application. Only your experience reaches the interviewer; contact details are ignored.</p>
            <div><label htmlFor="nm">Name</label><input id="nm" value={me.name} onChange={(e) => setMe({ ...me, name: e.target.value })} /></div>
            <div>
              <label>Languages you&apos;re comfortable interviewing in</label>
              <div className="row wrapflex" style={{ gap: "8px 18px" }}>{LANGS.map(([c, l]) => (
                <label key={c} className="check small"><input type="checkbox" checked={me.languages.includes(c)} onChange={() => toggleLang(c)} /> {l}</label>))}</div>
            </div>
            <div className="grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
              {KEYS.map(([k, l, ph]) => <div key={k}><label htmlFor={`a-${k}`}>{l}</label><input id={`a-${k}`} placeholder={ph} value={me.academics[k] || ""} onChange={(e) => setA(k, e.target.value)} /></div>)}
            </div>
            <div>
              <label htmlFor="cv">Resume {me.resume_name && <span className="dim">· {me.resume_name}, {me.resume_words} words</span>}</label>
              <input id="cv" type="file" disabled={uploading} accept=".pdf,.docx,.txt,application/pdf" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
              {uploading && <div className="hint" role="status">Reading your resume…</div>}
              {!uploading && me.resume_words > 0 && <div className="hint">Saved. Maya will ask about your own projects, using the same criteria as everyone else.</div>}
            </div>
            {err && <p className="err" role="alert">{err}</p>}
            <div className="row"><button className="btn primary" onClick={save}>Save profile</button><span className="small dim" role="status">{saved}</span></div>
          </section>
        </div>
      </main>
    </>
  );
}
