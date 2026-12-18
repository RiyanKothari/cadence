"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import Brand from "./Brand";

const LINKS = [["/recruiter", "Interviews"], ["/ops", "Operations"], ["/audit", "Self-audit"], ["/architecture", "Architecture"]];

export default function Nav() {
  const path = usePathname() || "";
  return (
    <header className="shell">
      <div className="wrap">
        <Link href="/" aria-label="Cadence home"><Brand light /></Link>
        <nav aria-label="Main">
          {LINKS.map(([href, label]) => (
            <Link key={href} href={href} aria-current={path.startsWith(href) ? "page" : undefined}>{label}</Link>
          ))}
        </nav>
      </div>
    </header>
  );
}
