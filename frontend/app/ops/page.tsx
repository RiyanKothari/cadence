"use client";
import { useEffect, useState } from "react";
import Nav from "@/components/Nav";
import Gate from "@/components/Gate";
import { api } from "@/lib/api";

function Spark({ data }: { data: number[] }) {
  if (data.length < 2) return <p className="small dim">Not enough replies yet.</p>;
  const W = 620, H = 140, max = Math.max(...data, 2500);
  const pts = data.map((v, i) => `${(i / (data.length - 1)) * W},${H - (v / max) * H}`).join(" ");
  const y2s = H - (2000 / max) * H;
  return (
    <svg viewBox={`0 0 ${W} ${H + 4}`} style={{ width: "100%" }}>
      <line x1="0" x2={W} y1={y2s} y2={y2s} stroke="#2B6A3D" strokeDasharray="3 4" opacity=".5" />
      <text x={W - 4} y={y2s - 4} textAnchor="end" fontSize="10" fill="#2B6A3D">2 s target</text>
      <polyline points={pts} fill="none" stroke="#1C1A16" strokeWidth="2" strokeLinejoin="round" />
      <text x="2" y="10" fontSize="10" fill="#6A6457">{(max / 1000).toFixed(1)} s</text>
      <text x="2" y={H} fontSize="10" fill="#6A6457">0</text>
    </svg>
  );
}

const ms = (v: number | null | undefined) => (v == null ? "–" : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`);

export default function Ops() {
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    const f = () => api("/api/ops/summary", { admin: true }).then((x) => { setD(x); setErr(false); }).catch(() => setErr(true));
    f();
    const t = setInterval(f, 3000);
    return () => clearInterval(t);
  }, []);
  return (
    <>
      <Nav />
      <Gate>
        <main className="wrap stack" style={{ paddingBottom: 56 }}>
          <div className="row between page-head"><div><h1 style={{ fontSize: 36 }}>Operations</h1><p className="small">How fast Maya replies, how clearly she hears, and what needs a person. Refreshes every 3 s.</p></div></div>
          {err && <div className="notice bad">Can&apos;t reach the API. Figures below are from the last successful refresh.</div>}
          {!d && !err && <p className="dim">Loading…</p>}
          {d && (
            <>
              <div className="card">
                <h2 style={{ marginBottom: 8 }}>Needs attention</h2>
                {d.attention?.length ? d.attention.map((a: any, i: number) => (
                  <div key={i} className="row" style={{ gap: 10, padding: "6px 0", alignItems: "baseline" }}>
                    <span className={`pill ${a.level}`}>{a.level === "bad" ? "act now" : "watch"}</span>
                    <span>{a.text}</span>
                    {a.session_id && <a className="small link" href={`/recruiter/sessions/${a.session_id}`}>Open the interview</a>}
                  </div>
                )) : <span className="small dim">Nothing. Every live interview is replying on time with clear audio.</span>}
              </div>
              <div className="split">
                <div className="card stack">
                  <div className="row between wrapflex" style={{ alignItems: "flex-end" }}>
                    <div><h2>Reply time</h2><p className="small" style={{ margin: "4px 0 0" }}>End of the candidate&apos;s speech to Maya&apos;s first sound, last 60 replies.</p></div>
                    <div className="row" style={{ gap: 22 }}>
                      <div><div className="kpi">{ms(d.latency.first_audio_p50_ms)}</div><div className="small dim">median</div></div>
                      <div><div className="kpi">{ms(d.latency.first_audio_p95_ms)}</div><div className="small dim">p95</div></div>
                      <div><div className="kpi">{d.latency.under_2s != null ? Math.round(d.latency.under_2s * 100) : "–"}<small>%</small></div><div className="small dim">under 2 s</div></div>
                      <div><div className="kpi">{d.live_now}</div><div className="small dim">live now</div></div>
                    </div>
                  </div>
                  <Spark data={d.latency_series} />
                  <h3>Where the time goes</h3>
                  <table className="small kv"><tbody>
                    <tr><td>Endpointing (silence waited)</td><td className="num">{ms(d.latency.endpoint_p50_ms)} median</td></tr>
                    <tr><td>Speech-to-text ({/fake/i.test(d.providers?.stt?.provider || "") ? "offline stand-in" : "Prisma"})</td><td className="num">{ms(d.latency.stt_p50_ms)} median · {ms(d.stage_p95_ms.stt)} p95</td></tr>
                    <tr><td>Assessment (one model call: describe, decide, write lines)</td><td className="num">{ms(d.latency.llm_first_p50_ms)} median · {ms(d.stage_p95_ms.llm_first)} p95</td></tr>
                    <tr><td>Text-to-speech, first sentence ({/fake/i.test(d.providers?.tts?.provider || "") ? "offline stand-in" : "Timbre"}, cached lines instant)</td><td className="num">{ms(d.latency.tts_first_p50_ms)} median · {ms(d.stage_p95_ms.tts_first)} p95</td></tr>
                    <tr><td>Event-loop lag (worker saturation)</td><td className="num">{ms(d.loop_lag?.p50_ms)} p50 · {ms(d.loop_lag?.p99_ms)} p99</td></tr>
                  </tbody></table>
                </div>
                <div className="stack">
                  <div className="card">
                    <h3>Sessions</h3>
                    <table className="small kv" style={{ marginTop: 8 }}><tbody>
                      {Object.entries(d.sessions).map(([k, v]: any) => <tr key={k}><td>{k}</td><td className="num">{v}</td></tr>)}
                      <tr><td>reconnects (total)</td><td className="num">{d.reconnects_total}</td></tr>
                    </tbody></table>
                  </div>
                  {d.candidate_feedback && (
                    <div className="card">
                      <h3>Candidate experience</h3>
                      <p className="small" style={{ margin: "8px 0" }}>{d.candidate_feedback.n ? <><b className="num">{d.candidate_feedback.avg} / 5</b> from {d.candidate_feedback.n} candidate{d.candidate_feedback.n === 1 ? "" : "s"}</> : <span className="dim">No ratings yet. Candidates rate the interview after it ends.</span>}</p>
                      {d.candidate_feedback.n > 0 && <div className="row wrapflex" style={{ gap: 6 }}>{Object.entries(d.candidate_feedback.tags).filter(([, v]: any) => v > 0).map(([k, v]: any) => <span key={k} className="pill">{k.replaceAll("_", " ")} · {v}</span>)}</div>}
                    </div>
                  )}
                  <div className="card">
                    <h3>Recommendations</h3>
                    <div className="row wrapflex" style={{ marginTop: 10 }}>
                      {Object.entries(d.recommendations).map(([k, v]: any) => <span key={k} className={`pill ${k}`}>{k} · {v}</span>)}
                    </div>
                  </div>
                  <div className="card">
                    <h3>Events on this worker</h3>
                    <table className="small kv" style={{ marginTop: 8 }}><tbody>
                      {Object.entries(d.counters).map(([k, v]: any) => <tr key={k}><td>{k.replaceAll("_", " ")}</td><td className="num">{v}</td></tr>)}
                      <tr><td>LLM</td><td className="num">{d.llm} {d.llm_ok === false ? <span className="pill bad">unreachable: interviews run on scripted lines; evaluations wait</span> : d.llm_ok ? <span className="pill good">reachable</span> : null}</td></tr>
                      {d.providers.tts.cache && <tr><td>TTS cache hits / misses</td><td className="num">{d.providers.tts.cache.hits} / {d.providers.tts.cache.misses}</td></tr>}
                      {d.llm_lanes && <tr><td>Model calls in flight</td><td className="num">live {d.llm_lanes.live ?? 0} · setup {d.llm_lanes.interactive ?? 0} · scoring {d.llm_lanes.background ?? 0}{d.llm_lanes.background_queued ? ` (${d.llm_lanes.background_queued} queued behind live answers)` : ""}</td></tr>}
                      {d.counters?.assess_fallbacks > 0 && <tr><td>Replies on the plan&apos;s own words (model too slow)</td><td className="num">{d.counters.assess_fallbacks}</td></tr>}
                      <tr><td>STT / TTS</td><td className="num">{d.providers.stt.provider} / {d.providers.tts.provider}</td></tr>
                      {d.providers.stt.queue_wait_s != null && <tr><td>Queued behind provider key limit</td><td className="num">{d.providers.stt.queue_wait_s.toFixed(1)} s</td></tr>}
                    </tbody></table>
                  </div>
                </div>
              </div>
            </>
          )}
        </main>
      </Gate>
    </>
  );
}
