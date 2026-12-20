import Nav from "@/components/Nav";

type B = { x: number; y: number; w: number; h: number; t: string; s?: string; c?: string };
const C = { amber: "#B3410E", blue: "#0B6477", green: "#2B6A3D", violet: "#4F4A41", red: "#B0261C", grey: "#6A6457" };

function Box({ x, y, w, h, t, s, c = C.blue }: B) {
  return (
    <g>
      <rect x={x} y={y} width={w} height={h} rx="10" fill="#FCFAF6" stroke={c} strokeOpacity=".7" />
      <text x={x + w / 2} y={y + (s ? h / 2 - 3 : h / 2 + 5)} textAnchor="middle" fontSize="14" fill="#1C1A16" fontWeight="500">{t}</text>
      {s && <text x={x + w / 2} y={y + h / 2 + 15} textAnchor="middle" fontSize="11" fill="#4F4A41">{s}</text>}
    </g>
  );
}
function Arrow({ d, c = C.grey, label, lx, ly, dash }: { d: string; c?: string; label?: string; lx?: number; ly?: number; dash?: boolean }) {
  return (
    <g>
      <path d={d} stroke={c} strokeWidth="1.6" fill="none" markerEnd="url(#ah)" strokeDasharray={dash ? "5 4" : undefined} />
      {label && <text x={lx} y={ly} fontSize="11" fill="#4F4A41" textAnchor="middle">{label}</text>}
    </g>
  );
}
function Svg({ h, children }: { h: number; children: React.ReactNode }) {
  return (
    <svg viewBox={`0 0 1000 ${h}`} style={{ width: "100%", height: "auto", display: "block" }}>
      <defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#6A6457" /></marker></defs>
      {children}
    </svg>
  );
}
function Sec({ n, title, children, lead }: { n: string; title: string; lead: string; children: React.ReactNode }) {
  return (
    <section id={n} className="card stack" style={{ marginBottom: 22, scrollMarginTop: 20 }}>
      <h2>{title}</h2>
      <p style={{ margin: 0, maxWidth: 820 }}>{lead}</p>
      {children}
    </section>
  );
}

export default function Architecture() {
  return (
    <>
      <Nav />
      <main className="wrap" style={{ paddingTop: 32, paddingBottom: 56 }}>
        <h1 style={{ marginBottom: 12 }}>How Cadence works</h1>
        <p style={{ maxWidth: 760, fontSize: 17 }}>
          One rule shapes everything: <b style={{ color: "var(--ink)" }}>no interview lives in a process</b>. Every utterance, every decision and the
          interviewer's whole memory are written to Postgres as they happen. A worker is just audio plumbing around that record, so it can die,
          be redeployed or be replaced mid-sentence, and the next one carries on.
        </p>

        <div className="card" style={{ margin: "8px 0 20px" }}>
          <h3 style={{ marginTop: 0 }}>The brief, and where each part is answered</h3>
          <table className="table"><tbody>
            {[
              ["Hiring team: set up, share, review, decide", "Criteria and a question plan written by Gnani Evon for the role; a share link; an inbox of interviews waiting for a decision; advance, hold or reject on the evidence.", "#evaluation"],
              ["Candidate knows it is an AI and consents", "Disclosure and consent before any audio is recorded; practice mode; seven Indian languages.", "#candidate"],
              ["Live, natural, on a time budget", "Gnani STT and TTS, barge-in, and a policy that decides to probe or move on against the remaining minutes.", "#one-reply"],
              ["Talking over, drops, refreshes, redeploys", "State is in Postgres after every turn, so a new worker resumes at the same line.", "#disruptions"],
              ["Fair, hard to game, backed by what was said", "Every score quotes the transcript; read-out answers get a live follow-up; proctoring notes never change a score.", "#evaluation"],
              ["Visibility and 10,000+ concurrent", "Per-turn latency and quality on /ops; stateless workers scale out behind Postgres.", "#scale"],
            ].map(([r, a, h]) => <tr key={r}><td style={{ fontWeight: 600, width: "32%" }}><a href={h}>{r}</a></td><td className="small">{a}</td></tr>)}
          </tbody></table>
        </div>

        <nav aria-label="Contents" className="row wrapflex" style={{ gap: 8, margin: "6px 0 24px" }}><a className="btn sm" href="#system">The pieces</a><a className="btn sm" href="#one-reply">From the end of an answer to Maya's first word</a><a className="btn sm" href="#the-interviewer">The model describes; the policy decides</a><a className="btn sm" href="#disruptions">Talk over it, drop it, refresh it, redeploy it</a><a className="btn sm" href="#evaluation">Every score has a receipt</a><a className="btn sm" href="#scale">From one worker to 10,000 concurrent interviews</a><a className="btn sm" href="#candidate">Built from what candidates say goes wrong</a><a className="btn sm" href="#choices">Stack and why</a></nav>
        <Sec n="system" title="The pieces" lead="Next.js serves the candidate room and the hiring-team console. A FastAPI worker holds one WebSocket per live interview: microphone audio in, interviewer audio out. Gnani Prisma transcribes, Timbre speaks, Gnani Evon (through its OpenAI-compatible server) assesses each answer in one call. Postgres is the only source of truth.">
          <Svg h={400}>
            <Box x={20} y={40} w={200} h={64} t="Candidate room" s="Next.js · AudioWorklet 16 kHz" c={C.amber} />
            <Box x={20} y={150} w={200} h={64} t="Hiring console" s="review · what-if · swap test" c={C.amber} />
            <Box x={20} y={260} w={200} h={64} t="Ops & audit pages" s="latency · loop lag · scorecard" c={C.amber} />
            <rect x={300} y={20} width={400} height={330} rx="14" fill="none" stroke="#DCD5C7" strokeDasharray="4 5" />
            <text x={500} y={42} textAnchor="middle" fontSize="12" fill="#6A6457">FastAPI worker (stateless, N replicas)</text>
            <Box x={320} y={60} w={170} h={56} t="LiveSession" s="VAD · barge-in · clock" />
            <Box x={510} y={60} w={170} h={56} t="Interviewer graph" s="LangGraph" c={C.violet} />
            <Box x={320} y={140} w={170} h={56} t="Speaking pipeline" s="sentence-streamed TTS" />
            <Box x={510} y={140} w={170} h={56} t="Claim graph" s="read-back · conflicts" c={C.violet} />
            <Box x={320} y={220} w={170} h={56} t="Evaluator" s="k=3 · quote-verified" c={C.green} />
            <Box x={510} y={220} w={170} h={56} t="Sweeper" s="resumes jobs after restarts" />
            <Box x={320} y={296} w={360} h={40} t="REST API · recruiter auth · consent ledger" />
            <Box x={780} y={40} w={200} h={56} t="Gnani Prisma" s="speech-to-text, 7 Indian languages" c={C.green} />
            <Box x={780} y={115} w={200} h={56} t="Gnani Timbre" s="text-to-speech" c={C.green} />
            <Box x={780} y={190} w={200} h={56} t="LLM" s="OpenAI-compatible, streamed" c={C.green} />
            <Box x={780} y={280} w={200} h={64} t="PostgreSQL" s="sessions · turns · audio · metrics" c={C.red} />
            <Arrow d="M220,72 L318,86" c={C.amber} label="WebSocket: PCM + JSON" lx={262} ly={58} />
            <Arrow d="M220,182 L318,312" label="REST" lx={255} ly={250} />
            <Arrow d="M690,88 L778,68" />
            <Arrow d="M690,168 L778,143" />
            <Arrow d="M690,100 L778,210" />
            <Arrow d="M690,316 L778,312" c={C.red} label="every turn" lx={734} ly={306} />
          </Svg>
        </Sec>

        <Sec n="one-reply" title="From the end of an answer to Maya's first word" lead="The answer ends when 800 ms of silence follow speech (an adaptive energy endpointer that learns the room). At the first 380 ms pause the clip is already sent to Prisma speculatively: if the candidate was done, the transcript is ready when the endpoint fires; if they carry on, it is discarded. Then exactly one model call reads the answer and returns everything the turn needs: quality, gaps, claims, flags, and three short spoken lines (an acknowledgement, a follow-up, a read-back). The policy picks the act, and Maya's sentence is assembled from those lines plus the recruiter-approved question, which was synthesised when the interview started and comes from cache instantly. If nothing is audible a second after the candidate stopped, a pre-synthesised 'mm-hm' plays. If the model is slow (over 9 s) or down, the turn runs on the plan's own words and a model-free reading of the answer, which still builds the follow-up from the candidate's own numbers and tools: the interview never stalls on the LLM, and no follow-up is asked twice on one topic. Each stage is timed on every reply and shown on the ops page.">
          <Svg h={210}>
            {[["endpoint (silence)", 0, 800, C.grey, "800 ms"], ["STT", 800, 200, C.green, "at the pause"], ["one Evon call", 1000, 900, C.violet, "assess + write lines"], ["Timbre", 1900, 400, C.green, "acknowledgement"], ["", 2300, 170, C.green, ""]].map(([t, a, w, c, sub]: any, i: number) => (
              <g key={i}>
                <rect x={40 + a * 0.34} y={50} width={w * 0.34 - 3} height={40} rx="6" fill={c} fillOpacity=".16" stroke={c} />
                <text x={40 + a * 0.34 + (w * 0.34) / 2} y={68} textAnchor="middle" fontSize="12" fontWeight="600" fill="#1C1A16">{t}</text>
                <text x={40 + a * 0.34 + (w * 0.34) / 2} y={83} textAnchor="middle" fontSize="10" fill="#4F4A41">{sub}</text>
              </g>
            ))}
            <text x={40 + 2385 * 0.34} y={106} textAnchor="middle" fontSize="10" fill="#4F4A41">cached question</text>
            <rect x={40 + 2470 * 0.34} y={50} width={96} height={40} rx="6" fill={C.amber} />
            <text x={40 + 2470 * 0.34 + 48} y={74} textAnchor="middle" fontSize="12" fontWeight="600" fill="#FCFAF6">Maya speaks</text>
            <rect x={40 + 1000 * 0.34} y={122} width={110} height={26} rx="6" fill="none" stroke={C.amber} strokeDasharray="4 3" />
            <text x={40 + 1000 * 0.34 + 55} y={139} textAnchor="middle" fontSize="11" fill={C.amber}>&quot;mm-hm&quot; if late</text>
            {[0, 1000, 2000].map((t) => <g key={t}><line x1={40 + t * 0.34} x2={40 + t * 0.34} y1={160} y2={170} stroke="#6A6457" /><text x={40 + t * 0.34} y={186} fontSize="11" fill="#6A6457" textAnchor="middle">{t / 1000} s</text></g>)}
            <text x={40} y={30} fontSize="12" fill="#4F4A41">candidate stops talking</text>
          </Svg>
        </Sec>

        <Sec n="the-interviewer" title="The model describes; the policy decides" lead="Each candidate turn runs through a LangGraph state graph. Cheap checks in code go first (silence, 'can you repeat that', prompt-injection patterns), so those cost no model call and cannot be argued with. Otherwise one LLM call describes the answer (quality 0–3, gaps, claims, flags, plus the short lines Maya may say) and a deterministic, unit-tested policy chooses: probe, move on, or wrap, under the time budget. Must-have topics are asked first; a topic that no longer fits is skipped and recorded, never rushed.">
          <Svg h={250}>
            <Box x={20} y={95} w={130} h={56} t="candidate turn" c={C.amber} />
            <Box x={190} y={95} w={130} h={56} t="observe" s="code only" />
            <Box x={370} y={20} w={170} h={56} t="fixed act" s="clarify · redirect · nudge" />
            <Box x={370} y={95} w={170} h={56} t="assess" s="LLM: quality, gaps, claims" c={C.violet} />
            <Box x={370} y={175} w={170} h={56} t="read-back reply" s="confirmed / corrected" c={C.green} />
            <Box x={590} y={95} w={150} h={56} t="decide" s="probe · next · wrap" />
            <Box x={790} y={95} w={190} h={56} t="claim graph" s="conflict? → ask once; metric? → read back" c={C.violet} />
            <Arrow d="M150,123 L188,123" />
            <Arrow d="M320,113 L368,52" label="silence, repeat, injection" lx={305} ly={70} />
            <Arrow d="M320,123 L368,123" />
            <Arrow d="M320,133 L368,200" label="awaiting read-back" lx={300} ly={185} />
            <Arrow d="M540,123 L588,123" />
            <Arrow d="M740,123 L788,123" />
          </Svg>
        </Sec>

        <Sec n="disruptions" title="Talk over it, drop it, refresh it, redeploy it" lead="The browser stops Maya's audio the moment the candidate speaks over her (local detection, zero round-trip) and reports how many milliseconds were actually heard, so the transcript records 'heard up to here'. A short 'mm-hm' over Maya just lets her finish her sentence. On any disconnect the client reconnects with backoff; the server loads the session, restores the interviewer's memory and either answers the turn it never answered or says sorry and repeats the question. The interview clock only runs while connected. A second tab takes over the first via a connection epoch in the database, which also works across workers.">
          <Svg h={230}>
            {["Candidate", "Worker A", "Postgres", "Worker B"].map((t, i) => (
              <g key={t}><text x={110 + i * 260} y={24} textAnchor="middle" fontSize="13" fill="#1C1A16">{t}</text><line x1={110 + i * 260} x2={110 + i * 260} y1={34} y2={220} stroke="#DCD5C7" /></g>
            ))}
            <Arrow d="M110,55 L368,55" label="answer audio" lx={240} ly={50} />
            <Arrow d="M370,75 L628,75" c={C.red} label="turn + agent state committed" lx={500} ly={70} />
            <text x={370} y={105} textAnchor="middle" fontSize="12" fill={C.red}>✕ redeploy: "closing, reconnect in 400 ms"</text>
            <Arrow d="M110,135 L888,135" c={C.amber} label="reconnect, same token" lx={500} ly={130} />
            <Arrow d="M888,160 L632,160" c={C.red} label="load session, turns, memory" lx={760} ly={155} />
            <Arrow d="M888,195 L112,195" c={C.green} label="unanswered turn? answer it. Otherwise: 'sorry, we got cut off…'" lx={500} ly={190} />
          </Svg>
        </Sec>

        <Sec n="evaluation" title="Every score has a receipt" lead="The evaluator sees words only: the candidate's name is redacted and no audio, voice or accent signal reaches it. Three independent samples score each criterion against behavioural anchors and must quote the candidate. Code then checks every quote against the cited turn (fuzzy, so speech-to-text slips survive); invented quotes are dropped and any score above 1 left without a verified quote is discarded. Scores combine by median; disagreement lowers confidence. The recommendation is a rule over the numbers (must-haves gate it), never model prose, and it is advisory: a person decides, and that decision is recorded.">
          <Svg h={150}>
            {[["transcript", "name redacted", C.amber], ["3 samples", "anchored rubric", C.violet], ["verify quotes", "drop invented", C.green], ["discard", "unsupported scores", C.red], ["median + confidence", "", C.blue], ["rule-based rec.", "advisory", C.blue], ["human decision", "recorded", C.amber]].map(([t, s, c], i) => (
              <g key={t}>
                <Box x={10 + i * 141} y={40} w={124} h={60} t={t} s={s} c={c} />
                {i < 6 && <Arrow d={`M${134 + i * 141},70 L${149 + i * 141},70`} />}
              </g>
            ))}
            <text x={500} y={130} textAnchor="middle" fontSize="12" fill="#4F4A41">plus, on demand: what-if (re-decide with other weights, no model) and the swap test (re-score rewritten answers)</text>
          </Svg>
        </Sec>

        <Sec n="scale" title="From one worker to 10,000 concurrent interviews" lead="A live interview costs a worker one WebSocket, a 20 ms numpy endpointer and a few awaits: it is I/O-bound. Event-loop lag is exported as the saturation signal; the load simulator measures how many interviews one worker holds before lag grows. Because no state lives in a worker, scaling out is adding replicas behind a WebSocket-aware load balancer, autoscaled on live sessions per worker.">
          <div className="notice small">Measured with <code>tools/loadsim.py</code> on one laptop process (simulated candidates in the same event loop as the server, SQLite, provider delays modelled on measured Prisma/Timbre/LLM times): 10 concurrent interviews, reply p50 2.35 s, loop lag p99 16 ms; 50 concurrent, p50 2.57 s, p95 4.0 s, lag p99 75 ms; at 100 the single loop saturates (p50 4.7 s, lag p99 238 ms). So one worker process is sized at about 40 live interviews, and 10,000 concurrent is about 250 worker processes: a horizontal problem, not an architectural one.</div>
          <div className="grid g3">
            {[
              ["Workers", "Stateless; any replica can resume any interview. Autoscale on live-sessions-per-worker and loop lag p99. Drain on deploy: send 'closing', clients reconnect elsewhere."],
              ["Database", "Postgres for state (one row write per turn, about one write per 5 s per interview: ~2k writes/s at 10k). Audio moves to object storage at scale; the turn row keeps the key."],
              ["Providers", "The real ceiling. Prisma allows one active request per API key, which this build queues for. At 10k, a key pool or an enterprise quota per region, with a per-key concurrency limiter."],
              ["Evaluations", "Off the voice path: rows marked pending are claimed by a sweeper, so a crash mid-evaluation is retried, never lost. At scale this becomes a queue (Redis streams / SQS) with the same contract."],
              ["Fan-out", "Ops counters move from process memory to Prometheus; the ops page reads aggregates. Recruiter live status comes from the session's last_seen, not from any one worker."],
              ["Regions", "Voice is latency-bound: pin each interview to the region of its candidate, with that region's provider endpoints. Postgres per region; recruiters read through a replica."],
            ].map(([t, d]) => <div key={t} className="card" style={{ background: "var(--bg2)" }}><h3 style={{ color: "var(--amber)" }}>{t}</h3><p className="small" style={{ marginBottom: 0 }}>{d}</p></div>)}
          </div>
        </Sec>

        <Sec n="candidate" title="Built from what candidates say goes wrong" lead="In the largest 2026 candidate survey, 70% of AI-evaluated candidates were not clearly told beforehand, 46% wanted the option of a human, and 51% never heard an outcome. Cadence answers each in the product, not the policy page: consent names the AI and lists what is assessed; an extra-time option (longer pauses, 25% more time, never talked over) is offered to everyone; 'I'd rather speak to a person' is honoured at any point and shown to the recruiter as a preference; at the end Maya invites questions and answers only from the recruiter's own role facts, passing anything else on instead of guessing; poor audio is asked again and never scored; and the candidate's link later shows the outcome, the recruiter's message, optional feedback in their own words, a receipt of what was kept, and one-click withdrawal that deletes it.">
          <svg viewBox="0 0 900 150" style={{ width: "100%", height: "auto" }}>
            {[
              ["Consent", "names the AI, the criteria", "extra time · a human"],
              ["Mic check", "hears you before it starts", "nothing scored"],
              ["Interview", "poor audio: asked", "again, never scored"],
              ["Your questions", "role facts only", "else passed on"],
              ["Outcome", "decision + message", "feedback in your words"],
              ["Your data", "receipt · transcript", "withdraw · 90-day audio"],
            ].map(([h, a, b], i) => (
              <g key={i}>
                <rect x={8 + i * 148} y={30} width={134} height={92} rx={12} fill="#FCFAF6" stroke={i === 3 || i === 4 ? C.amber : "#CBC3B3"} />
                <text x={75 + i * 148} y={58} textAnchor="middle" fontSize="13" fill="#1C1A16" fontWeight="600">{h}</text>
                <text x={75 + i * 148} y={82} textAnchor="middle" fontSize="10" fill="#4F4A41">{a}</text>
                <text x={75 + i * 148} y={98} textAnchor="middle" fontSize="10" fill="#4F4A41">{b}</text>
                {i < 5 && <path d={`M${142 + i * 148},76 l14,0`} stroke="#8F877A" strokeWidth="2" markerEnd="url(#arr7)" />}
              </g>
            ))}
            <defs><marker id="arr7" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#8F877A" /></marker></defs>
            <text x={450} y={142} textAnchor="middle" fontSize="11" fill="#4F4A41">the candidate's path; amber steps are the ones most AI interviewers leave out</text>
          </svg>
        </Sec>

        <Sec n="proctoring" title="Proctoring a person weighs, in the candidate's language" lead="Integrity checks run on the candidate's device and send only events; languages share one plan so scoring never depends on the language chosen; the portal makes the interview one step of an application.">
          <div className="grid g3">
            {[
              ["Camera, on the device", "MediaPipe face landmarks at 4 frames a second: face present, more than one face, head pose from landmark geometry against a baseline learnt in the first three seconds, eye direction from blendshapes. An object detector every 1.5 s looks for a phone, a second screen or another person, and needs two sightings in a row. No frame leaves the browser."],
              ["Screen", "Tab hidden or window blurred, more than one display (screen.isExtended), a window narrowed to share the screen, leaving full screen, sustained typing, copy and paste, a virtual camera by its device name."],
              ["Thresholds, not alarms", "A condition becomes an event only once it lasts (2.5 s looking down, 3.5 s away, 3 s out of view) and reports its length when it ends. Notes carry a level, the first time, the total, and an innocent reading. Nothing changes a score."],
              ["Live, fair, optional", "The candidate sees their own camera and a gentle prompt if their face leaves the frame. Anyone can switch off gaze checks on the consent page without a reason (nystagmus, tics, a side camera). An answer that sounds read out gets one 'in your own words' follow-up."],
              ["Seven languages, one plan", "English, Hindi, Kannada, Tamil, Telugu, Marathi, Bengali: all on Gnani Prisma and Timbre. Questions are translated once per language with the same topic ids, so evaluation maps unchanged. Every scripted line exists in each language; model-written lines in the wrong script are replaced."],
              ["Portal", "Candidate accounts (PBKDF2 passwords, hashed sign-in tokens, rate-limited sign-in), a profile reused across applications, a job board of company postings, one application per posting, and a page that follows each one to its outcome."],
            ].map(([t, d]) => <div key={t} className="card" style={{ background: "var(--bg2)" }}><h3 style={{ color: "var(--amber)" }}>{t}</h3><p className="small" style={{ marginBottom: 0 }}>{d}</p></div>)}
          </div>
        </Sec>

        <Sec n="choices" title="Stack and why" lead="">
          <table className="small"><tbody>
            <tr><td>Frontend</td><td>Next.js (App Router, TypeScript), AudioWorklet capture resampled to 16 kHz PCM, Web Audio playback queue with local barge-in.</td></tr>
            <tr><td>Backend</td><td>FastAPI + uvicorn, one asyncio task per live interview, SQLAlchemy async (asyncpg in production, SQLite for tests).</td></tr>
            <tr><td>Agent framework</td><td>LangGraph: the interviewer is an explicit state graph, so each route is testable; the policy nodes are plain Python.</td></tr>
            <tr><td>Speech</td><td>Gnani Prisma (STT, REST per utterance after endpointing) and Timbre (TTS, per sentence). Fillers are synthesised once at start-up.</td></tr>
            <tr><td>LLM</td><td>Gnani Evon through its OpenAI-compatible server (any compatible endpoint works). One JSON call per candidate turn, time-boxed; evaluation runs off the voice path. Every model output is coerced to a strict shape before the policy sees it. An offline stand-in runs the tests and the load simulator with zero credits.</td></tr>
            <tr><td>Database</td><td>PostgreSQL. The interview is an append-only list of turns plus one JSON document of interviewer memory per session.</td></tr>
          </tbody></table>
        </Sec>
      </main>
    </>
  );
}
