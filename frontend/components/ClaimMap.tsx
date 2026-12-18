"use client";
// The claim map: every specific fact the candidate stated, on a timeline, one lane per kind of fact.
// Green ring = confirmed by the candidate on read-back. Amber = corrected on read-back. Red arc = two claims conflict.
const LABEL: Record<string, string> = {
  team_size: "team size", my_role: "role", ownership: "ownership", duration: "duration", scale: "scale", latency: "latency",
  cost: "cost", outcome_metric: "result", tech: "tech", years_experience: "experience", count: "count",
};

export default function ClaimMap({ claims, contradictions, onPick }: { claims: any[]; contradictions: any[]; onPick?: (turnId: string) => void }) {
  if (!claims?.length) return <p className="small dim">No specific claims were extracted from this interview.</p>;
  const keys = Array.from(new Set(claims.map((c) => c.key)));
  const seqs = Array.from(new Set(claims.map((c) => c.seq))).sort((a, b) => a - b);
  const W = 760, lane = 46, top = 22, left = 110;
  const nC = contradictions?.length || 0;
  const H = top + keys.length * lane + 10 + nC * 22;
  const x = (seq: number) => left + ((seqs.indexOf(seq) + 0.5) / Math.max(seqs.length, 1)) * (W - left - 20);
  const y = (k: string) => top + keys.indexOf(k) * lane + lane / 2;
  const pos = claims.map((c, i) => {
    const same = claims.slice(0, i).filter((d) => d.key === c.key && d.seq === c.seq).length;
    return { cx: x(c.seq) + same * 16, cy: y(c.key) };
  });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto" }}>
      {keys.map((k) => (
        <g key={k}>
          <line x1={left - 6} x2={W - 10} y1={y(k)} y2={y(k)} stroke="#DCD5C7" strokeDasharray="2 4" />
          <text x={left - 14} y={y(k) + 4} textAnchor="end" fontSize="12" fill="#6A6457">{LABEL[k] || k}</text>
        </g>
      ))}
      {contradictions?.map((k, i) => {
        const a = pos[k.a], b = pos[k.b];
        if (!a || !b) return null;
        // Arcs hang below the lanes, each a step lower, so labels never collide with values or each other.
        const mx = (a.cx + b.cx) / 2, depth = Math.max(a.cy, b.cy) + 24 + i * 22;
        const my = 2 * depth - (a.cy + b.cy) / 2;
        return (
          <g key={i}>
            <path d={`M${a.cx},${a.cy + 11} Q${mx},${my} ${b.cx},${b.cy + 11}`} stroke="#B0261C" strokeWidth="1.6" fill="none" strokeDasharray={k.resolved_by ? "0" : "5 4"} />
            <text x={mx} y={depth + 14} textAnchor="middle" fontSize="11" fill="#B0261C" style={{ paintOrder: "stroke" }} stroke="#FCFAF6" strokeWidth="4">
              {k.resolved_by ? `conflict ${i + 1} · asked & answered` : `conflict ${i + 1}`}</text>
          </g>
        );
      })}
      {claims.map((c, i) => {
        const { cx, cy } = pos[i];
        const ring = c.confirmed === "confirmed" ? "#2B6A3D" : c.confirmed === "corrected" ? "#8A5A00" : "#CBC3B3";
        return (
          <g key={i} style={{ cursor: "pointer" }} onClick={() => onPick?.(c.turn_id)}>
            <title>{`${c.value}${c.project ? ` (${c.project})` : ""}\n"${c.quote}"${c.confirmed ? `\nread-back: ${c.confirmed}` : ""}`}</title>
            <circle cx={cx} cy={cy} r="11" fill="#FCFAF6" stroke={ring} strokeWidth="2.5" />
            <circle cx={cx} cy={cy} r="4" fill={ring === "#CBC3B3" ? "#0B6477" : ring} />
            <text x={cx} y={cy - 16} textAnchor="middle" fontSize="11" fill="#1C1A16">{c.value.length > 18 ? c.value.slice(0, 17) + "…" : c.value}</text>
          </g>
        );
      })}
    </svg>
  );
}
