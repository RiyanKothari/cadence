import Link from "next/link";
import Nav from "@/components/Nav";

const PILLARS = [
  ["Read-back", "Maya reads key facts back, like a pilot confirming an instruction: “so p95 went from 900 to 120 ms?” Evidence the candidate confirmed, not a speech-to-text guess."],
  ["Claim map", "Every specific claim is tracked across the interview. When two don't fit (“a team of five” … “I built it alone”), Maya asks once, neutrally."],
  ["Receipts", "Every score cites the candidate's own words, checked against the transcript and playable as audio. A score without words is thrown out."],
  ["Swap test", "The same answers in Hinglish, more polished or more nervous must score the same; with the specifics removed they must drop. Run it on any interview."],
  ["Unbreakable", "Talk over Maya, lose Wi-Fi, refresh, redeploy the server: the interview carries on from the database, and the clock pauses while you are gone."],
  ["Self-audit", "Synthetic candidates (the waffler, the keyword-stuffer, the prompt-injector, the nervous expert) sit real interviews on every release. The results are public."],
];

export default function Home() {
  return (
    <>
      <Nav />
      <main className="wrap">
        <section className="section" style={{ paddingTop: "9vh", maxWidth: 860 }}>
          <div className="tiny">First-round voice interviews · built on Gnani Prisma &amp; Timbre</div>
          <h1 style={{ marginTop: 14 }}>The AI interview a hiring manager can <em style={{ color: "var(--amber)" }}>audit</em>.</h1>
          <p style={{ fontSize: 19, maxWidth: 680 }}>
            Maya runs a natural, spoken first-round screen in English or Hinglish, knows when to dig deeper and when to move on, and hands you an
            evaluation where every claim has a receipt.
          </p>
          <div className="row" style={{ marginTop: 26 }}>
            <Link href="/recruiter" className="btn primary">Set up an interview</Link>
            <Link href="/audit" className="btn">See the self-audit</Link>
            <Link href="/architecture" className="btn ghost">How it works</Link>
          </div>
        </section>
        <section className="grid g3" style={{ paddingBottom: 60 }}>
          {PILLARS.map(([t, d]) => (
            <div key={t} className="card fade-in">
              <h3 style={{ color: "var(--amber)" }}>{t}</h3>
              <p className="small" style={{ marginBottom: 0 }}>{d}</p>
            </div>
          ))}
        </section>
      </main>
    </>
  );
}
