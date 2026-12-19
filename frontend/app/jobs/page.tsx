"use client";
// The job board: postings companies have published. Each one is a voice interview with Maya, in the candidate's language.
import { LANGS, langList, langName } from "@/lib/langs";
import { useEffect, useState } from "react";
import Link from "next/link";
import CandNav from "@/components/CandNav";
import { api } from "@/lib/api";

export default function Jobs() {
  const [q, setQ] = useState("");
  const [jobs, setJobs] = useState<any[] | null>(null);
  useEffect(() => { const t = setTimeout(() => api(`/api/jobs?q=${encodeURIComponent(q)}`).then(setJobs).catch(() => setJobs([])), 200); return () => clearTimeout(t); }, [q]);
  return (
    <>
      <CandNav />
      <main className="wrap stack" style={{ paddingTop: 36, paddingBottom: 64 }}>
        <div>
          <h1 style={{ fontSize: 38 }}>Open roles</h1>
          <p>Apply with your profile and take a short spoken first-round interview, in English, Hindi or five other Indian languages, whenever suits you. A person at the company reviews it.</p>
        </div>
        <input aria-label="Search roles" placeholder="Search by role, company or skill" value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 460 }} />
        {jobs === null && <p className="dim">Loading roles…</p>}
        {jobs?.length === 0 && <p className="dim">{q ? "No roles match that search." : "No open roles right now. Check back soon, or practise in the meantime."}</p>}
        <div className="stack" style={{ gap: 12 }}>
          {jobs?.map((j) => (
            <Link key={j.slug} href={`/jobs/${j.slug}`} className="card click" style={{ display: "block" }}>
              <div className="row between wrapflex">
                <div><h2 style={{ fontSize: 22 }}>{j.title}</h2><div className="small">{j.company || "Company"} · {j.duration_min}-minute voice interview · {langList(j.languages)}</div></div>
                <span className="btn sm">View and apply</span>
              </div>
              {j.summary && <p className="small" style={{ margin: "10px 0 0" }}>{j.summary}</p>}
            </Link>
          ))}
        </div>
      </main>
    </>
  );
}
