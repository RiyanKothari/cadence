"use client";
// Set up your own practice interview: your resume and academics, the job you're applying for, the language.
// Maya opens with your introduction, then moves into the job's technical and behavioural topics, and the report
// afterwards shows which of your own talking points you made and how you spoke.
import { useState } from "react";
import { useRouter } from "next/navigation";
import Brand from "@/components/Brand";
import { API } from "@/lib/api";

export default function Practice() {
  const router = useRouter();
  const [f, setF] = useState({ name: "", role: "", job_text: "", language: "en-IN", minutes: "12", focus: "balanced",
    degree: "", institution: "", year: "", score: "", coursework: "", achievements: "", resume_text: "" });
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<"file" | "paste">("file");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (k: keyof typeof f) => (e: any) => setF({ ...f, [k]: e.target.value });
  const hasResume = mode === "file" ? !!file : f.resume_text.trim().split(/\s+/).length >= 30;
  const ready = f.name.trim() && f.role.trim().length >= 2 && hasResume && !busy;

  async function go() {
    setBusy(true);
    setErr("");
    const fd = new FormData();
    Object.entries(f).forEach(([k, v]) => { if (k !== "resume_text" || mode === "paste") fd.append(k, v); });
    if (mode === "file" && file) fd.append("file", file);
    try {
      const r = await fetch(`${API}/api/practice`, { method: "POST", body: fd });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : Array.isArray(d.detail) ? String(d.detail[0]?.msg || "").replace(/^Value error, /, "") : "");
      router.push(`/s/${d.token}`);
    } catch (e: any) {
      setErr(e?.message || "That didn't go through. Check your connection and try again.");
      setBusy(false);
    }
  }

  return (
    <main className="narrow" style={{ paddingTop: "6vh", paddingBottom: 72 }}>
      <Brand />
      <h1 style={{ fontSize: 40, margin: "26px 0 8px" }}>Practise the interview for the job you want.</h1>
      <p>Give Maya your resume, your academics and the job posting. She opens by asking you to introduce yourself, then asks the
        technical and job-based questions that posting calls for, with real follow-ups. Afterwards you see your scores, which of your
        own talking points you made, and how you spoke. English or Hindi.</p>

      <div className="stack" style={{ marginTop: 24 }}>
        <section className="card stack">
          <h2>You and the job</h2>
          <div className="grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
            <div><label htmlFor="name">Your name</label><input id="name" autoComplete="name" value={f.name} onChange={set("name")} /></div>
            <div><label htmlFor="role">Role you&apos;re applying for</label><input id="role" value={f.role} onChange={set("role")} placeholder="e.g. Backend Engineer Intern" /></div>
          </div>
          <div>
            <label htmlFor="job">The job posting or application questions (recommended)</label>
            <textarea id="job" value={f.job_text} onChange={set("job_text")} style={{ minHeight: 130 }}
              placeholder="Paste the job description, the skills it lists, or the questions from the application form." />
            <div className="hint">Maya chooses the topics from this, and answers questions about the role only from it.</div>
          </div>
          <div className="grid" style={{ gridTemplateColumns: "1fr 1fr 1fr" }}>
            <div><label htmlFor="lang">Language</label>
              <select id="lang" value={f.language} onChange={set("language")}><option value="en-IN">English</option><option value="hi-IN">Hindi / Hinglish</option></select></div>
            <div><label htmlFor="minutes">Length</label>
              <select id="minutes" value={f.minutes} onChange={set("minutes")}><option value="8">8 minutes</option><option value="12">12 minutes</option><option value="18">18 minutes</option><option value="25">25 minutes</option></select></div>
            <div><label htmlFor="focus">Focus</label>
              <select id="focus" value={f.focus} onChange={set("focus")}><option value="balanced">Balanced</option><option value="technical">Mostly technical</option><option value="behavioural">Mostly behavioural</option></select></div>
          </div>
        </section>

        <section className="card stack">
          <h2>Academics</h2>
          <p className="small" style={{ margin: 0 }}>Optional. Maya uses this to open the conversation, and it counts as part of your resume.</p>
          <div className="grid" style={{ gridTemplateColumns: "1.4fr 1.4fr .7fr .8fr" }}>
            <div><label htmlFor="degree">Degree</label><input id="degree" value={f.degree} onChange={set("degree")} placeholder="B.Tech Computer Science" /></div>
            <div><label htmlFor="inst">Institution</label><input id="inst" value={f.institution} onChange={set("institution")} /></div>
            <div><label htmlFor="year">Year</label><input id="year" value={f.year} onChange={set("year")} placeholder="2027" /></div>
            <div><label htmlFor="score">CGPA / %</label><input id="score" value={f.score} onChange={set("score")} /></div>
          </div>
          <div><label htmlFor="course">Relevant coursework</label><input id="course" value={f.coursework} onChange={set("coursework")} placeholder="Operating systems, databases, distributed systems" /></div>
          <div><label htmlFor="ach">Achievements</label><input id="ach" value={f.achievements} onChange={set("achievements")} placeholder="Hackathon wins, papers, ranks, scholarships" /></div>
        </section>

        <section className="card stack">
          <h2>Resume</h2>
          <div className="row" role="tablist" aria-label="How to add your resume">
            <button role="tab" aria-selected={mode === "file"} className={`btn sm ${mode === "file" ? "on" : ""}`} onClick={() => setMode("file")}>Upload a file</button>
            <button role="tab" aria-selected={mode === "paste"} className={`btn sm ${mode === "paste" ? "on" : ""}`} onClick={() => setMode("paste")}>Paste the text</button>
          </div>
          {mode === "file" ? (
            <label className="panel" style={{ display: "block", padding: 20, borderStyle: "dashed", cursor: "pointer", fontWeight: 400 }}>
              <input type="file" accept=".pdf,.docx,.txt,application/pdf" style={{ display: "block", marginBottom: 8 }} onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <span className="small dim">PDF, Word (.docx) or text, up to 5 MB.{file ? ` Selected: ${file.name}` : ""}</span>
            </label>
          ) : (
            <textarea aria-label="Resume text" value={f.resume_text} onChange={set("resume_text")} style={{ minHeight: 170 }} placeholder="Paste your resume here" />
          )}
          <p className="small dim" style={{ margin: 0 }}>Only your experience is used; contact details, age, photo and similar are ignored. Every question
            is about something your resume actually says, and nothing from it is ever assumed.</p>
        </section>

        {err && <p className="err" role="alert">{err}</p>}
        <div className="row wrapflex">
          <button className="btn primary lg" disabled={!ready} onClick={go}>{busy ? "Maya is reading the job and your resume…" : "Build my practice interview"}</button>
          {!busy && !ready && <span className="small dim">Needs your name, the role, and a resume.</span>}
          {busy && <span className="small dim">About 20 seconds. You&apos;ll go straight to the consent page.</span>}
        </div>
      </div>
    </main>
  );
}
