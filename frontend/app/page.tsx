import Link from "next/link";
import Brand from "@/components/Brand";
import Tape, { Seg, TapeKey } from "@/components/Tape";

// A sample interview, drawn from a synthetic candidate run. Labelled as a sample wherever it appears.
const SAMPLE: Seg[] = [
  { who: "ai", start: 0, dur: 14 }, { who: "candidate", start: 15, dur: 38 }, { who: "ai", start: 54, dur: 6 },
  { who: "candidate", start: 61, dur: 27 }, { who: "ai", start: 89, dur: 5 }, { who: "candidate", start: 95, dur: 9 },
  { who: "ai", start: 105, dur: 9, cut: true }, { who: "candidate", start: 112, dur: 44 }, { who: "ai", start: 157, dur: 7 },
  { who: "candidate", start: 165, dur: 31 }, { who: "ai", start: 197, dur: 8 }, { who: "candidate", start: 206, dur: 52 },
  { who: "ai", start: 259, dur: 6 }, { who: "candidate", start: 266, dur: 12 }, { who: "ai", start: 279, dur: 10 },
];

const FOR_CANDIDATE = [
  ["Told first, asked first", "The first screen says it is an AI and lists what it assesses. Nothing is recorded until they agree."],
  ["Time when they need it", "Anyone can ask for longer pauses and 25% more time. Maya never talks over them."],
  ["A person, if they prefer", "One click, or just say so. The hiring team sees it as a preference, never a mark."],
  ["Their questions answered", "Maya answers only from the facts you wrote, and passes the rest to you instead of guessing."],
  ["An outcome, not silence", "Your decision and message reach their link, with feedback in their own words if you choose."],
  ["Their data, their call", "A receipt of what was kept, and one-click withdrawal that deletes it. Voice is deleted after 90 days."],
];

const FOR_TEAM = [
  ["Why this score?", "Every score quotes the candidate. Code checks each quote against the transcript; a score without one is discarded. Play the clip."],
  ["Did they mean that number?", "Maya reads key numbers back (“so p95 went from 900 to 120 ms?”) and marks them confirmed or corrected."],
  ["Is the story consistent?", "Claims are tracked across the interview. When two conflict, Maya asks once, neutrally, and you see both."],
  ["Would it change with other priorities?", "Re-weight the criteria and the recommendation updates instantly from the same verified scores."],
  ["Is it fair to how people speak?", "The swap test re-scores the interview in Hinglish, more polished and more nervous. The score must not move."],
];

export default function Home() {
  return (
    <>
      <header className="nav">
        <Brand />
        <nav className="row" style={{ gap: 6 }}>
          <Link className="btn ghost sm" href="/architecture">How it works</Link>
          <Link className="btn ghost sm" href="/audit">Self-audit</Link>
          <Link className="btn sm ghost" href="/jobs">Jobs</Link>
          <Link className="btn sm ghost" href="/practice">Practise</Link>
          <Link className="btn sm" href="/recruiter">Hiring team</Link>
        </nav>
      </header>

      <main>
        <section className="wrap" style={{ paddingTop: "7vh", paddingBottom: 40 }}>
          <h1 style={{ maxWidth: 820 }}>First-round interviews, spoken by an AI, decided by people.</h1>
          <p style={{ fontSize: 19, marginTop: 18, maxWidth: 640 }}>
            Maya interviews candidates by voice in English, Hindi and five more Indian languages, follows up like a good interviewer, and keeps to time.
            You get a recommendation where every score can be played back in the candidate&apos;s own voice.
          </p>
          <div className="row wrapflex" style={{ marginTop: 26 }}>
            <Link href="/recruiter" className="btn primary lg">Set up an interview</Link>
            <Link href="/jobs" className="btn lg">Find a job</Link>
            <Link href="/practice" className="btn lg">Practise for a job</Link>
            <Link href="/architecture" className="btn lg">See how it is built</Link>
          </div>
        </section>

        <section className="wrap" style={{ paddingBottom: 56 }}>
          <div className="card" style={{ padding: 26 }}>
            <div className="row between wrapflex" style={{ marginBottom: 14 }}>
              <div>
                <h2>Asha R. · Backend Engineer Intern</h2>
                <div className="small dim">Sample review from a synthetic candidate · 4 min 49 s · 3 of 3 topics</div>
              </div>
              <span className="pill advance" style={{ fontSize: 14, padding: "4px 10px" }}>Advance · 3 / 4 · high confidence</span>
            </div>
            <Tape segs={SAMPLE} total={300} height={30}
              pins={[{ at: 34, label: "Technical depth", turnId: "", tone: "good" }, { at: 130, label: "Problem solving", turnId: "", tone: "good" }, { at: 232, label: "Ownership", turnId: "", tone: "warn" }]} />
            <div className="row between" style={{ marginTop: 8 }}><TapeKey /><span className="small dim">pins: the moments each score is based on</span></div>
            <div className="grid g3" style={{ marginTop: 20 }}>
              {[["Technical depth", "3 / 4", "“We moved reconciliation to a stream, so a late payment updates one row instead of re-running the batch.”", "0:34"],
                ["Problem solving", "3 / 4", "“I bisected by deploy, then by flag, and it only failed when the retry and the webhook raced.”", "2:10"],
                ["Ownership", "2 / 4", "“The team decided on Kafka; I wrote the consumer and its tests.”", "3:52"]].map(([c, sc, q, at]) => (
                <div key={c}>
                  <div className="row between"><h3>{c}</h3><span className="small" style={{ fontWeight: 600 }}>{sc}</span></div>
                  <div className="quote">{q}<div className="meta">said at {at} · quote verified against the transcript</div></div>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section style={{ background: "var(--surface)", borderTop: "1px solid var(--line)", borderBottom: "1px solid var(--line)" }}>
          <div className="wrap section">
            <div className="split" style={{ gridTemplateColumns: "minmax(0, 0.8fr) minmax(0, 1.6fr)" }}>
              <div>
                <h2 style={{ fontSize: 32 }}>Built for the person being interviewed.</h2>
                <p style={{ marginTop: 12 }}>
                  In 2026, 38% of US job seekers walked away from a hiring process over an AI interview. The reasons were specific:
                  not being told, no human option, no outcome. Each one is handled in the product.
                </p>
                <p className="small dim">Source: Greenhouse candidate survey, 2026, n = 1,200.</p>
              </div>
              <dl className="grid g2" style={{ margin: 0, rowGap: 26 }}>
                {FOR_CANDIDATE.map(([t, d]) => (
                  <div key={t}>
                    <dt style={{ fontFamily: "var(--display)", fontWeight: 600, fontSize: 18 }}>{t}</dt>
                    <dd style={{ margin: "6px 0 0", color: "var(--ink2)" }}>{d}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
        </section>

        <section className="wrap section">
          <h2 style={{ fontSize: 32, maxWidth: 640 }}>Built for the decision you have to defend.</h2>
          <table style={{ marginTop: 22, fontSize: 16 }}>
            <tbody>
              {FOR_TEAM.map(([q, a]) => (
                <tr key={q}>
                  <td style={{ width: "32%", fontFamily: "var(--display)", fontWeight: 600, fontSize: 18, padding: "18px 20px 18px 0" }}>{q}</td>
                  <td style={{ color: "var(--ink2)", padding: "18px 0" }}>{a}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="wrap" style={{ paddingBottom: 56 }}>
          <div className="card" style={{ background: "var(--ink)", color: "var(--paper)", borderColor: "var(--ink)", padding: 30 }}>
            <div className="split" style={{ alignItems: "center" }}>
              <div>
                <h2 style={{ color: "var(--paper)", fontSize: 28 }}>Talk over her, lose Wi-Fi, refresh, redeploy.</h2>
                <p style={{ color: "#C9C2B4", marginTop: 10, marginBottom: 0 }}>
                  Every interview lives in the database, not in a server. Maya stops mid-word when interrupted and records what was actually heard.
                  A dropped connection resumes where it was, and the clock only runs while the candidate is there. Each case is an automated test,
                  including a server killed mid-answer and replaced.
                </p>
              </div>
              <div className="small" style={{ color: "#C9C2B4" }}>
                <div style={{ fontFamily: "var(--display)", fontSize: 18, color: "var(--paper)", marginBottom: 8 }}>On Gnani&apos;s stack</div>
                Prisma hears the candidate; Timbre is Maya&apos;s voice, with every question synthesised before it is needed; Evon reads each answer
                in a single call. If the model is slow, the interview carries on with the recruiter&apos;s own questions.
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="wrap row between wrapflex small dim" style={{ paddingBottom: 40 }}>
        <span>Cadence · an AI interviewer whose scores you can check</span>
        <span className="row" style={{ gap: 16 }}><Link href="/architecture" className="link">Architecture</Link><Link href="/audit" className="link">Self-audit</Link><Link href="/ops" className="link">Operations</Link></span>
      </footer>
    </>
  );
}
