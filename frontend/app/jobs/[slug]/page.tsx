"use client";
// One posting: what it is, what the interview assesses, and Apply, which starts the interview with the candidate's profile.
import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import CandNav from "@/components/CandNav";
import { api, candToken } from "@/lib/api";

export default function Job() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const [j, setJ] = useState<any>(null);
  const [me, setMe] = useState<any>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api(`/api/jobs/${slug}`).then(setJ).catch(() => setErr("This posting isn't available."));
    if (candToken()) api("/api/me", { cand: true }).then(setMe).catch(() => {});
  }, [slug]);
  async function apply() {
    if (!candToken()) return router.push(`/account?next=/jobs/${slug}`);
    setBusy(true);
    try {
      const r = await api(`/api/jobs/${slug}/apply`, { method: "POST", cand: true });
      router.push(`/s/${r.token}`);
    } catch (e: any) {
      setErr(e?.message || "Couldn't apply just now. Try again.");
      setBusy(false);
    }
  }
  const needsResume = j?.resume_mode === "required" && me && !me.resume_words;
  return (
    <>
      <CandNav />
      <main className="narrow stack" style={{ paddingTop: 36, paddingBottom: 64 }}>
        {!j && !err && <p className="dim">Loading…</p>}
        {err && !j && <p>{err}</p>}
        {j && (<>
          <div>
            <div className="small">{j.company}</div>
            <h1 style={{ fontSize: 38 }}>{j.title}</h1>
            <p className="small">{j.duration_min}-minute spoken interview with Maya, an AI interviewer · {j.languages.map((l: string) => (l === "hi-IN" ? "Hindi" : "English")).join(" or ")}, your choice</p>
          </div>
          {j.description && <div className="card" style={{ whiteSpace: "pre-wrap" }}>{j.description}</div>}
          <div className="card">
            <h3>What the interview assesses</h3>
            <table className="kv small" style={{ marginTop: 8 }}><tbody>{j.assessed_on.map((c: any) => <tr key={c.name}><td>{c.name}</td><td>{c.description}</td></tr>)}</tbody></table>
            <p className="small dim" style={{ margin: "10px 0 0" }}>Only what you say is assessed, never your accent, speed or how you sound. A person at the company makes every decision.</p>
          </div>
          {needsResume && <div className="notice warn">This role asks for a resume. <a href="/me">Add it to your profile</a> first.</div>}
          {err && <p className="err" role="alert">{err}</p>}
          <div className="row wrapflex">
            <button className="btn primary lg" disabled={busy || !j.is_open || needsResume} onClick={apply}>{!j.is_open ? "No longer taking applications" : busy ? "Starting…" : me ? "Apply and start the interview" : "Sign in to apply"}</button>
            {me && <span className="small dim">Applying as {me.name}{me.resume_name ? `, with ${me.resume_name}` : ", without a resume"}.</span>}
          </div>
        </>)}
      </main>
    </>
  );
}
