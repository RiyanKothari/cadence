export const API = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
export const WS = API.replace(/^http/, "ws");

export function adminKey(): string {
  return typeof window === "undefined" ? "" : localStorage.getItem("cadence:admin") || "";
}

export function candToken(): string {
  return typeof window === "undefined" ? "" : localStorage.getItem("cadence:cand") || "";
}
export function setCandToken(t: string) {
  if (t) localStorage.setItem("cadence:cand", t); else localStorage.removeItem("cadence:cand");
}

export async function api<T = any>(path: string, init: RequestInit & { admin?: boolean; cand?: boolean } = {}): Promise<T> {
  const isForm = typeof FormData !== "undefined" && init.body instanceof FormData;
  const headers: Record<string, string> = { ...(isForm ? {} : { "Content-Type": "application/json" }), ...(init.headers as Record<string, string>) };
  if (init.admin) headers["X-Admin"] = adminKey();
  if (init.cand) headers["Authorization"] = `Bearer ${candToken()}`;
  const r = await fetch(API + path, { ...init, headers });
  if (!r.ok) {
    const text = await r.text();
    let detail = text;
    try { detail = JSON.parse(text).detail || text; } catch {}
    if (Array.isArray(detail)) detail = String((detail[0]?.loc ? detail[0].loc.slice(1).join(" ") + ": " : "") + (detail[0]?.msg || "")).replace(/^Value error, /, "") || r.statusText;   // a validation error
    throw Object.assign(new Error(typeof detail === "string" ? detail : r.statusText), { status: r.status });
  }
  return r.json();
}

export const fmtTime = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
