"use client";
import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { api, fmtTime } from "@/lib/api";
import { Line, Phase, VoiceClient, micCheck } from "@/lib/voice";
import Orb from "@/components/Orb";
import Receipt from "@/components/Receipt";

type Stage = "loading" | "consent" | "check" | "live" | "done" | "error";

const PHASE_LABEL: Record<Phase, string> = {
  connecting: "Connecting", speaking: "Maya is speaking", listening: "Listening", thinking: "Thinking",
  reconnecting: "Reconnecting. Your interview is saved", ended: "Interview complete", blocked: "Interview paused",
};

export default function Room() {
  const { token } = useParams<{ token: string }>();
  const chaos = useSearchParams().get("chaos") === "1";
  const [s, setS] = useState<any>(null);
  const [stage, setStage] = useState<Stage>("loading");
  const [agree, setAgree] = useState(false);
  const [mic, setMic] = useState(0);
  const [micErr, setMicErr] = useState("");
  const [phase, setPhase] = useState<Phase>("connecting");
  const [lines, setLines] = useState<Line[]>([]);
  const [remaining, setRemaining] = useState(0);
  const [prog, setProg] = useState<[number, number]>([0, 0]);
  const [note, setNote] = useState<{ text: string; level: string } | null>(null);
  const [lat, setLat] = useState<number[]>([]);
  const [showAll, setShowAll] = useState(false);
  const levels = useRef({ mic: 0, ai: 0 });
  const client = useRef<VoiceClient | null>(null);
  const stopCheck = useRef<null | (() => void)>(null);
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api(`/api/s/${token}`).then((d) => {
      setS(d);
      setRemaining(d.remaining_s);
      if (d.status === "completed" || d.status === "abandoned" || d.status === "withdrawn") setStage("done");
      else setStage(d.consented ? "check" : "consent");
    }).catch(() => setStage("error"));
    return () => { client.current?.stop(); stopCheck.current?.(); };
  }, [token]);

  useEffect(() => {
    if (stage !== "check") return;
    micCheck(setMic).then((f) => (stopCheck.current = f)).catch(() => setMicErr("Microphone blocked. Allow microphone access in your browser's address bar, then reload."));
    return () => stopCheck.current?.();
  }, [stage]);

  useEffect(() => { scroller.current?.scrollTo({ top: 1e9, behavior: "smooth" }); }, [lines]);

  async function consent() {
    await api(`/api/s/${token}/consent`, { method: "POST", body: JSON.stringify({ agree: true, version: s.consent.version }) });
    setStage("check");
  }

  async function begin() {
    stopCheck.current?.();
    setStage("live");
    const c = new VoiceClient(token, {
      phase: setPhase, lines: setLines, clock: (_e, r) => setRemaining(r), progress: (a, b) => setProg([a, b]),
      level: (m, a) => (levels.current = { mic: m, ai: a }),
      notice: (text, level) => { setNote({ text, level }); setTimeout(() => setNote(null), 6000); },
      latency: (ms) => setLat((l) => [...l.slice(-19), ms]),
      ended: () => setTimeout(() => setStage("done"), 1200),
    });
    client.current = c;
    try { await c.start(); } catch { setMicErr("Could not open the microphone."); }
  }

  if (stage === "loading") return <main className="wrap" style={{ paddingTop: "20vh" }}><p>Loading…</p></main>;
  if (stage === "error") return <main className="wrap" style={{ paddingTop: "20vh" }}><h2>This interview link is not valid.</h2></main>;

  if (stage === "consent")
    return (
      <main className="wrap fade-in" style={{ maxWidth: 640, paddingTop: "10vh" }}>
        <div className="brand" style={{ marginBottom: 32 }}><i />Cadence</div>
        <div className="tiny">Before we start</div>
        <h1 style={{ fontSize: 40, margin: "8px 0 18px" }}>You will be speaking with an AI.</h1>
        <div className="card stack">
          {s.consent.text.map((t: string, i: number) => (
            <div key={i} className="row" style={{ alignItems: "flex-start" }}>
              <span className="pill violet" style={{ minWidth: 26, justifyContent: "center" }}>{i + 1}</span>
              <span style={{ lineHeight: 1.55 }}>{t}</span>
            </div>
          ))}
        </div>
        {s.assessed_on?.length > 0 && (
          <div className="card" style={{ marginTop: 14 }}>
            <div className="tiny" style={{ marginBottom: 8 }}>What you will be assessed on</div>
            {s.assessed_on.map((c: any, i: number) => (
              <div key={i} style={{ padding: "4px 0" }}><b>{c.name}</b> <span className="dim">· {c.description}</span></div>
            ))}
            <div className="small dim" style={{ marginTop: 8 }}>Only what you say counts. Accent, speed, pauses and how you sound do not.</div>
          </div>
        )}
        <label className="row" style={{ marginTop: 14, fontSize: 14, cursor: "pointer", alignItems: "flex-start" }}>
          <input type="checkbox" checked={!!s.accommodation} onChange={async (e) => {
            const v = e.target.checked;
            await api(`/api/s/${token}/prefs`, { method: "POST", body: JSON.stringify({ accommodation: v }) });
            setS({ ...s, accommodation: v });
          }} />
          <span>I'd like more time: longer pauses before Maya replies, 25% more time overall, and she won't talk over me. Useful if you stammer, think aloud, or are speaking in a second language. It is not shown as a mark against you.</span>
        </label>
        <label className="row" style={{ marginTop: 22, color: "var(--ink)", fontSize: 15, cursor: "pointer" }}>
          <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
          I understand I am talking to an AI, and I agree to be recorded for this interview.
        </label>
        <div className="row" style={{ marginTop: 18 }}>
          <button className="btn primary" disabled={!agree} onClick={consent}>I agree, continue</button>
          <span className="small dim">Nothing is recorded until you agree. Consent version {s.consent.version}.</span>
        </div>
        <div className="small" style={{ marginTop: 22 }}>
          {s.human_requested
            ? <span className="dim">You asked to speak with a person. The hiring team has been told and will contact you.</span>
            : <>Rather talk to a person? <a href="#" style={{ textDecoration: "underline", color: "var(--amber)" }} onClick={async (e) => { e.preventDefault(); await api(`/api/s/${token}/prefs`, { method: "POST", body: JSON.stringify({ human: true }) }); setS({ ...s, human_requested: true }); }}>Ask the hiring team for a human interview</a>. You can still do this one if you like; nothing counts against you either way.</>}
        </div>
      </main>
    );

  if (stage === "check")
    return (
      <main className="wrap fade-in" style={{ maxWidth: 640, paddingTop: "10vh" }}>
        <div className="brand" style={{ marginBottom: 32 }}><i />Cadence</div>
        <div className="tiny">Sound check</div>
        <h1 style={{ fontSize: 40, margin: "8px 0 18px" }}>{s.status === "live" ? `Welcome back, ${s.name.split(" ")[0]}.` : `Say something, ${s.name.split(" ")[0]}.`}</h1>
        {s.status === "live" && <p>Your interview was saved exactly where it stopped, and the clock was paused while you were away. Check your mic and carry on.</p>}
        <div className="card stack">
          <div className="bar" style={{ height: 12 }}><i style={{ width: `${Math.round(mic * 100)}%`, transition: "width .08s" }} /></div>
          {micErr ? <p className="err">{micErr}</p> : <p className="small">{mic > 0.08 ? "We can hear you." : "Waiting to hear you…"}</p>}
          <ul className="small muted" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.8 }}>
            <li>Headphones help Maya hear you, not herself.</li>
            <li>You can interrupt Maya at any time, just start talking.</li>
            <li>Ask her to repeat or rephrase whenever you need. That never counts against you.</li>
            <li>If your connection drops, reopen this page. You will continue where you left off.</li>
          </ul>
        </div>
        <div className="row" style={{ marginTop: 18 }}>
          <button className="btn primary" onClick={begin} disabled={!!micErr}>{s.status === "live" ? "Resume the interview" : "Start the interview"}</button>
          <span className="small dim">{s.duration_min} minutes · {s.title}</span>
        </div>
      </main>
    );

  if (stage === "done")
    return (
      <main className="wrap fade-in" style={{ maxWidth: 640, paddingTop: "16vh", textAlign: "center" }}>
        <div className="brand" style={{ justifyContent: "center", marginBottom: 32 }}><i />Cadence</div>
        <h1 style={{ fontSize: 44 }}>Thank you.</h1>
        <p>Your interview is complete. A member of the hiring team will review the conversation and get back to you.</p>
        <Receipt token={token} />
      </main>
    );

  const visible = showAll ? lines : lines.slice(-3);
  const p50 = lat.length ? [...lat].sort((a, b) => a - b)[Math.floor(lat.length / 2)] : null;
  return (
    <main style={{ height: "100vh", display: "grid", gridTemplateRows: "auto 1fr auto" }}>
      <header className="wrap nav" style={{ width: "100%" }}>
        <div className="row">
          <div className="brand"><i />Cadence</div>
          <span className="dim small">{s.title}</span>
        </div>
        <div className="row">
          {prog[1] > 0 && (
            <div className="row" style={{ gap: 5 }} title="Topics">
              {Array.from({ length: prog[1] }).map((_, i) => (
                <span key={i} style={{ width: 22, height: 4, borderRadius: 4, background: i < prog[0] ? "var(--amber)" : "var(--line)" }} />
              ))}
            </div>
          )}
          <span className="pill mono">{fmtTime(remaining)} left</span>
        </div>
      </header>

      <section style={{ display: "grid", gridTemplateColumns: "1fr", placeItems: "center", position: "relative", minHeight: 0 }}>
        <div style={{ width: "min(56vh, 90vw)", height: "min(56vh, 90vw)" }}><Orb phase={phase} levels={levels} /></div>
        <div style={{ position: "absolute", top: "6%", textAlign: "center" }}>
          <span className={`pill ${phase === "reconnecting" ? "warn" : phase === "listening" ? "live" : "violet"}`}>
            <span className="dot pulse" />{PHASE_LABEL[phase]}
          </span>
        </div>
        {note && <div className={`notice ${note.level === "warn" ? "warn" : ""}`} style={{ position: "absolute", bottom: 10 }}>{note.text}</div>}
      </section>

      <footer className="wrap" style={{ width: "100%", paddingBottom: 22 }}>
        <div ref={scroller} className="card" style={{ maxHeight: showAll ? "38vh" : 190, overflow: "auto", padding: "14px 18px" }}>
          {visible.map((l, i) => (
            <div key={i} className="fade-in" style={{ display: "flex", gap: 12, padding: "5px 0", opacity: i < visible.length - 2 && !showAll ? 0.55 : 1 }}>
              <span className="tiny" style={{ minWidth: 44, paddingTop: 3, color: l.role === "ai" ? "var(--amber)" : "var(--blue)" }}>{l.role === "ai" ? "Maya" : "You"}</span>
              <span style={{ fontFamily: l.role === "ai" ? "var(--serif)" : "var(--sans)", fontSize: l.role === "ai" ? 17 : 15, lineHeight: 1.5 }}>
                {l.text}{l.interrupted && <span className="dim small"> (you cut in here)</span>}
              </span>
            </div>
          ))}
          {!lines.length && <span className="dim">Maya will start in a moment…</span>}
        </div>
        <div className="row between" style={{ marginTop: 12 }}>
          <div className="row small dim">
            <button className="btn ghost sm" onClick={() => setShowAll(!showAll)}>{showAll ? "Less" : "Full transcript"}</button>
            {p50 !== null && <span title="Median time from the end of your answer to Maya's first word">reply time {(p50 / 1000).toFixed(1)} s</span>}
          </div>
          <div className="row">
            {chaos && (
              <>
                <span className="pill bad">chaos</span>
                <button className="btn sm danger" onClick={() => client.current?.simulateDrop()}>Drop connection</button>
                <button className="btn sm danger" onClick={() => location.reload()}>Refresh tab</button>
              </>
            )}
            <button className="btn sm danger" onClick={() => confirm("End the interview now? You can't restart it.") && client.current?.endInterview()}>End interview</button>
          </div>
        </div>
      </footer>
    </main>
  );
}
