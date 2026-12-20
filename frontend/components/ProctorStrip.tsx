"use client";
// The proctoring timeline: every event as a mark on the interview's length, so a reviewer sees at a glance
// whether looking away was one moment or a pattern, and can jump to what was being said at the time.
const COLOR: Record<string, string> = {
  phone_seen: "var(--bad)", multiple_faces: "var(--bad)", multiple_people: "var(--bad)", virtual_camera: "var(--bad)", screen_in_view: "var(--bad)",
  looking_down: "var(--amber)", looking_away: "#B9A27A", face_missing: "var(--amber)", tab_away: "var(--maya)", fullscreen_exit: "var(--maya)",
  split_screen: "var(--maya)", multiple_screens: "var(--maya)", typing: "#7A8C9E", paste: "#7A8C9E", copy: "#7A8C9E",
};

export default function ProctorStrip({ p, length, onPick }: { p: any; length: number; onPick: (at: number) => void }) {
  if (!p || p.mode === "off") return null;
  const total = Math.max(length, ...(p.events || []).map((e: any) => (e.at_s || 0) + (e.ms || 0) / 1000), 60);
  const kinds = Array.from(new Set((p.events || []).map((e: any) => e.kind))) as string[];
  return (
    <div className="stack" style={{ gap: 8 }}>
      <div className="row between wrapflex">
        <h3>Proctoring timeline</h3>
        <span className="small dim">{p.mode === "camera" ? "camera and screen checks, run on the candidate's device" : "screen checks only"}</span>
      </div>
      {p.gaze_exempt && <p className="small" style={{ margin: 0 }}>The candidate asked for no gaze checks (eyes or head a camera may misread), so where they looked was never recorded.</p>}
      {p.camera && (
        <div className="row small" style={{ gap: 18 }}>
          <span>Face in view <b>{p.camera.face_pct}%</b></span>
          <span>Facing the screen <b>{p.camera.attention_pct}%</b> of that</span>
        </div>
      )}
      <div style={{ position: "relative", height: 26, background: "var(--paper2, #EDE7DC)", borderRadius: 6 }} role="img"
           aria-label={`${(p.events || []).length} proctoring events across the interview`}>
        {(p.events || []).map((e: any, i: number) => (
          <button key={i} title={`${e.label} at ${Math.floor(e.at_s / 60)}:${String(Math.floor(e.at_s % 60)).padStart(2, "0")}${e.ms ? `, ${Math.round(e.ms / 1000)} s` : ""}`}
            onClick={() => onPick(e.at_s)} aria-label={e.label}
            style={{ position: "absolute", top: 3, height: 20, border: 0, padding: 0, cursor: "pointer", borderRadius: 3, opacity: 0.85,
                     left: `${(100 * Math.max(0, e.at_s - (e.ms || 0) / 1000)) / total}%`, width: `max(4px, ${(100 * (e.ms || 0) / 1000) / total}%)`,
                     background: COLOR[e.kind] || "var(--ink2)" }} />
        ))}
      </div>
      {kinds.length > 0 ? (
        <div className="row wrapflex small" style={{ gap: 12 }}>
          {kinds.map((k) => <span key={k} className="row" style={{ gap: 5 }}><i style={{ width: 10, height: 10, borderRadius: 2, background: COLOR[k] || "var(--ink2)", display: "inline-block" }} />{p.events.find((e: any) => e.kind === k).label}</span>)}
        </div>
      ) : <p className="small" style={{ margin: 0 }}>No events: the candidate stayed in view, facing the screen, in this tab.</p>}
    </div>
  );
}
