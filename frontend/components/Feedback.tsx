"use client";
import { useState } from "react";
import { API } from "@/lib/api";

const TAGS: [string, string][] = [
  ["felt_natural", "Felt like a real conversation"],
  ["clear_questions", "Questions were clear"],
  ["fair", "Felt fair"],
  ["too_fast", "Maya moved on too fast"],
  ["talked_over_me", "Maya talked over me"],
  ["misheard_me", "Maya misheard me"],
  ["tech_trouble", "Audio or connection trouble"],
  ["too_long", "Too long"],
];

/** How the interview felt, in the candidate's words. It never reaches the score; the hiring team and the ops page see it. */
export default function Feedback({ token, given }: { token: string; given?: boolean }) {
  const [rating, setRating] = useState(0);
  const [tags, setTags] = useState<string[]>([]);
  const [comment, setComment] = useState("");
  const [state, setState] = useState<"open" | "sending" | "sent" | "error">(given ? "sent" : "open");

  if (state === "sent")
    return <div className="panel" style={{ padding: 18, marginTop: 22 }} role="status"><b>Thank you for the feedback.</b> <span className="dim">It helps us make these interviews better, and it never affects your result.</span></div>;

  async function send() {
    setState("sending");
    const r = await fetch(`${API}/api/s/${token}/feedback`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rating, tags, comment }),
    }).catch(() => null);
    setState(r?.ok ? "sent" : "error");
  }

  const toggle = (t: string) => setTags((x) => (x.includes(t) ? x.filter((y) => y !== t) : [...x, t]));
  return (
    <div className="panel" style={{ padding: 20, marginTop: 22 }}>
      <b>How did the interview feel?</b>
      <p className="small dim" style={{ margin: "4px 0 12px" }}>Optional. Your answer never affects the outcome.</p>
      <div className="row" role="radiogroup" aria-label="Rating from 1 to 5" style={{ gap: 6 }}>
        {[1, 2, 3, 4, 5].map((n) => (
          <button key={n} role="radio" aria-checked={rating === n} aria-label={`${n} of 5`} className={`btn sm ${rating >= n ? "primary" : ""}`}
            style={{ minWidth: 42 }} onClick={() => setRating(n)}>{n}</button>
        ))}
        <span className="small dim" style={{ marginLeft: 8 }}>{["", "Poor", "Below par", "Okay", "Good", "Excellent"][rating]}</span>
      </div>
      {rating > 0 && (
        <>
          <div className="row wrapflex" style={{ gap: 8, marginTop: 14 }}>
            {TAGS.map(([k, label]) => (
              <button key={k} className={`btn sm ${tags.includes(k) ? "primary" : "ghost"}`} aria-pressed={tags.includes(k)} onClick={() => toggle(k)}>{label}</button>
            ))}
          </div>
          <textarea value={comment} onChange={(e) => setComment(e.target.value.slice(0, 600))} rows={3} placeholder="Anything else? (optional)"
            aria-label="Comment" style={{ width: "100%", marginTop: 12 }} />
          <div className="row" style={{ marginTop: 10, gap: 10 }}>
            <button className="btn primary sm" disabled={state === "sending"} onClick={send}>{state === "sending" ? "Sending…" : "Send feedback"}</button>
            {state === "error" && <span className="small err" role="alert">That didn&apos;t go through. Try again in a moment.</span>}
          </div>
        </>
      )}
    </div>
  );
}
