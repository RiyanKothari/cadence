"use client";
// One calm line that moves with whoever is speaking: orange when Maya talks, teal when the candidate does.
// The only continuous motion in the room (DESIGN.md). Reduced-motion users get a still line.
import { useEffect, useRef } from "react";

export default function VoiceLine({ levels, who }: { levels: React.MutableRefObject<{ mic: number; ai: number }>; who: "ai" | "candidate" | "none" }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const whoRef = useRef(who);
  whoRef.current = who;
  useEffect(() => {
    const c = ref.current!;
    const g = c.getContext("2d")!;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0, t = 0, amp = 0;
    const css = getComputedStyle(document.documentElement);
    const col = { ai: css.getPropertyValue("--maya").trim(), candidate: css.getPropertyValue("--cand").trim(), none: css.getPropertyValue("--line2").trim() };
    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = c.clientWidth, h = c.clientHeight;
      if (c.width !== w * dpr) { c.width = w * dpr; c.height = h * dpr; }
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      const lv = whoRef.current === "ai" ? levels.current.ai : whoRef.current === "candidate" ? levels.current.mic : 0;
      amp += (Math.min(1, lv * 1.6) - amp) * 0.18;
      t += still ? 0 : 0.06;
      g.beginPath();
      for (let x = 0; x <= w; x += 2) {
        const env = Math.sin((Math.PI * x) / w);
        const y = h / 2 + Math.sin(x * 0.045 + t * 2) * Math.sin(x * 0.011 - t) * amp * (h * 0.42) * env;
        x === 0 ? g.moveTo(x, y) : g.lineTo(x, y);
      }
      g.strokeStyle = col[whoRef.current] || col.none;
      g.lineWidth = 2.5;
      g.lineCap = "round";
      g.stroke();
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [levels]);
  return <canvas ref={ref} style={{ width: "100%", height: 90, display: "block" }} aria-hidden="true" />;
}
