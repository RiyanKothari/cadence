// The mark is a tiny tape: Maya's turn, then the candidate's. See DESIGN.md.
export default function Brand({ light = false }: { light?: boolean }) {
  return (
    <span className="brand" style={{ color: light ? "var(--paper)" : "var(--ink)" }}>
      <svg width="22" height="16" viewBox="0 0 22 16" aria-hidden="true">
        <rect x="0" y="3" width="8" height="10" rx="2" fill="var(--maya)" />
        <rect x="10" y="0" width="12" height="16" rx="2" fill={light ? "#5FB3C4" : "var(--cand)"} />
      </svg>
      Cadence
    </span>
  );
}
