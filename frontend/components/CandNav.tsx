"use client";
// The candidate side's header: jobs, practice, and the signed-in candidate's applications.
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import Brand from "./Brand";
import { api, candToken, setCandToken } from "@/lib/api";

export default function CandNav() {
  const path = usePathname() || "";
  const router = useRouter();
  const [me, setMe] = useState<any>(null);
  useEffect(() => { if (candToken()) api("/api/me", { cand: true }).then(setMe).catch(() => setCandToken("")); }, [path]);
  const out = async () => { await api("/api/auth/logout", { method: "POST", cand: true }).catch(() => {}); setCandToken(""); setMe(null); router.push("/jobs"); };
  const L = (href: string, label: string) => <Link href={href} aria-current={path.startsWith(href) ? "page" : undefined}>{label}</Link>;
  return (
    <header className="shell">
      <div className="wrap">
        <Link href="/" aria-label="Cadence home"><Brand light /></Link>
        <nav aria-label="Candidate">
          {L("/jobs", "Jobs")}
          {L("/practice", "Practise")}
          {me ? <>{L("/me", "My applications")}<button className="linklike" onClick={out}>Sign out</button></> : L("/account", "Sign in")}
        </nav>
      </div>
    </header>
  );
}
