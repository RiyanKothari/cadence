export const API = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
export const WS = API.replace(/^http/, "ws");

export function adminKey(): string {
  return typeof window === "undefined" ? "" : localStorage.getItem("cadence:admin") || "";
}

export async function api<T = any>(path: string, init: RequestInit & { admin?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json", ...(init.headers as Record<string, string>) };
  if (init.admin) headers["X-Admin"] = adminKey();
  const r = await fetch(API + path, { ...init, headers });
  if (!r.ok) {
    const text = await r.text();
    throw Object.assign(new Error(text || r.statusText), { status: r.status });
  }
  return r.json();
}

export const fmtTime = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
