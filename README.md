# Cadence

**An AI first-round voice interviewer whose evaluations a hiring manager can audit.**

Maya, the AI interviewer, runs a natural spoken screen in English, Hindi/Hinglish, Kannada, Tamil, Telugu, Marathi or Bengali (the candidate
chooses) on Gnani Prisma (speech-to-text) and Timbre
(text-to-speech). She knows when to dig deeper and when to move on, stays inside the time budget, and copes with being talked over,
dropped connections, refreshes and server redeploys. The hiring team gets an evaluation where every score cites the candidate's own words.

Live: https://cadence-lyart-kappa.vercel.app · API: https://cadence-api-ewrp.onrender.com/api/health · Architecture: https://cadence-lyart-kappa.vercel.app/architecture

> The language model (Gnani Evon) is self-hosted on a temporary tunnel. If `/api/health` shows `llm_ok: false`, interviews still run on the built-in model-free fallback; the free Render instance also takes about a minute to wake.

## What is different

| | What it does | Why it matters |
|---|---|---|
| **Read-back** | Maya reads one key number per topic back to the candidate ("so p95 went from 900 to 120 ms?"). The claim is marked confirmed or corrected. | Speech-to-text mishears numbers. A confirmed claim is evidence the candidate stands behind, not a transcription guess. |
| **Claim map** | Every specific claim (team size, ownership, results) is tracked across the interview. Two that conflict are raised once, neutrally. | Exaggeration and rehearsed answers rarely survive "earlier you said a team of eight, now you built it alone". |
| **Receipts** | Each score quotes the candidate; code checks each quote against the transcript; a score above 1 with no verified quote is discarded. The recommendation is a rule over the scores. | The model cannot assert what it cannot cite, and cannot write the decision. |
| **Swap test** | Re-scores an interview with the answers rewritten: Hinglish, polished, nervous (must not move) and hollowed out (must drop). | Fairness and gaming-resistance, measured on the real interview, with a sensitivity control. |
| **What-if** | Re-decides from the same verified scores with other weights or must-haves, instantly, without a model. | A recruiter sees how fragile or robust a recommendation is. |
| **Unbreakable session** | All interview state lives in Postgres. Any worker resumes any interview; the clock runs only while connected; a second tab takes over. | Refresh, network drop or redeploy mid-answer: the interview carries on. |
| **Your language, same interview** | The candidate first says which languages they're comfortable in and picks one. The plan is translated once per language with the same topic ids, so the topics, rubric and scoring are identical; every scripted line exists in all seven languages, and a model-written line in the wrong language is replaced by a scripted one. | Candidates answer best in the language they think in, and no one is scored differently for choosing it. |
| **Proctoring that a person weighs** | Camera checks run in the candidate's browser (MediaPipe): face in view, another face or person, head and eyes turned down or away against a calibrated baseline, a phone or second screen in view, virtual cameras. Screen checks: leaving the tab, more than one display, a narrowed window, leaving full screen, typing, copy and paste. Answers that sound read out get a live "say it in your own words" follow-up. | No video leaves the device. Each finding is a note with its evidence, its duration and an innocent reading, on a timeline that jumps to the transcript, and none of them changes a score. |
| **Controls a candidate can press** | The question stays pinned on screen while they answer. "Repeat the question" has Maya say it again word for word; "Give me a moment" has her say so and hold every nudge for 45 seconds. Both are in the transcript, so a reviewer sees why Maya spoke, and neither counts against anyone. After the interview the candidate rates how it felt (1 to 5, plus tags like "talked over me" or "misheard me"); the review page and the ops page show it, never the score. | Not everyone wants to say "could you repeat that?" to a machine, and an interview's quality is measured by the people who take it. |
| **Candidate portal** | Candidates register, fill in a profile once (resume, academics, languages), browse a job board of company postings, apply in one click and follow every application to its outcome. A practice mode builds a mock interview from any job posting and reports talking points and delivery. | The interview is one step of a real application, not a link in an email. |
| **Self-audit** | `tools/adversary.py`: seven synthetic candidates (strong, nervous, waffler, keyword-stuffer, prompt-injector, exaggerator, interrupter) sit full interviews over real WebSockets with Timbre voices and Prisma ears. Results publish to `/audit`. | Gaming resistance is a number, not a claim. It already found two bugs, now fixed. |

## What the market gets wrong, and what Cadence does instead

Before building further I read the 2026 comparisons of AI interviewers (Alex/Apriora, Ribbon, HeyMilo, HireVue, Tenzo,
Paradox, micro1, Mercor, Sapia and others) and the largest candidate survey on AI interviews (Greenhouse, US, n=1,200).
Sources: [Greenhouse candidate report](https://www.greenhouse.com/blog/2026-candidate-ai-interview-report),
[CNBC](https://www.cnbc.com/make-it/2026/09/15/job-seekers-refusing-ai-interviews-blacklisting-employers.html),
[HeroHunt](https://www.herohunt.ai/blog/best-ai-candidate-interviewers-2026/), [InterviewerSignal](https://interviewersignal.com/blog/best-ai-interviewer-software),
[Goodfit](https://goodfit.so/guides/best-ai-interview-platforms) (the last three are vendors, so their criticism of rivals is not neutral).

| What candidates or reviewers report | Cadence |
|---|---|
| 70% of AI-evaluated candidates were not clearly told beforehand; 39% want to know what is measured. | Consent comes first and names the AI; the consent page lists every criterion Maya assesses, in plain words. Nothing is recorded before "I agree". |
| 46% want the option of a human interview. | One click on the consent page, or just say "I'd rather speak to a person" mid-interview. The recruiter sees it at the top of the review, as a preference, never a flag. |
| 51% who finished an AI interview never received an outcome. | The recruiter's decision and message appear on the candidate's own link, with optional feedback: per criterion, the reasoning and the candidate's own words, never scores. |
| Bots that ignore the candidate's questions, or invent answers. | At the end Maya asks "anything you'd like to ask?" and answers **only** from the role facts the recruiter wrote, word for word. Anything else, and pay unless listed, is passed to the team and shown to the recruiter as "needs your answer". |
| Bots that interrupt when a candidate breathes, repeat one phrase in a loop (one vendor's agent looped a line ~14 times on camera). | Semantic endpointing waits longer when the words so far end mid-thought; every repeatable line is capped (two "didn't catch that", then the topic is left unscored and Maya moves on). |
| Bias audits rarely test speech differences; one interviewer told a candidate with nystagmus to "look straight ahead". The camera is the recruiter's choice (camera, screen-only or off), and gaze is the part most likely to misread people: anyone can tick "don't check where I'm looking" on the consent page, without saying why, and their eyes are then never noted (the camera still checks it is just them). An extra-time option (longer pauses, 25% more time, no talking over) is offered to everyone on the consent page. Poor audio is asked again and **never scored**. The evaluator sees words only. |
| Scores whose reasoning a recruiter cannot check. | Every score has a verified quote you can play; what-if and swap test show how robust it is. |
| Candidates have no say over their data. | A receipt of what was kept, their own transcript, one-click withdrawal that deletes recording and transcript, voice auto-deleted after 90 days. |

## The engine, in one paragraph

The candidate's turn ends after 800 ms of silence; transcription has usually already run speculatively at the first
380 ms pause. **One** model call (Gnani Evon) reads the answer and returns its quality, gaps, claims, integrity flags and
three short spoken lines. A deterministic, unit-tested policy chooses the act (follow up, move on, read back, raise a
conflict, wrap), and Maya's sentence is assembled from those lines and the recruiter-approved question, pre-synthesised
by Timbre when the interview opened. Decisions are undone if the candidate keeps talking before Maya's first word, so a
pause mid-answer never splits it into two turns. The assessment is time-boxed: if the model is slow or down, the turn
runs on the plan's own words and a model-free reading of the answer (a number with a unit, what the candidate did
themselves, a reason, a named tool), so Maya still cross-questions from what was said ("You mentioned 2000 requests per
second. How did you measure that?") and never asks the same kind of follow-up twice on one topic. Evaluations simply
wait for the model. Every model output is coerced to a strict shape first.

## From resume to scorecard

1. **Resume in.** The candidate uploads a PDF, Word file or text, or pastes it (the recruiter chooses off, optional or
   required). Evon extracts projects, skills and specific claims, and **every item must quote the resume**: anything not
   found in it is dropped and counted. Contact details, age, photo and similar are ignored.
2. **Interview tailored.** Each planned question is anchored on the candidate's own project that best fits its
   competency, spread across projects ("Your resume says you reduced invoice API p95 latency from 900 ms to 120 ms...").
   The competency, rubric and difficulty never change; a rewrite that praises, hints at the rubric, asks two things or
   loses the anchor is refused and a fixed template is used. The candidate sees what was understood before consenting.
3. **Resume checked against answers.** Team size and ownership from the resume join the claim graph. If an answer
   about the same work disagrees, Maya asks once, neutrally, which is right. Resume metrics are never used this way.
4. **Scored on what was said, never on the resume.** For each criterion the review shows the rubric with the level
   reached, why, what would have scored higher, verified quotes you can play, the exact questions asked (tailored
   wording included), and the three independent scores. The recommendation is a fixed rule over those scores, written
   out in words, and the scorecard prints.

## Run locally

```bash
# backend (Python 3.11+)
cd backend && python -m venv .venv && .venv/Scripts/pip install -r requirements.txt pytest pytest-asyncio
cp ../.env.example ../.env       # GNANI_API_KEY, and any OpenAI-compatible LLM (LLM_BASE_URL / LLM_API_KEY / LLM_MODEL)
.venv/Scripts/python -m uvicorn app.main:app --port 8000

# frontend
cd frontend && npm install && npm run dev      # NEXT_PUBLIC_API_URL defaults to http://localhost:8000
```

With no LLM configured, an offline stand-in runs every path (useful for development and tests, not for real interviews).
With no Gnani key, offline speech stand-ins run too. `pytest` runs 117 tests in about 5 minutes with zero credits, including
full interviews over WebSockets, reconnects, a server killed mid-interview and replaced, barge-in, a candidate pausing
mid-answer, the model being down, a forced time-budget wrap, tab takeover, what-if, the swap test, interviews in Hindi and
Kannada, the candidate portal, proctoring events and practice runs.

```bash
python -m tools.adversary --mode fake       # self-audit plumbing, offline
python -m tools.adversary --mode real       # Timbre voices the candidates, Prisma hears them (uses Gnani credits)
python -m tools.loadsim --steps 10 50 100   # concurrency on one worker
python -m tools.sim_candidate --parallel 3  # 13 simulated candidates take full interviews against the live model
```

## Stack

Next.js (TypeScript, AudioWorklet capture, Web Audio playback, MediaPipe face and object detection on the device) · FastAPI · LangGraph (the interviewer is a state graph; the
probe/move-on/wrap policy is plain, unit-tested Python) · PostgreSQL (SQLite for tests) · Gnani Prisma STT and Timbre TTS ·
Gnani Evon (any OpenAI-compatible LLM works: set `EVON_BASE_URL`/`EVON_API_KEY` or `LLM_*`).

## Measured so far

- Real-audio synthetic interview (Timbre voice in, Prisma transcription, VAD on real speech): completes end to end; reply time p50 2.5 s
  before speculative transcription was added.
- Load (one process, offline providers with measured delays): 50 concurrent interviews at reply p50 2.6 s, loop lag p99 75 ms;
  one loop saturates near 100. See `/architecture`.

## Known limits

- REST transcription per utterance after endpointing, not streaming partials, so there is no live caption while the candidate speaks.
- Echo: barge-in relies on the browser's echo cancellation; headphones are recommended in the room.
- Prisma allows one active request per API key; at scale this needs a key pool or a higher quota (the client queues for it today).
- The free Render tier sleeps when idle; the first request after a sleep takes about a minute.
