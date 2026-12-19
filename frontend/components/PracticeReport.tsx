"use client";
// The report a candidate gets after a practice interview they set up themself: the same scores a recruiter would
// see, which of their own talking points they actually made, and how they spoke, each turned into a next step.
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

const VERDICT: Record<string, [string, string]> = {
  advance: ["Interview-ready", "On this run you'd likely move forward: specific, owned answers on the topics that matter."],
  review: ["Nearly there", "Some answers were strong, others needed specifics. The next steps below close the gap."],
  reject: ["Not yet", "Most answers stayed general. Work through the next steps, then try again."],
};

export default function PracticeReport({ token }: { token: string }) {
  const [p, setP] = useState<any>(null);
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      const r = await api(`/api/s/${token}/receipt`).catch(() => null);
      if (stop) return;
      if (r?.practice) setP(r.practice);
      if (!r?.practice || r.practice.status !== "ready") setTimeout(tick, 3000);
    };
    tick();
    return () => { stop = true; };
  }, [token]);
  if (!p) return null;
  if (p.status !== "ready")
    return <div className="notice" role="status" style={{ marginTop: 24 }}>Scoring your answers. This takes about a minute; this page updates by itself.</div>;
  const [title, blurb] = VERDICT[p.recommendation] || ["Your results", ""];
  const d = p.delivery || {};
  const pts: any[] = p.talking_points || [];
  const made = pts.filter((x) => x.mentioned).length;
  return (
    <div className="stack" style={{ marginTop: 24 }}>
      <section className="panel" style={{ padding: 22 }}>
        <div className="row between wrapflex">
          <div>
            <h2 style={{ fontSize: 28 }}>{title}</h2>
            <p style={{ margin: "6px 0 0" }}>{blurb}</p>
          </div>
          {p.overall != null && <div style={{ fontSize: 34, fontWeight: 700 }}>{p.overall}<span className="small dim"> / 4</span></div>}
        </div>
        {p.tips?.length > 0 && (
          <div style={{ marginTop: 16 }}>
            <h3>Your next steps</h3>
            <ol style={{ margin: "8px 0 0", paddingLeft: 20, display: "grid", gap: 6 }}>{p.tips.map((t: string, i: number) => <li key={i}>{t}</li>)}</ol>
          </div>
        )}
      </section>

      <section className="panel" style={{ padding: 22 }}>
        <h3>Each topic, scored the way a hiring team would</h3>
        <p className="small dim" style={{ margin: "4px 0 10px" }}>1 no usable evidence · 2 correct but general · 3 specific, your own part and why · 4 also trade-offs and a measured result</p>
        {p.criteria.map((c: any, i: number) => (
          <div key={i} style={{ padding: "12px 0", borderTop: "1px solid var(--line)" }}>
            <div className="row between"><b>{c.name}</b><span className="num">{c.score != null ? `${c.score} / 4` : <span className="dim">{c.status === "not_reached" ? "not reached" : "not enough to judge"}</span>}</span></div>
            {c.note && <div className="small muted">{c.note}</div>}
            {c.your_words && <div className="quote small">You said: &ldquo;{c.your_words}&rdquo;</div>}
            {c.stronger && c.score != null && c.score < 4 && <div className="small" style={{ marginTop: 4 }}>To score higher: {c.stronger}</div>}
          </div>
        ))}
      </section>

      {pts.length > 0 && (
        <section className="panel" style={{ padding: 22 }}>
          <h3>Your talking points: {made} of {pts.length} made</h3>
          <p className="small dim" style={{ margin: "4px 0 10px" }}>From your own resume. Green: you said it with specifics. Amber: mentioned, but no number or result. Grey: never came up.</p>
          <div style={{ display: "grid", gap: 8 }}>
            {pts.map((x: any, i: number) => (
              <div key={i} className="row" style={{ gap: 10, alignItems: "flex-start" }}>
                <span className={`pill ${x.mentioned ? (x.with_specifics ? "advance" : "review") : ""}`} style={{ minWidth: 92, textAlign: "center" }}>
                  {x.mentioned ? (x.with_specifics ? "with specifics" : "mentioned") : "not said"}
                </span>
                <div>
                  <b>{x.label}</b> <span className="small dim">{x.kind}{x.job_relevant ? " · the job asks for this" : ""}</span>
                  {x.quote && <div className="small muted">&ldquo;{x.quote}&rdquo;</div>}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="panel" style={{ padding: 22 }}>
        <h3>How you spoke</h3>
        <p className="small dim" style={{ margin: "4px 0 10px" }}>Habits to notice, not part of any score: a hiring interview never scores accent, speed or pauses.</p>
        <table className="kv small"><tbody>
          <tr><td>Pace</td><td>{d.words_per_min ? `${d.words_per_min} words a minute` : "–"}</td></tr>
          <tr><td>Filler words</td><td>{d.fillers_per_100_words} per 100 words{d.top_fillers?.length ? ` (most: ${d.top_fillers.map((x: any) => `"${x[0]}" ×${x[1]}`).join(", ")})` : ""}</td></tr>
          <tr><td>Answers</td><td>{d.answers}, about {d.avg_answer_words} words each (longest {d.longest_answer_words})</td></tr>
          <tr><td>Answers that ended in a result</td><td>{d.answers_with_a_result} of {d.answers}</td></tr>
          <tr><td>&ldquo;I&rdquo; versus &ldquo;we&rdquo;</td><td>{d.i_vs_we?.[0]} to {d.i_vs_we?.[1]}</td></tr>
        </tbody></table>
      </section>
    </div>
  );
}
