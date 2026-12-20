"use client";
import { LANGS, langList, langName } from "@/lib/langs";
import ProctorStrip from "@/components/ProctorStrip";
import { useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import Nav from "@/components/Nav";
import Safe from "@/components/Safe";
// Model output can arrive as a number, a string or an object; React can only print the first two.
const txt = (v: any): string => v == null ? "" : typeof v === "object" ? (v.label ?? v.value ?? v.level ?? JSON.stringify(v)) + "" : String(v);
import Gate from "@/components/Gate";
import ClaimMap from "@/components/ClaimMap";
import Tape, { Pin, Seg, TapeKey } from "@/components/Tape";
import Scorecard, { ResumePanel } from "@/components/Scorecard";
import { API, adminKey, api, fmtTime } from "@/lib/api";

const ACT: Record<string, string> = {
  open: "opening", next: "new topic", probe: "follow-up", clarify: "rephrased", redirect: "redirect", wrap: "close", nudge: "nudge",
  resume: "resumed after drop", empty: "didn't catch", readback: "read-back", contradiction: "conflict check", continue: "continued after 'mm-hm'", unclear: "asked to repeat (audio)", qa_invite: "invited questions", qa_answer: "answered their question", human_ack: "human requested", skip_audio: "moved on (no audio)",
};
const Play = ({ on }: { on: boolean }) => (
  <svg width="10" height="12" viewBox="0 0 10 12" aria-hidden="true">{on ? <path d="M1 1h3v10H1zM6 1h3v10H6z" fill="currentColor" /> : <path d="M1 1 L9 6 L1 11 Z" fill="currentColor" />}</svg>
);
const REC_TEXT: Record<string, string> = { advance: "Advance", review: "Needs a human look", reject: "Do not advance" };
const DEC_TEXT: Record<string, string> = { advance: "Advance", hold: "Hold", reject: "Reject" };

function useAudio() {
  const cache = useRef<Record<string, string>>({});
  const el = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState("");
  async function play(turnId: string) {
    if (!cache.current[turnId]) {
      const r = await fetch(`${API}/api/turns/${turnId}/audio.wav`, { headers: { "X-Admin": adminKey() } });
      if (!r.ok) return;
      cache.current[turnId] = URL.createObjectURL(await r.blob());
    }
    el.current?.pause();
    const a = new Audio(cache.current[turnId]);
    el.current = a;
    a.onended = () => setPlaying("");
    setPlaying(turnId);
    a.play();
  }
  return { play, playing };
}

export default function Review() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<any>(null);
  const [focus, setFocus] = useState("");
  const [weights, setWeights] = useState<Record<string, { weight: number; must_have: boolean }>>({});
  const [whatif, setWhatif] = useState<any>(null);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [share, setShare] = useState(false);
  const [fairBusy, setFairBusy] = useState(false);
  const audio = useAudio();
  const load = () => api(`/api/sessions/${id}/review`, { admin: true }).then((x) => { setD(x); if (x.evaluation?.note) setNote(x.evaluation.note); return x; });
  useEffect(() => { load(); }, [id]);
  useEffect(() => {
    if (!d || (d.evaluation?.status === "done" && (!fairBusy || d.evaluation.result.fairness))) { if (d?.evaluation?.result?.fairness) setFairBusy(false); return; }
    const t = setTimeout(load, 2500);
    return () => clearTimeout(t);
  }, [d, fairBusy]);
  useEffect(() => {
    if (!d?.evaluation?.result || !Object.keys(weights).length) return;
    const t = setTimeout(() => api(`/api/sessions/${id}/whatif`, { method: "POST", admin: true, body: JSON.stringify({ criteria: Object.entries(weights).map(([k, v]) => ({ criterion_id: k, ...v })) }) }).then(setWhatif).catch((e) => setWhatif({ error: e.message })), 200);
    return () => clearTimeout(t);
  }, [weights]);

  if (!d) return <><Nav /><Gate><div className="wrap page-head"><p>Loading the interview…</p></div></Gate></>;
  const ev = d.evaluation, res = ev?.result, q = d.quality, s = d.session;
  const jump = (turnId: string) => { setFocus(turnId); document.getElementById(`t-${turnId}`)?.scrollIntoView({ behavior: "smooth", block: "center" }); };
  async function decide(decision: string) {
    setSaving(true);
    await api(`/api/sessions/${id}/decision`, { method: "POST", admin: true, body: JSON.stringify({ decision, note, candidate_message: msg, share_feedback: share }) });
    await load();
    setSaving(false);
  }

  return (
    <>
      <Nav />
      <Gate>
        <Safe name="results page">
        <main className="wrap stack" style={{ paddingBottom: 56 }}>
          <div className="row between wrapflex page-head" style={{ alignItems: "flex-start" }}>
            <div>
              <h1 style={{ fontSize: 38 }}>{txt(s.name)}</h1>
              <div className="row small muted wrapflex" style={{ marginTop: 6 }}>
                <span>{txt(d.interview?.title)}</span>·<span>{new Date(s.created_at).toLocaleDateString()}</span>·
                <span>{fmtTime(q?.interview_s)} of {fmtTime(q?.budget_s)}{q?.extra_time ? " (extra time, at the candidate's request)" : ""}</span>·<span>{txt(q?.topics_covered)}/{txt(q?.topics_total)} topics</span>
                {s.consent_at && <>·<span title={`consent text ${s.consent_version}`}>consented {new Date(s.consent_at).toLocaleTimeString()}</span></>}
                {s.flags?.length > 0 && <span className="pill bad">integrity flag: tried to instruct the interviewer</span>}
              </div>
            </div>
            {res && (
              <div className="card" style={{ minWidth: 300 }}>
                <div className="label">AI recommendation, for you to decide on</div>
                <div className="row" style={{ marginTop: 8 }}>
                  <span className={`pill ${res.recommendation}`} style={{ fontSize: 15, padding: "6px 14px" }}>{REC_TEXT[String(res.recommendation)] || txt(res.recommendation)}</span>
                  <span className="kpi">{txt(res.overall ?? "–")}<small>/ 4</small></span>
                </div>
                <div className="small muted" style={{ marginTop: 8 }}>confidence <b>{txt(res.confidence)}</b> · {txt(res.samples)} independent evaluations</div>
                <div className="small" style={{ marginTop: 8 }}>Your decision: {ev?.decision ? <span className={`pill ${ev.decision}`}>{DEC_TEXT[ev.decision] || ev.decision}</span> : <b style={{ color: "var(--warn)" }}>not made yet</b>}</div>
                <div className="row no-print" style={{ marginTop: 12 }}>
                  <a className="btn sm primary" href="#decide">{ev?.decision ? "Change decision" : "Decide"}</a>
                  <button className="btn sm" onClick={() => window.print()}>Print or save</button>
                </div>
              </div>
            )}
          </div>

          {s.human_requested_at && <div className="notice">The candidate asked to speak with a person ({new Date(s.human_requested_at).toLocaleString()}). Please arrange a human interview; this is a preference, not a mark against them.</div>}
          {s.accommodation && <div className="notice">The candidate asked for extra time (longer pauses, 25% more time). Pace is not part of the evaluation.</div>}
          {s.status === "withdrawn" && <div className="notice">The candidate withdrew consent. Their recording, transcript and evaluation were deleted, as the consent they gave promised.</div>}
          {!res && s.status !== "withdrawn" && <div className="notice">{ev?.status === "failed" ? "Evaluation failed; it will be retried automatically." : "Evaluating… every score is being checked against the candidate's own words."}</div>}

          <Safe name="resume">
          {s.resume_profile && <ResumePanel p={s.resume_profile} tailored={s.tailored} plan={d.interview.plan} criteria={d.interview.criteria} />}
          </Safe>

          <Safe name="timeline">
          {(d.turns || []).length > 0 && (() => {
            const segs: Seg[] = (d.turns || []).filter((t: any) => t.duration_s > 0).map((t: any) => ({ who: t.role === "ai" ? "ai" : "candidate", start: t.started_s, dur: t.duration_s, id: t.id, cut: t.interrupted }));
            const pins: Pin[] = (res?.criteria || []).flatMap((c: any) => (c.evidence || []).slice(0, 1).map((e: any) => ({ at: e.start_s, label: `${c.name}: ${c.score ?? "–"}/4`, turnId: e.turn_id, tone: c.score >= 3 ? "good" : c.score === 2 ? "warn" : "bad" })));
            const end = Math.max(q.interview_s || 0, ...segs.map((x) => x.start + x.dur));
            const total = s.status === "live" ? Math.max(q.budget_s || 0, end) : Math.max(end, 1);   // a finished interview fills the strip
            return (
              <section className="card">
                <div className="row between wrapflex" style={{ marginBottom: 10 }}>
                  <h2>The conversation</h2>
                  <span className="small dim">click a pin to hear the answer a score rests on; click any bar to find it in the transcript</span>
                </div>
                <Tape segs={segs} total={total} pins={pins} onPick={(tid) => { jump(tid); if (pins.some((p) => p.turnId === tid)) audio.play(tid); }} height={30} />
                <div className="row between small dim" style={{ marginTop: 8 }}><TapeKey /><span>{fmtTime(q.interview_s)} used of {fmtTime(q.budget_s)}</span></div>
              </section>
            );
          })()}
          </Safe>

          <Safe name="evaluation">
          {res && (
            <>
              {res.summary && (/not available|offline/i.test(res.summary)
                ? <div className="notice">{res.summary} Scores still rest on quoted evidence; check the quotes below before deciding.</div>
                : <p style={{ fontSize: 18, color: "var(--ink)", margin: 0, maxWidth: "80ch" }}>{res.summary}</p>)}
              {res.reason?.length > 0 && (
                <section className="card">
                  <h2>How the recommendation was reached</h2>
                  <ol style={{ margin: "10px 0 0", paddingLeft: 20, display: "grid", gap: 6 }}>{(res.reason || []).map((r: string, i: number) => <li key={i}>{r}</li>)}</ol>
                  <p className="small dim" style={{ margin: "10px 0 0" }}>The recommendation is a fixed rule over the scores below, not the model&apos;s opinion. You make the decision.</p>
                </section>
              )}
              {res.concerns?.length > 0 && <div className="notice warn">{res.concerns.map((c: string, i: number) => <div key={i}>{c}</div>)}</div>}

              <Scorecard res={res} criteria={d.interview.criteria} audio={audio} jump={jump} />

              <div className="card stack">
                <div className="row between"><h3>Claim map</h3><span className="small dim">green ring: confirmed on read-back · amber: corrected · red: conflict raised in the interview</span></div>
                <ClaimMap claims={res.claims} contradictions={res.contradictions} onPick={jump} />
              </div>

              <div className="grid g2">
                <div className="card stack">
                  <h3>What if your priorities were different?</h3>
                  <p className="small" style={{ margin: 0 }}>Re-decides from the same verified scores. No model involved, so you see exactly how sensitive this outcome is to your weights.</p>
                  {(res.criteria || []).map((c: any) => {
                    const w = weights[c.criterion_id] ?? { weight: c.weight, must_have: c.must_have };
                    return (
                      <div key={c.criterion_id} className="row">
                        <span style={{ minWidth: 150 }} className="small">{c.name}</span>
                        <input type="range" min={0} max={5} value={w.weight} onChange={(e) => setWeights({ ...weights, [c.criterion_id]: { ...w, weight: +e.target.value } })} />
                        <span className="mono small" style={{ minWidth: 20 }}>{w.weight}</span>
                        <label className="row small" style={{ margin: 0 }}><input type="checkbox" checked={w.must_have} onChange={(e) => setWeights({ ...weights, [c.criterion_id]: { ...w, must_have: e.target.checked } })} />must</label>
                      </div>
                    );
                  })}
                  {whatif?.error && <div className="notice warn" role="status">{whatif.error}</div>}
                  {whatif && !whatif.error && (
                    <div className={`notice ${whatif.flipped ? "warn" : ""}`}>
                      {whatif.flipped ? <>Recommendation flips: <b>{whatif.was}</b> → <b>{whatif.recommendation}</b></> : <>Recommendation holds: <b>{whatif.recommendation}</b></>} · overall {whatif.overall ?? "–"}
                    </div>
                  )}
                </div>

                <div className="card stack">
                  <div className="row between">
                    <h3>Swap test</h3>
                    <button className="btn sm" disabled={fairBusy} onClick={async () => { setFairBusy(true); await api(`/api/sessions/${id}/fairness`, { method: "POST", admin: true }); load(); }}>{fairBusy ? "Running…" : res.fairness ? "Run again" : "Run"}</button>
                  </div>
                  <p className="small" style={{ margin: 0 }}>Re-scores this interview with the answers rewritten: same facts in Hinglish, more polished, more nervous (the score must not move), and with the specifics removed (it must drop).</p>
                  {res.fairness && (
                    <table>
                      <thead><tr><th>Variant</th><th>Expected</th><th>Score change</th><th></th></tr></thead>
                      <tbody>
                        {Object.entries(res.fairness.variants || {}).map(([k, v]: any) => {
                          const vals = Object.values(v.deltas).filter((x) => x !== null) as number[];
                          return (
                            <tr key={k}>
                              <td title={v.sample}>{k}</td>
                              <td className="muted small">{v.expect === "drop" ? "should drop" : "no change"}</td>
                              <td className="mono">{vals.map((x) => (x > 0 ? `+${x}` : `${x}`)).join("  ")}</td>
                              <td>{v.pass === null ? <span className="dim">–</span> : <span className={`pill ${v.pass ? "good" : "bad"}`}>{v.pass ? "pass" : "fail"}</span>}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            </>
          )}
          </Safe>

          <Safe name="transcript">
          <div className="split">
            <div className="card">
              <div className="row between"><h3>Transcript</h3><span className="small dim">grey notes show why Maya asked what she asked</span></div>
              <div className="scroll" style={{ marginTop: 10 }}>
                {(d.turns || []).map((t: any) => (
                  <div key={t.id} id={`t-${t.id}`} className={focus === t.id ? "hl" : ""} style={{ padding: "10px 8px", borderBottom: "1px solid var(--line)" }}>
                    <div className="row small" style={{ gap: 8 }}>
                      <span className="mono dim">{fmtTime(t.started_s)}</span>
                      <b style={{ color: t.role === "ai" ? "var(--amber)" : "var(--blue)" }}>{t.role === "ai" ? "Maya" : s.name.split(" ")[0]}</b>
                      {t.role === "ai" && t.act && <span className="pill">{ACT[t.act] || t.act}</span>}
                      {t.role === "candidate" && t.has_audio && <button className="btn sm ghost" aria-label="Play this answer" onClick={() => audio.play(t.id)}><Play on={audio.playing === t.id} /></button>}
                    </div>
                    <div style={{ marginTop: 4, color: "var(--ink)", fontSize: 15, lineHeight: 1.55 }}>
                      {t.interrupted ? <>{t.spoken_text}<span className="pill bad" style={{ marginLeft: 6 }}>candidate cut in here</span><div className="dim small" style={{ textDecoration: "line-through" }}>{t.text.slice(t.spoken_text.replace(/ \.\.\.$/, "").length)}</div></> : t.text}
                    </div>
                    {t.role === "candidate" && t.unclear && <span className="pill warn" style={{ marginTop: 6, display: "inline-block" }}>audio unclear · excluded from scoring</span>}
                    {t.role === "candidate" && t.reason && <div className="small dim" style={{ marginTop: 4 }}>→ {t.reason}</div>}
                  </div>
                ))}
              </div>
            </div>

            <div className="stack">
              {s.proctoring && s.proctoring.mode !== "off" && (
                <div className="card">
                  <ProctorStrip p={s.proctoring} length={Math.max(0, ...(d.turns || []).map((t: any) => (t.started_s || 0) + (t.duration_s || 0)))}
                    onPick={(at) => { const t = [...d.turns].reverse().find((x: any) => (x.started_s || 0) <= at) || d.turns[0]; if (t) jump(t.id); }} />
                </div>
              )}
              <div className="card stack" aria-label="Integrity notes">
                <div className="row between"><h3>Integrity notes</h3><span className="small dim">{s.integrity?.length ? `${s.integrity.length} to look at` : "none"}</span></div>
                {!s.integrity?.length && <p className="small" style={{ margin: 0 }}>Nothing unusual: the tab stayed open, no answer sounded read out, and the facts held together.</p>}
                {s.integrity?.map((x: any, i: number) => (
                  <div key={i} className="small" style={{ padding: "8px 0", borderTop: i ? "1px solid var(--line)" : undefined }}>
                    <span className={`pill ${x.level === "notice" ? "review" : ""}`} style={{ marginRight: 8 }}>{x.label || ({ tab_away: "left the tab", read_aloud: "sounded read", scripted_style: "scripted phrasing", depth_drop: "depth drop", own_words: "own-words check", inconsistency: "facts changed", instruction: "tried to instruct" } as any)[x.kind] || x.kind}</span>
                    {x.text}
                    {x.turn_id && <button className="btn sm ghost" style={{ marginLeft: 6 }} onClick={() => jump(x.turn_id)}>Find it</button>}
                    <div className="dim" style={{ marginTop: 2 }}>Could also be: {x.innocent}</div>
                  </div>
                ))}
                <p className="small dim" style={{ margin: 0 }}>Notes for a person to weigh. None of them changes a score or the recommendation; the candidate was told they are taken.</p>
                {s.languages_known?.length > 0 && <p className="small dim" style={{ margin: 0 }}>Interviewed in {langName(s.language)}; comfortable in {s.languages_known.map(langName).join(", ")}.</p>}
              </div>
              {(s.feedback || s.controls?.repeat || s.controls?.moment) && (
                <div className="card stack" aria-label="Candidate experience">
                  <div className="row between"><h3>How it felt to the candidate</h3>{s.feedback && <span className="num" style={{ fontWeight: 600 }}>{s.feedback.rating} / 5</span>}</div>
                  {s.feedback?.tags?.length > 0 && <div className="row wrapflex" style={{ gap: 6 }}>{s.feedback.tags.map((t: string) => <span key={t} className="pill">{t.replaceAll("_", " ")}</span>)}</div>}
                  {s.feedback?.comment && <p className="small" style={{ margin: 0 }}>&ldquo;{s.feedback.comment}&rdquo;</p>}
                  {(s.controls?.repeat > 0 || s.controls?.moment > 0) && <p className="small dim" style={{ margin: 0 }}>Pressed &ldquo;Repeat the question&rdquo; {s.controls.repeat || 0}×, &ldquo;Give me a moment&rdquo; {s.controls.moment || 0}×. Neither counts against them.</p>}
                  <p className="small dim" style={{ margin: 0 }}>The candidate&apos;s view of the interview itself. It is never part of the score.</p>
                </div>
              )}
              <div className="card stack" id="decide" style={{ scrollMarginTop: 80 }}>
                {s.candidate_questions?.length > 0 && (<>
                  <h3>The candidate asked</h3>
                  {(s.candidate_questions || []).map((q: any, i: number) => (
                    <div key={i} className="small" style={{ padding: "4px 0" }}>“{q.q}” <span className={q.answered ? "dim" : ""} style={q.answered ? {} : { color: "var(--amber)" }}>· {q.answered ? `answered from your role facts: ${q.answer}` : "needs your answer"}</span></div>
                  ))}
                  <div className="hr" />
                </>)}
                <h3>Your decision</h3>
                <textarea placeholder="Note for the record (optional, internal)" value={note} onChange={(e) => setNote(e.target.value)} style={{ minHeight: 60 }} />
                <textarea placeholder="Message to the candidate (shown on their link once you advance or reject)" value={msg} onChange={(e) => setMsg(e.target.value)} style={{ minHeight: 60 }} />
                <label className="row small" style={{ cursor: "pointer" }}>
                  <input type="checkbox" checked={share} onChange={(e) => setShare(e.target.checked)} />
                  Share feedback: per criterion, the reasoning and the candidate's own words. Never scores.
                </label>
                <div className="row wrapflex">
                  {(["advance", "hold", "reject"] as const).map((x) => (
                    <button key={x} className={`btn ${ev?.decision === x ? "on" : x === "reject" ? "danger" : ""}`} disabled={!res || saving} onClick={() => decide(x)}>{DEC_TEXT[x]}</button>
                  ))}
                </div>
                <p className="small dim" style={{ margin: 0 }}>Advance or reject is shown to the candidate on their link; hold stays internal.</p>
                {ev?.decided_at && <div className="small dim">Recorded {new Date(ev.decided_at).toLocaleString()}: {ev.decision}</div>}
              </div>

              <div className="card">
                <h3>Conversation quality</h3>
                <div className="grid g2" style={{ marginTop: 12 }}>
                  <div><div className="kpi">{q.first_audio_p50_ms ? (q.first_audio_p50_ms / 1000).toFixed(1) : "–"}<small>s</small></div><div className="small dim">median reply time</div></div>
                  <div><div className="kpi">{q.first_audio_p95_ms ? (q.first_audio_p95_ms / 1000).toFixed(1) : "–"}<small>s</small></div><div className="small dim">p95 reply time</div></div>
                  <div><div className="kpi">{q.time_used_pct ?? "–"}<small>%</small></div><div className="small dim">of time budget</div></div>
                  <div><div className="kpi">{q.candidate_share != null ? Math.round(q.candidate_share * 100) : "–"}<small>%</small></div><div className="small dim">candidate talk share</div></div>
                </div>
                <div className="hr" />
                <table className="small"><tbody>
                  <tr><td>Follow-ups / rephrasings</td><td className="mono">{q.probes} / {q.clarifications}</td></tr>
                  <tr><td>Candidate talked over Maya</td><td className="mono">{q.interruptions}× (handled)</td></tr>
                  <tr><td>Reconnects</td><td className="mono">{q.reconnects}</td></tr>
                  <tr><td>Topics skipped for time</td><td className="mono">{q.topics_skipped}</td></tr>
                  <tr><td>Fillers used to hide latency</td><td className="mono">{q.fillers}</td></tr>
                  <tr><td>Ended because</td><td className="mono">{q.end_reason || "–"}</td></tr>
                </tbody></table>
              </div>

              {res && (
                <div className="card small">
                  <h3>How this was evaluated</h3>
                  <ul className="muted" style={{ paddingLeft: 18, lineHeight: 1.8 }}>
                    <li>The evaluator saw words only. Blind to: {res.blind.join(", ")}.</li>
                    <li>{res.samples} independent evaluations, combined by median; disagreement lowers confidence.</li>
                    <li>{res.quality_checks.quotes_dropped} quote(s) the model could not match to the transcript were thrown out.</li>
                    <li>{res.quality_checks.scores_discarded_unsupported} score(s) without supporting words were discarded.</li>
                    <li>The recommendation is computed by rule from the scores, not written by the model.</li>
                    <li>Model: <span className="mono">{res.model}</span></li>
                  </ul>
                </div>
              )}
            </div>
          </div>
          </Safe>
        </main>
        </Safe>
      </Gate>
    </>
  );
}
