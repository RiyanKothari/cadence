"use client";
import { LANGS, langList, langName } from "@/lib/langs";
import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api } from "@/lib/api";
import Brand from "@/components/Brand";
import ResumeStep from "@/components/ResumeStep";

export default function Join() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const [info, setInfo] = useState<any>(null);
  const [name, setName] = useState("");
  const [err, setErr] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<string | null>(null);   // joined, now offering the resume step

  useEffect(() => {
    api(`/api/join/${slug}`).then(setInfo).catch(() => setErr("This interview link is not valid."));
    setSaved(localStorage.getItem(`cadence:join:${slug}`));
  }, [slug]);

  async function start() {
    setBusy(true);
    try {
      const { token } = await api(`/api/join/${slug}`, { method: "POST", body: JSON.stringify({ name }) });
      localStorage.setItem(`cadence:join:${slug}`, token);
      router.push(`/s/${token}`);   // language, resume and consent are all asked there, in that order
    } catch (e: any) {
      setErr(e?.status === 422 || e?.status === 410 ? (e.message || "Please enter your name.") : "Could not start. Please try again.");
      setBusy(false);
    }
  }

  return (
    <main className="narrow" style={{ paddingTop: "8vh", paddingBottom: 64 }}>
      <Brand />
      <div style={{ height: 28 }} />
      {!info && !err && <p className="dim">Loading the interview…</p>}
      {err && !info && (<><h1 style={{ fontSize: 34 }}>This interview link isn&apos;t working.</h1><p style={{ marginTop: 12 }}>Please use the exact link from your invitation, or ask the person who sent it for a new one.</p></>)}
      {pending && <ResumeStep token={pending} required={info?.resume_mode === "required"} onDone={() => router.push(`/s/${pending}`)} />}
      {info && !pending && (
        <div className="stack fade-in">
          <h1 style={{ fontSize: 40 }}>{info.title}</h1>
          <p>
            A {info.duration_min}-minute spoken conversation with Maya, an AI interviewer{info.language && info.language !== "en-IN" ? `, in ${langName(info.language)}` : ""}.
            Find a quiet spot and, if you can, use headphones. You will be asked for consent before anything is recorded.
          </p>
          {saved && (
            <div className="notice row between">
              <span>You already started this interview on this device.</span>
              <button className="btn sm" onClick={() => router.push(`/s/${saved}`)}>Resume it</button>
            </div>
          )}
          {info.is_open === false && !saved && <div className="notice" role="status">This interview is no longer taking new candidates. If you were invited and think this is a mistake, contact the person who sent you the link.</div>}
          {info.is_open !== false && <>
          <div>
            <label htmlFor="name">Your name, as the hiring team knows you</label>
            <input id="name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Full name" onKeyDown={(e) => e.key === "Enter" && name.trim() && start()} />
          </div>
          {err && <p className="err">{err}</p>}
          <button className="btn primary lg" disabled={!name.trim() || busy} onClick={start}>{busy ? "Opening…" : "Continue to consent"}</button>
          <p className="small dim">Your name is shown to the hiring team. It is never shown to the AI that evaluates your answers.</p>
          </>}
        </div>
      )}
    </main>
  );
}
