"use client";
import { useEffect, useRef } from "react";
import type { Phase } from "@/lib/voice";

const COLORS: Record<string, [string, string]> = {
  speaking: ["#f3a95b", "#b48cff"],
  listening: ["#74a7ff", "#4fd1a1"],
  thinking: ["#b48cff", "#74a7ff"],
  connecting: ["#6b7285", "#9aa1b2"],
  reconnecting: ["#ff6b6b", "#f3a95b"],
  ended: ["#4fd1a1", "#74a7ff"],
  blocked: ["#6b7285", "#6b7285"],
};

// A living orb: it breathes with the interviewer's voice when Maya speaks and with the candidate's when they do.
export default function Orb({ phase, levels }: { phase: Phase; levels: React.MutableRefObject<{ mic: number; ai: number }> }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const ph = useRef(phase);
  ph.current = phase;
  useEffect(() => {
    const c = ref.current!;
    const g = c.getContext("2d")!;
    let id = 0, t = 0, smooth = 0;
    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = c.clientWidth, h = c.clientHeight;
      if (c.width !== w * dpr) { c.width = w * dpr; c.height = h * dpr; }
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      t += 0.016;
      const p = ph.current;
      const lv = p === "speaking" ? levels.current.ai : p === "listening" ? levels.current.mic : 0;
      smooth += (lv - smooth) * 0.18;
      const [a, b] = COLORS[p] || COLORS.connecting;
      const cx = w / 2, cy = h / 2, base = Math.min(w, h) * 0.22;
      const think = p === "thinking" || p === "connecting" || p === "reconnecting";
      for (let ring = 5; ring >= 0; ring--) {
        const r = base * (1 + ring * 0.16) + smooth * base * 0.55 * (1 - ring * 0.1);
        g.beginPath();
        const pts = 90;
        for (let i = 0; i <= pts; i++) {
          const ang = (i / pts) * Math.PI * 2;
          const wob = Math.sin(ang * 3 + t * (1.4 + ring * 0.2)) * (2 + smooth * 14) + Math.sin(ang * 5 - t * 2) * (think ? 4 : 1.5);
          const rr = r + wob;
          const x = cx + Math.cos(ang) * rr, y = cy + Math.sin(ang) * rr;
          i ? g.lineTo(x, y) : g.moveTo(x, y);
        }
        const grad = g.createRadialGradient(cx, cy, r * 0.2, cx, cy, r * 1.1);
        grad.addColorStop(0, a + (ring ? "10" : "ee"));
        grad.addColorStop(1, b + (ring ? "05" : "55"));
        g.fillStyle = grad;
        g.fill();
        if (ring) { g.strokeStyle = a + "22"; g.lineWidth = 1; g.stroke(); }
      }
      if (think) {
        for (let i = 0; i < 3; i++) {
          const ang = t * 2.2 + (i * Math.PI * 2) / 3;
          g.beginPath();
          g.arc(cx + Math.cos(ang) * base * 1.55, cy + Math.sin(ang) * base * 1.55, 3, 0, Math.PI * 2);
          g.fillStyle = b;
          g.fill();
        }
      }
      id = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(id);
  }, [levels]);
  return <canvas ref={ref} style={{ width: "100%", height: "100%", display: "block" }} />;
}
