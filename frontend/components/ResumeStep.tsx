"use client";
// The candidate's resume, before consent: a file or pasted text. Maya reads it so each question can be about their work.
import { useState } from "react";
import { api } from "@/lib/api";

export const resumeDecided = (token: string) => typeof window !== "undefined" && !!localStorage.getItem(`cadence:resume:${token}`);

export default function ResumeStep({ token, required, onDone }: { token: string; required: boolean; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [paste, setPaste] = useState("");
  const [mode, setMode] = useState<"file" | "paste">("file");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const decided = () => { try { localStorage.setItem(`cadence:resume:${token}`, "1"); } catch {} };
  const words = paste.trim() ? paste.trim().split(/\s+/).length : 0;
  const tooBig = !!file && file.size > 5 * 1024 * 1024;
  const ready = mode === "file" ? !!file && !tooBig : words >= 30;

  async function send() {
    setBusy(true); setErr("");
    const fd = new FormData();
    if (mode === "file" && file) fd.append("file", file);
    else fd.append("text", paste);
    try { await api(`/api/s/${token}/resume`, { method: "POST", body: fd }); decided(); onDone(); }
    catch (e: any) { setErr(e.message || "That didn't work. Try again, or paste the text."); setBusy(false); }
  }

  return (
    <section className="stack fade-in">
      <h1 style={{ fontSize: 36 }}>Add your resume</h1>
      <p>Maya reads it before you start, so her questions are about your own projects rather than generic ones.
        You&apos;re assessed on the same things as every other candidate; only the examples change.</p>
      <div className="row" role="tablist" style={{ gap: 6 }}>
        <button role="tab" aria-selected={mode === "file"} className={`btn sm ${mode === "file" ? "on" : ""}`} onClick={() => setMode("file")}>Upload a file</button>
        <button role="tab" aria-selected={mode === "paste"} className={`btn sm ${mode === "paste" ? "on" : ""}`} onClick={() => setMode("paste")}>Paste the text</button>
      </div>
      {mode === "file" ? (
        <label className="panel" style={{ display: "block", padding: 22, borderStyle: "dashed", cursor: "pointer", fontWeight: 400 }}>
          <input type="file" accept=".pdf,.docx,.txt,application/pdf" style={{ display: "block", marginBottom: 8 }}
            onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <span className="small dim">PDF, Word (.docx) or text, up to 5 MB.{file ? ` Selected: ${file.name}` : ""}</span>
          {tooBig && <span className="err small" role="alert" style={{ display: "block" }}>That file is over 5 MB. Try a PDF export, or paste the text instead.</span>}
        </label>
      ) : (
        <textarea value={paste} onChange={(e) => setPaste(e.target.value)} style={{ minHeight: 180 }} placeholder="Paste your resume here" aria-label="Resume text" aria-describedby="resume-count" />
      )}
      {mode === "paste" && words > 0 && words < 30 && <p id="resume-count" className="small dim" style={{ margin: 0 }}>{words} words so far; paste at least 30 so Maya has something to work with.</p>}
      <p className="small dim" style={{ margin: 0 }}>Only your experience is used; contact details, age, photo and similar are ignored. Your scores come
        from what you say in the interview, not from the resume itself. If something you say differs from it, Maya will simply ask which is right.</p>
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row wrapflex">
        <button className="btn primary lg" disabled={!ready || busy} onClick={send}>{busy ? "Reading…" : "Use this resume"}</button>
        {!required && <button className="btn ghost" onClick={() => { decided(); onDone(); }} disabled={busy}>Skip, ask me general questions</button>}
      </div>
    </section>
  );
}
