"use client";
// The tape: an interview drawn as time. Maya's turns orange, the candidate's teal, width = how long each spoke.
// On the review, evidence pins sit at the second a quote was said; clicking one plays it. See DESIGN.md.
export type Seg = { who: "ai" | "candidate"; start: number; dur: number; id?: string; cut?: boolean };
export type Pin = { at: number; label: string; turnId: string; tone?: "good" | "warn" | "bad" | "ink" };

export default function Tape({ segs, total, now, pins = [], onPick, height = 34, live = false }:
  { segs: Seg[]; total: number; now?: number; pins?: Pin[]; onPick?: (turnId: string) => void; height?: number; live?: boolean }) {
  const T = Math.max(total, 1);
  const pct = (s: number) => `${Math.min(100, Math.max(0, (s / T) * 100))}%`;
  const pinRow = pins.length ? 22 : 0;
  return (
    <div style={{ position: "relative", paddingTop: pinRow }} role="img"
      aria-label={`Conversation timeline: ${segs.filter((s) => s.who === "ai").length} turns by Maya, ${segs.filter((s) => s.who === "candidate").length} by the candidate`}>
      {pins.map((p, i) => (
        <button key={i} title={p.label} onClick={() => onPick?.(p.turnId)} aria-label={`Evidence at ${Math.round(p.at)} seconds: ${p.label}`}
          style={{ position: "absolute", top: 0, left: `calc(${pct(p.at)} - 6px)`, width: 12, height: 18, padding: 0, border: 0, background: "none", cursor: "pointer" }}>
          <svg width="12" height="18" viewBox="0 0 12 18" aria-hidden="true">
            <path d="M6 18 L6 9" stroke="var(--ink)" strokeWidth="1.5" />
            <circle cx="6" cy="6" r="5" fill={p.tone === "good" ? "var(--good)" : p.tone === "warn" ? "var(--warn)" : p.tone === "bad" ? "var(--bad)" : "var(--ink)"} />
          </svg>
        </button>
      ))}
      <div style={{ position: "relative", height, background: "var(--sunk)", borderRadius: 6, overflow: "hidden" }}>
        {segs.map((s, i) => (
          <div key={i} onClick={() => s.id && onPick?.(s.id)}
            style={{ position: "absolute", top: s.who === "ai" ? 0 : "50%", height: "50%", left: pct(s.start), width: `max(2px, ${pct(s.dur)})`,
              background: s.who === "ai" ? "var(--maya)" : "var(--cand)", opacity: s.cut ? 0.55 : 1, cursor: s.id && onPick ? "pointer" : "default",
              borderRadius: 2 }} />
        ))}
        {now != null && <div style={{ position: "absolute", top: 0, bottom: 0, left: pct(now), width: 2, background: "var(--ink)", transition: live ? "left 1s linear" : undefined }} />}
      </div>
    </div>
  );
}

export function TapeKey() {
  return (
    <span className="row small dim" style={{ gap: 14 }}>
      <span className="row" style={{ gap: 6 }}><i style={{ width: 12, height: 6, background: "var(--maya)", borderRadius: 2, display: "inline-block" }} />Maya</span>
      <span className="row" style={{ gap: 6 }}><i style={{ width: 12, height: 6, background: "var(--cand)", borderRadius: 2, display: "inline-block" }} />Candidate</span>
    </span>
  );
}
