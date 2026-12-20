"use client";
import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { API, api, candToken, fmtTime } from "@/lib/api";
import { Line, Phase, VoiceClient, micCheck, recordSample } from "@/lib/voice";
import VoiceLine from "@/components/VoiceLine";
import Tape, { Seg, TapeKey } from "@/components/Tape";
import Brand from "@/components/Brand";
import Receipt from "@/components/Receipt";
import Feedback from "@/components/Feedback";
import ResumeStep, { resumeDecided } from "@/components/ResumeStep";
import PracticeReport from "@/components/PracticeReport";
import LanguageStep from "@/components/LanguageStep";
import { Proctor, type ProctorView } from "@/lib/proctor";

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
  const [consentErr, setConsentErr] = useState("");
  const [agree, setAgree] = useState(false);
  const [mic, setMic] = useState(0);
  const [micErr, setMicErr] = useState("");
  const [micTry, setMicTry] = useState(0);
  const proctor = useRef<Proctor | null>(null);
  const [pv, setPv] = useState<ProctorView>({ ready: false, face: "loading", looking: true, warn: "", err: "", calibrated: false });
  const [camTry, setCamTry] = useState(0);
  const [heard, setHeard] = useState<{ busy?: boolean; text?: string; err?: string; left?: number }>({});
  async function practice() {
    setHeard({ busy: true });
    try {
      const pcm = await recordSample(5);
      const r = await fetch(`${API}/api/s/${token}/hear`, { method: "POST", body: pcm, headers: { "Content-Type": "application/octet-stream" } });
      const d = await r.json().catch(() => ({}));
      setHeard(r.ok ? { text: d.text, left: d.tries_left } : { err: d.detail || "That didn't work. You can still start the interview.", left: 0 });
    } catch {
      setHeard({ err: "The microphone couldn't record. Check it's allowed, then try again." });
    }
  }
  const [phase, setPhase] = useState<Phase>("connecting");
  const [lines, setLines] = useState<Line[]>([]);
  const [remaining, setRemaining] = useState(0);
  const [prog, setProg] = useState<[number, number]>([0, 0]);
  const [note, setNote] = useState<{ text: string; level: string } | null>(null);
  const [lat, setLat] = useState<number[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [question, setQuestion] = useState("");
  const levels = useRef({ mic: 0, ai: 0 });
  const client = useRef<VoiceClient | null>(null);
  const stopCheck = useRef<null | (() => void)>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const [budget, setBudget] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [segs, setSegs] = useState<Seg[]>([]);
  const clockRef = useRef({ elapsed: 0, at: 0 });
  const phaseRef = useRef<Phase>("connecting");
  phaseRef.current = phase;

  // Build the live tape: every 250 ms, whoever is audible extends their segment at the current interview second.
  useEffect(() => {
    if (stage !== "live") return;
    const id = setInterval(() => {
      const c = clockRef.current;
      if (!c.at) return;
      const now = c.elapsed + (performance.now() - c.at) / 1000;
      setElapsed(now);
      const p = phaseRef.current;
      const who: Seg["who"] | null = p === "speaking" ? "ai" : (p === "listening" || p === "thinking") && levels.current.mic > 0.07 ? "candidate" : null;
      if (!who) return;
      setSegs((prev) => {
        const last = prev[prev.length - 1];
        if (last && last.who === who && now - (last.start + last.dur) < 0.8) return [...prev.slice(0, -1), { ...last, dur: now - last.start }];
        return [...prev, { who, start: now, dur: 0.25 }];
      });
    }, 250);
    return () => clearInterval(id);
  }, [stage]);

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
    if (s?.resume_status !== "reading" || (stage !== "consent" && stage !== "check")) return;
    const t = setTimeout(() => api(`/api/s/${token}`).then((d) => setS((x: any) => ({ ...x, resume_status: d.resume_status, resume_summary: d.resume_summary }))).catch(() => {}), 1500);
    return () => clearTimeout(t);
  }, [s, stage]);

  useEffect(() => {
    if (stage !== "check") return;
    setMicErr("");
    micCheck(setMic).then((f) => (stopCheck.current = f)).catch(() => setMicErr("Microphone blocked. Allow microphone access in your browser's address bar, then try again."));
    return () => stopCheck.current?.();
  }, [stage, micTry]);

  // Camera proctoring starts at the device check, so the candidate sees exactly what is watched before starting.
  useEffect(() => {
    if (stage !== "check" || s?.proctoring !== "camera") return;
    const p = new Proctor(true, setPv, !!s?.gaze_exempt);
    proctor.current?.stop();
    proctor.current = p;
    setPv({ ready: false, face: "loading", looking: true, warn: "", err: "", calibrated: false });
    const el = document.getElementById("selfview") as HTMLVideoElement | null;
    if (el) p.start(el).catch(() => {});
    return () => { if (proctor.current === p && stageRef.current !== "live") { p.stop(); proctor.current = null; } };
  }, [stage, camTry, s?.proctoring]);
  const stageRef = useRef(stage);
  stageRef.current = stage;
  useEffect(() => () => proctor.current?.stop(), []);

  useEffect(() => { scroller.current?.scrollTo({ top: 1e9, behavior: "smooth" }); }, [lines]);

  async function consent() {
    setConsentErr("");
    try {
      await api(`/api/s/${token}/consent`, { method: "POST", body: JSON.stringify({ agree: true, version: s.consent.version }) });
      setStage("check");
    } catch (e: any) {
      const fresh = await api(`/api/s/${token}`).catch(() => null);
      if (fresh) setS(fresh);   // the text or the resume rule changed under the open page: show what is current
      setAgree(false);
      setConsentErr(e?.status === 400 ? "The consent text was updated while this page was open. Please read it again above, then agree."
        : e?.status === 409 ? "This interview needs your resume first."
        : "That didn't go through. Check your connection and try again.");
    }
  }

  async function begin() {
    stopCheck.current?.();
    setStage("live");
    const c = new VoiceClient(token, {
      phase: setPhase, lines: setLines, progress: (a, b) => setProg([a, b]),
      clock: (e, r) => { setRemaining(r); clockRef.current = { elapsed: e, at: performance.now() }; setBudget((b) => b || e + r); },
      level: (m, a) => (levels.current = { mic: m, ai: a }),
      notice: (text, level) => { setNote({ text, level }); setTimeout(() => setNote(null), 6000); },
      latency: (ms) => setLat((l) => [...l.slice(-19), ms]),
      question: setQuestion,
      ended: () => setTimeout(() => { proctor.current?.stop(); proctor.current = null; api(`/api/s/${token}`).then(setS).catch(() => {}); setStage("done"); }, 1200),
    });
    client.current = c;
    if (!s.practice && s.proctoring !== "off") {
      if (!proctor.current) { proctor.current = new Proctor(false, setPv); proctor.current.start(document.createElement("video")).catch(() => {}); }
      proctor.current.connect((e) => c.integrity(e));
      proctor.current.fullscreen();
    }
    try { await c.start(); } catch { setMicErr("Could not open the microphone."); }
  }

  const first = (s?.name || "").split(" ")[0];
  if (stage === "loading") return <main className="narrow" style={{ paddingTop: "20vh" }}><p>Opening your interview…</p></main>;
  if (stage === "error")
    return (
      <main className="narrow" style={{ paddingTop: "18vh" }}>
        <Brand />
        <h1 style={{ fontSize: 36, marginTop: 28 }}>This interview link isn&apos;t working.</h1>
        <p style={{ marginTop: 12 }}>It may have been mistyped, or the interview may have been removed. Please use the link from your invitation, or contact the person who sent it.</p>
      </main>
    );

  if (stage === "consent" && !s.practice && s.languages?.length > 1 && !s.language_chosen)
    return (   // asked first: the interview is prepared in the language the candidate is comfortable in
      <main className="narrow" style={{ paddingTop: "7vh", paddingBottom: 64 }}>
        <Brand />
        <div style={{ marginTop: 28 }}>
          <LanguageStep token={token} offered={s.languages} known={s.languages_known || []} onDone={() => api(`/api/s/${token}`).then((d) => setS(d))} />
        </div>
      </main>
    );

  if (stage === "consent" && !s.resume_status && (s.resume_mode === "required" || (s.resume_mode !== "off" && !resumeDecided(token))))
    return (   // no resume yet and the candidate hasn't chosen to skip (a reload, or the link opened directly)
      <main className="narrow" style={{ paddingTop: "7vh", paddingBottom: 64 }}>
        <Brand />
        <div style={{ marginTop: 28 }}>
          <ResumeStep token={token} required={s.resume_mode === "required"} onDone={() => api(`/api/s/${token}`).then((d) => setS(d))} />
        </div>
      </main>
    );

  if (stage === "consent")
    return (
      <main className="narrow fade-in" style={{ paddingTop: "7vh", paddingBottom: 64 }}>
        <Brand />
        <h1 style={{ fontSize: 40, margin: "28px 0 10px" }}>Hi {first}. Before we start: you&apos;ll be speaking with an AI.</h1>
        {s.practice && <div className="notice" style={{ marginBottom: 12 }}>This is a practice interview you set up yourself. No company sees it; the report afterwards is for you.</div>}
        <p>{s.title} · about {s.duration_min} minutes · {s.proctoring === "camera" ? "voice, with your camera on (checked on your device, never recorded)." : "voice only, no camera."}</p>

        <ol style={{ margin: "22px 0 0", paddingLeft: 20, display: "grid", gap: 10 }}>
          {s.consent.text.map((t: string, i: number) => <li key={i} style={{ paddingLeft: 4 }}>{t}</li>)}
        </ol>

        {s.resume_status === "reading" && <div className="notice" style={{ marginTop: 22 }} role="status">Maya is reading your resume. This takes a few seconds; you can keep reading.</div>}
        {s.resume_status === "failed" && <div className="notice warn" style={{ marginTop: 22 }}>Your resume couldn&apos;t be read, so Maya will ask general questions. Nothing else changes.</div>}
        {s.resume_summary?.projects?.length > 0 && (
          <section className="panel" style={{ padding: "18px 20px", marginTop: 22 }}>
            <h3>From your resume</h3>
            <p className="small" style={{ margin: "6px 0 10px" }}>Maya will ask about your own work, for example:</p>
            <ul style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 4 }}>{s.resume_summary.projects.slice(0, 4).map((p: string, i: number) => <li key={i}>{p}</li>)}</ul>
          </section>
        )}
        {s.assessed_on?.length > 0 && (
          <section className="panel" style={{ padding: "18px 20px", marginTop: 26 }}>
            <h3>What Maya will ask about</h3>
            <table className="kv" style={{ marginTop: 8 }}><tbody>
              {s.assessed_on.map((c: any, i: number) => (
                <tr key={i}><td style={{ color: "var(--ink)", fontWeight: 600 }}>{c.name}</td><td className="muted">{c.description}</td></tr>
              ))}
            </tbody></table>
            <p className="small" style={{ margin: "10px 0 0" }}>Only what you say is assessed. Your accent, speed, pauses and how you sound are not.</p>
          </section>
        )}

        <div style={{ display: "grid", gap: 16, marginTop: 26 }}>
          <label className="check">
            <input type="checkbox" checked={!!s.accommodation} onChange={async (e) => {
              const v = e.target.checked;
              await api(`/api/s/${token}/prefs`, { method: "POST", body: JSON.stringify({ accommodation: v }) });
              setS({ ...s, accommodation: v });
            }} />
            <span><b>Give me more time.</b> Longer pauses before Maya replies, 25% more time overall, and she won&apos;t talk over you.
              Useful if you stammer, think aloud, or are speaking in a second language. It is never counted against you.</span>
          </label>
          {s.proctoring === "camera" && (
            <label className="check">
              <input type="checkbox" checked={!!s.gaze_exempt} onChange={async (e) => {
                const v = e.target.checked;
                await api(`/api/s/${token}/prefs`, { method: "POST", body: JSON.stringify({ gaze_exempt: v }) });
                setS({ ...s, gaze_exempt: v });
              }} />
              <span><b>Don&apos;t check where I&apos;m looking.</b> For anyone whose eyes or head move in ways a camera can misread (nystagmus,
                tics, low vision, a screen reader, a camera off to one side). The camera still checks that it&apos;s just you. You don&apos;t need to say why, and it is never counted against you.</span>
            </label>
          )}
          <label className="check">
            <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
            <span><b>I understand I&apos;m talking to an AI, and I agree to be recorded for this interview.</b></span>
          </label>
        </div>

        <div className="row wrapflex" style={{ marginTop: 22 }}>
          <button className="btn primary lg" disabled={!agree} onClick={consent}>Agree and check my microphone</button>
          <span className="small dim">Nothing is recorded until you agree.</span>
        </div>
        {consentErr && <p className="err" role="alert">{consentErr}</p>}

        <p className="small" style={{ marginTop: 28, paddingTop: 18, borderTop: "1px solid var(--line)" }}>
          {s.human_requested
            ? "You asked to speak with a person. The hiring team has been told and will contact you."
            : <>Would you rather talk to a person?{" "}
              <button className="btn ghost sm" style={{ color: "var(--cand)", padding: "2px 4px", textDecoration: "underline", textUnderlineOffset: 3 }}
                onClick={async () => { await api(`/api/s/${token}/prefs`, { method: "POST", body: JSON.stringify({ human: true }) }); setS({ ...s, human_requested: true }); }}>
                Ask the hiring team for a human interview</button>. You can still do this one; neither choice counts against you.</>}
        </p>
        <p className="tiny">Consent text version {s.consent.version}.</p>
      </main>
    );

  if (stage === "check")
    return (
      <main className="narrow fade-in" style={{ paddingTop: "7vh", paddingBottom: 64 }}>
        <Brand />
        <h1 style={{ fontSize: 40, margin: "28px 0 10px" }}>{s.status === "live" ? `Welcome back, ${first}.` : "Say a few words, so we know Maya can hear you."}</h1>
        {s.status === "live" && <p>Your interview was saved exactly where it stopped, and the clock paused while you were away.</p>}
        <div className="panel" style={{ padding: 20, marginTop: 18 }}>
          <div className="bar" style={{ height: 10 }}><i style={{ width: `${Math.round(mic * 100)}%`, background: mic > 0.08 ? "var(--cand)" : "var(--line2)", transition: "width .08s" }} /></div>
          <p className="small" style={{ margin: "10px 0 0", color: micErr ? "var(--bad)" : mic > 0.08 ? "var(--cand)" : "var(--ink2)", fontWeight: 600 }}>
            {micErr || (mic > 0.08 ? "Maya can hear you." : "Listening for your voice…")}
            {micErr && <button className="btn sm" style={{ marginLeft: 10 }} onClick={() => setMicTry((n) => n + 1)}>Try again</button>}
          </p>
          {!micErr && s.status !== "live" && (
            <div style={{ marginTop: 14, borderTop: "1px solid var(--line)", paddingTop: 14 }}>
              <div className="row wrapflex" style={{ gap: 10 }}>
                <button className="btn sm" disabled={heard.busy || heard.left === 0} onClick={practice}>{heard.busy ? "Listening for 5 seconds…" : heard.text !== undefined ? "Try another sentence" : "Practice: say one sentence"}</button>
                <span className="small dim">Optional. See what Maya hears before it counts. Nothing is kept or scored.</span>
              </div>
              {heard.text !== undefined && (
                <p className="small" style={{ margin: "10px 0 0" }} role="status">
                  {heard.text ? <>Maya heard: <b>&ldquo;{heard.text}&rdquo;</b>. If that&apos;s off, move closer to the microphone or use headphones.</> : "Maya didn\u2019t catch any words. Speak a little louder, or move closer to the microphone."}
                </p>
              )}
              {heard.err && <p className="small err" style={{ margin: "10px 0 0" }} role="alert">{heard.err}</p>}
            </div>
          )}
        </div>
        {s.proctoring === "camera" && (
          <div className="panel row wrapflex" style={{ padding: 16, marginTop: 14, gap: 18, alignItems: "center" }}>
            <video id="selfview" aria-label="Your camera" style={{ width: 200, height: 150, objectFit: "cover", borderRadius: 10, background: "#1F1D1A", transform: "scaleX(-1)" }} />
            <div style={{ flex: 1, minWidth: 220 }}>
              <b>Camera check</b>
              <p className="small" role="status" style={{ margin: "6px 0 0", color: pv.err ? "var(--bad)" : pv.face === "ok" && pv.calibrated ? "var(--cand)" : "var(--ink2)", fontWeight: 600 }}>
                {pv.err || (pv.face === "loading" ? "Starting the camera…" : pv.face === "off" ? "Camera on. The face checks could not load in this browser; the interview can still go ahead."
                  : pv.face === "none" ? "We can't see your face yet. Sit facing the screen, in good light."
                  : pv.face === "many" ? "We can see more than one person. The interview should be just you."
                  : pv.calibrated ? "We can see you. You're all set." : "Look at the screen for a moment while we set up…")}
              </p>
              {pv.err && <button className="btn sm" style={{ marginTop: 8 }} onClick={() => setCamTry((n) => n + 1)}>Try again</button>}
              <p className="small dim" style={{ margin: "8px 0 0" }}>Checked on your device; no video or picture is recorded or sent. Only notes like &ldquo;looked away for 5 s&rdquo; reach a person, never a score.</p>
            </div>
          </div>
        )}
        <ul style={{ margin: "22px 0 0", paddingLeft: 20, display: "grid", gap: 8, color: "var(--ink2)" }}>
          <li>Headphones help Maya hear you rather than herself.</li>
          <li>Interrupt her any time: just start talking.</li>
          <li>Ask her to repeat or rephrase whenever you like. It never counts against you.</li>
          <li>If your connection drops, reopen this link. You&apos;ll continue where you left off.</li>
          {s.accommodation && <li>You asked for more time: Maya will wait longer before replying.</li>}
        </ul>
        <div className="row wrapflex" style={{ marginTop: 24 }}>
          <button className="btn primary lg" onClick={begin} disabled={!!micErr || (s.proctoring === "camera" && !(pv.ready && pv.face !== "loading"))}>{s.status === "live" ? "Resume the interview" : "Start the interview"}</button>
          <span className="small dim">{s.title} · {s.duration_min} minutes</span>
        </div>
      </main>
    );

  if (stage === "done" && s?.status === "withdrawn")
    return (   // the receipt itself says what withdrawal deleted
      <main className="narrow fade-in" style={{ paddingTop: "8vh", paddingBottom: 64 }}>
        <Brand />
        <Receipt token={token} />
      </main>
    );

  if (stage === "done" && s?.practice)
    return (
      <main className="narrow fade-in" style={{ paddingTop: "8vh", paddingBottom: 64 }}>
        <Brand />
        <h1 style={{ fontSize: 40, margin: "28px 0 10px" }}>Nice work{first ? `, ${first}` : ""}. Here&apos;s how it went.</h1>
        <p>This was your practice run: no company sees it. <a href="/practice">Set up another</a> whenever you like.</p>
        <PracticeReport token={token} />
        <Feedback token={token} given={s?.feedback_given} />
        <Receipt token={token} />
      </main>
    );

  if (stage === "done")
    return (
      <main className="narrow fade-in" style={{ paddingTop: "8vh", paddingBottom: 64 }}>
        <Brand />
        <h1 style={{ fontSize: 40, margin: "28px 0 10px" }}>Thank you{first ? `, ${first}` : ""}.</h1>
        <p>{s?.end_reason === "disconnected"
            ? "We lost the connection for more than ten minutes, so the interview was closed with what you had covered. The hiring team can see that it ended this way, and topics you didn't reach are not counted against you. If you'd like to finish, ask them for a new link."
            : s?.end_reason === "no_response"
              ? "We didn't hear anything for a while, so the interview was closed. The hiring team can see that it ended this way. If something went wrong with your microphone, ask them for a new link."
              : s?.end_reason === "candidate_ended"
                ? "You ended the interview early. That's fine: a person on the hiring team reviews what you covered, and the outcome will appear on this page."
                : "Your interview is complete. A person on the hiring team reviews every conversation; the outcome will appear on this page."}</p>
        <Feedback token={token} given={s?.feedback_given} />
        <Receipt token={token} />
        {candToken() && <p className="small" style={{ marginTop: 18 }}><a href="/me">Back to your applications</a> · <a href="/jobs">See other roles</a></p>}
      </main>
    );

  const last = lines[lines.length - 1];
  const lastMaya = [...lines].reverse().find((l) => l.role === "ai");
  const who: "ai" | "candidate" | "none" = phase === "speaking" ? "ai" : phase === "listening" ? "candidate" : "none";
  const status =
    phase === "speaking" ? "Maya is speaking" : phase === "listening" ? (s.accommodation ? "Your turn. Take all the time you need." : "Your turn. Take your time.")
      : phase === "thinking" ? "Maya is thinking" : phase === "reconnecting" ? "Reconnecting. Your interview is saved." : phase === "blocked" ? "This interview continues in another tab." : "Connecting";
  const p50 = lat.length ? [...lat].sort((a, b) => a - b)[Math.floor(lat.length / 2)] : null;
  return (
    <main style={{ minHeight: "100vh", display: "grid", gridTemplateRows: "auto 1fr auto" }}>
      <header className="nav" style={{ width: "100%" }}>
        <div className="row" style={{ gap: 16 }}><Brand /><span className="small dim">{s.title}</span></div>
        <div className="row small" style={{ gap: 18 }}>
          {prog[1] > 0 && <span className="muted">Topic {Math.min(Math.max(prog[0], 1), prog[1])} of {prog[1]}</span>}
          <span style={{ fontWeight: 600 }} aria-live="off">{fmtTime(remaining)} left</span>
        </div>
      </header>

      <section className="narrow" style={{ width: "100%", maxWidth: 760, alignSelf: "center", paddingBottom: 24 }}>
        <div aria-live="polite" style={{ fontFamily: "var(--display)", fontWeight: 600, fontSize: 22, color: who === "ai" ? "var(--maya)" : who === "candidate" ? "var(--cand)" : "var(--ink2)" }}>
          {phase === "reconnecting" && <span className="dot pulse" style={{ marginRight: 8 }} />}{status}
        </div>
        <VoiceLine levels={levels} who={who} />
        {question && lastMaya && lastMaya.text !== question && !lastMaya.text.endsWith(question) && (
          <div className="panel" style={{ padding: "10px 14px", margin: "0 0 16px", borderLeft: "3px solid var(--maya)" }}>
            <span className="small dim" style={{ display: "block", marginBottom: 2 }}>The question</span>
            <span style={{ fontSize: 16 }}>{question}</span>
          </div>
        )}
        <div aria-live="polite" style={{ minHeight: 120 }}>
          {lastMaya && <p style={{ fontSize: 24, lineHeight: 1.4, color: "var(--ink)", margin: 0, maxWidth: "none" }}>{lastMaya.text}{lastMaya.interrupted && <span className="small dim"> (you came in here)</span>}</p>}
          {last && last.role === "candidate" && <p style={{ fontSize: 17, color: "var(--cand)", marginTop: 14 }}>You: {last.text}</p>}
          {!lines.length && <p className="dim" style={{ fontSize: 18 }}>Maya will start in a moment.</p>}
        </div>
        {(phase === "listening" || phase === "speaking") && question && (
          <div className="row wrapflex" style={{ gap: 8, marginTop: 16 }}>
            <button className="btn sm" onClick={() => client.current?.control("repeat")} title="Maya says the question again, word for word">Repeat the question</button>
            {phase === "listening" && <button className="btn sm ghost" onClick={() => client.current?.control("moment")} title="Maya waits quietly while you think">Give me a moment</button>}
            <span className="small dim">Neither counts against you.</span>
          </div>
        )}
        {note && <div className={`notice ${note.level === "warn" ? "warn" : ""}`} style={{ marginTop: 16 }} role="status">{note.text}</div>}
        {pv.warn && <div className="notice warn" style={{ marginTop: 12 }} role="alert">{pv.warn}{pv.warn.startsWith("You left full screen") && <button className="btn sm" style={{ marginLeft: 10 }} onClick={() => proctor.current?.fullscreen()}>Return to full screen</button>}</div>}
      </section>

      {s.proctoring === "camera" && proctor.current && (
        <div style={{ position: "fixed", right: 18, top: 70, zIndex: 5, textAlign: "right" }}>
          <video ref={(el) => proctor.current?.rebind(el)} aria-label="Your camera" style={{ width: 132, height: 99, objectFit: "cover", borderRadius: 10, background: "#1F1D1A", transform: "scaleX(-1)", border: `2px solid ${pv.face === "ok" ? "var(--line)" : "var(--amber)"}` }} />
          <div className="small dim">camera checks on this device</div>
        </div>
      )}
      <footer className="wrap" style={{ width: "100%", paddingBottom: 22 }}>
        {budget > 0 && (
          <div style={{ marginBottom: 14 }}>
            <Tape segs={segs} total={budget} now={elapsed} height={22} live />
            <div className="row between small dim" style={{ marginTop: 6 }}><TapeKey /><span>the bar is your whole interview; it fills as you talk</span></div>
          </div>
        )}
        {showAll && (
          <div ref={scroller} className="panel" style={{ maxHeight: "34vh", overflow: "auto", padding: "12px 18px", marginBottom: 12 }}>
            {lines.map((l, i) => (
              <p key={i} style={{ margin: "6px 0", maxWidth: "none", color: "var(--ink)" }}>
                <b style={{ color: l.role === "ai" ? "var(--maya)" : "var(--cand)" }}>{l.role === "ai" ? "Maya" : "You"}:</b> {l.text}
              </p>
            ))}
          </div>
        )}
        <div className="row between wrapflex">
          <div className="row small dim">
            <button className="btn ghost sm" onClick={() => setShowAll(!showAll)} aria-expanded={showAll}>{showAll ? "Hide transcript" : "Show transcript"}</button>
            {p50 !== null && <span title="Median time from the end of your answer to Maya's first word">Maya replies in about {(p50 / 1000).toFixed(1)} s</span>}
          </div>
          <div className="row">
            {chaos && (
              <>
                <span className="pill bad">chaos mode</span>
                <button className="btn sm" onClick={() => client.current?.simulateDrop()}>Drop the connection</button>
                <button className="btn sm" onClick={() => location.reload()}>Refresh the tab</button>
              </>
            )}
            <button className="btn sm danger" onClick={() => confirm("End the interview now? You won't be able to restart it.") && client.current?.endInterview()}>End interview</button>
          </div>
        </div>
      </footer>
    </main>
  );
}
