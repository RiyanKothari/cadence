"use client";
// The scorecard a hiring manager can read in a minute and defend in a meeting:
// the rubric for each criterion with the level reached marked, why, what was missing, the exact questions asked,
// and the candidate's own words behind it (playable). Nothing here is model prose without a check behind it.
import { useState } from "react";
import { fmtTime } from "@/lib/api";

const LEVEL = ["", "No usable evidence", "General", "Specific", "Specific and reflective"];
const ACT_TEXT: Record<string, string> = {
  open: "Question", next: "Question", probe: "Follow-up", clarify: "Rephrased", readback: "Read-back", contradiction: "Consistency check", skip_audio: "Question",
};

const Play = ({ on }: { on: boolean }) => (
  <svg width="10" height="12" viewBox="0 0 10 12" aria-hidden="true">{on ? <path d="M1 1h3v10H1zM6 1h3v10H6z" fill="currentColor" /> : <path d="M1 1 L9 6 L1 11 Z" fill="currentColor" />}</svg>
);

function Ladder({ anchors, score }: { anchors: Record<string, string>; score: number | null }) {
  return (
    <ol aria-label="Rubric" style={{ listStyle: "none", margin: "12px 0 0", padding: 0, display: "grid", gap: 4 }}>
      {[4, 3, 2, 1].map((k) => {
        const hit = score === k;
        return (
          <li key={k} style={{ display: "grid", gridTemplateColumns: "28px 1fr", gap: 10, alignItems: "baseline", padding: "6px 10px", borderRadius: 7,
            background: hit ? "var(--ink)" : "transparent", color: hit ? "var(--paper)" : score !== null && k > score ? "var(--ink3)" : "var(--ink2)" }}>
            <b style={{ fontFamily: "var(--display)" }}>{k}</b>
            <span className="small" style={{ color: "inherit" }}>{anchors?.[String(k)] || LEVEL[k]}{hit && <b> · reached</b>}</span>
          </li>
        );
      })}
    </ol>
  );
}

export default function Scorecard({ res, criteria, audio, jump }: { res: any; criteria: any[]; audio: { play: (id: string) => void; playing: string }; jump: (id: string) => void }) {
  const [open, setOpen] = useState<string>((res.criteria || [])[0]?.criterion_id || "");
  const anchors = Object.fromEntries((criteria || []).map((c: any) => [c.id, c.anchors || {}]));
  return (
    <section className="card" style={{ padding: 0 }}>
      <div style={{ padding: "20px 22px 6px" }}>
        <h2>Scorecard</h2>
        <p className="small" style={{ margin: "4px 0 0" }}>Every candidate for this role is scored on the same criteria and the same 1 to 4 scale. Click a row to see why.</p>
      </div>
      <table>
        <thead><tr><th style={{ paddingLeft: 22 }}>Criterion</th><th className="num">Weight</th><th className="num">Score</th><th>Level</th><th>Based on</th></tr></thead>
        <tbody>
          {(res.criteria || []).map((c: any) => {
            const isOpen = open === c.criterion_id;
            return [
              <tr key={c.criterion_id} className="click" onClick={() => setOpen(isOpen ? "" : c.criterion_id)} aria-expanded={isOpen}>
                <td style={{ paddingLeft: 22 }}><b>{c.name}</b>{c.must_have && <span className="pill warn" style={{ marginLeft: 8 }}>must-have</span>}</td>
                <td className="num">{c.weight}</td>
                <td className="num"><b style={{ fontSize: 17 }}>{c.score ?? "–"}</b><span className="dim"> / 4</span></td>
                <td>{c.score ? LEVEL[c.score] : c.status === "not_reached" ? "Not reached (time)" : "Not enough evidence"}</td>
                <td className="small muted">{c.evidence?.length ? `${c.evidence.length} verified quote${c.evidence.length > 1 ? "s" : ""}` : "no quote"} · {c.confidence} confidence</td>
              </tr>,
              isOpen && (
                <tr key={c.criterion_id + "-d"}>
                  <td colSpan={5} style={{ background: "var(--paper)", padding: "18px 22px 22px" }}>
                    <div className="split" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1.4fr)" }}>
                      <div>
                        <div className="label">The rubric for {c.name}</div>
                        <Ladder anchors={anchors[c.criterion_id]} score={c.score} />
                        {c.samples?.length > 1 && (
                          <p className="small dim" style={{ margin: "10px 0 0" }}>
                            Scored independently {(c.samples || []).length} times: {(c.samples || []).map((x: any) => x ?? "–").join(", ")}. The median is used; disagreement lowers confidence.
                          </p>
                        )}
                      </div>
                      <div className="stack">
                        <div><div className="label">Why this score</div><p style={{ margin: "4px 0 0", color: "var(--ink)" }}>{c.rationale || "–"}</p></div>
                        {c.missing && <div><div className="label">What would have scored higher</div><p style={{ margin: "4px 0 0" }}>{c.missing}</p></div>}
                        {c.evidence.length > 0 && (
                          <div>
                            <div className="label">In the candidate&apos;s words</div>
                            {(c.evidence || []).map((e: any, i: number) => (
                              <div key={i} className="quote">
                                &ldquo;{e.quote}&rdquo;
                                <div className="meta no-print">
                                  <button className="btn sm" onClick={() => audio.play(e.turn_id)}><Play on={audio.playing === e.turn_id} />{audio.playing === e.turn_id ? "Playing" : "Hear it"}</button>
                                  <button className="btn ghost sm" onClick={() => jump(e.turn_id)}>at {fmtTime(e.start_s)} in the transcript</button>
                                  <span className="pill good">checked against the transcript</span>
                                  {e.confirmed && <span className="pill live">confirmed by the candidate</span>}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                        {c.asked?.length > 0 && (
                          <div>
                            <div className="label">What Maya asked{c.tailored_from?.anchor ? `, tailored to "${c.tailored_from.anchor}" from the resume` : ""}</div>
                            <ul style={{ margin: "6px 0 0", paddingLeft: 18, display: "grid", gap: 6 }}>
                              {(c.asked || []).map((q: any, i: number) => (
                                <li key={i} className="small"><b>{ACT_TEXT[q.act] || q.act}:</b> {q.text}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    </div>
                  </td>
                </tr>
              ),
            ];
          })}
        </tbody>
      </table>
    </section>
  );
}

export function ResumePanel({ p, tailored, plan, criteria }: { p: any; tailored: Record<string, any>; plan: any[]; criteria: any[] }) {
  const crit = Object.fromEntries((criteria || []).map((c: any) => [c.id, c.name]));
  const items = (plan || []).filter((x: any) => tailored?.[x.id]);
  return (
    <section className="card">
      <div className="row between wrapflex">
        <h2>Resume, and how it shaped the interview</h2>
        <span className="small dim">{p.model === "fake-llm" || p.method !== "model" ? "read by rules (language model not available)" : `read by ${p.model || "the language model"}`}{p.unsupported_dropped ? ` · ${p.unsupported_dropped} item(s) dropped: not found in the resume` : ""}</span>
      </div>
      {p.headline && <p style={{ margin: "8px 0 0", color: "var(--ink)" }}>{p.headline}</p>}
      {p.skills?.length > 0 && <div className="row wrapflex" style={{ gap: 6, marginTop: 10 }}>{p.skills.map((s: string) => <span key={s} className="chip">{s}</span>)}</div>}
      {items.length > 0 && (
        <table style={{ marginTop: 14 }}>
          <thead><tr><th>Criterion</th><th>Standard question</th><th>Asked as, for this candidate</th><th>Resume line it rests on</th></tr></thead>
          <tbody>
            {(items || []).map((x: any) => (
              <tr key={x.id}>
                <td><b>{crit[x.criterion_id]}</b></td>
                <td className="small muted">{tailored[x.id].original}</td>
                <td className="small" style={{ color: "var(--ink)" }}>{tailored[x.id].question}</td>
                <td className="small muted">&ldquo;{tailored[x.id].resume_line}&rdquo;</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="small dim" style={{ margin: "10px 0 0" }}>The competency, the rubric and the difficulty are the same for every candidate; only the example each question is about changes.</p>
    </section>
  );
}
