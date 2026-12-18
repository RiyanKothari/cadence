# Cadence

**An AI first-round voice interviewer whose evaluations a hiring manager can audit.**

Maya, the AI interviewer, runs a natural spoken screen in English or Hindi/Hinglish on Gnani Prisma (speech-to-text) and Timbre
(text-to-speech). She knows when to dig deeper and when to move on, stays inside the time budget, and copes with being talked over,
dropped connections, refreshes and server redeploys. The hiring team gets an evaluation where every score cites the candidate's own words.

Live: _(set after deploy)_ · Demo video: _(set after recording)_ · Architecture: `/architecture`

## What is different

| | What it does | Why it matters |
|---|---|---|
| **Read-back** | Maya reads one key number per topic back to the candidate ("so p95 went from 900 to 120 ms?"). The claim is marked confirmed or corrected. | Speech-to-text mishears numbers. A confirmed claim is evidence the candidate stands behind, not a transcription guess. |
| **Claim map** | Every specific claim (team size, ownership, results) is tracked across the interview. Two that conflict are raised once, neutrally. | Exaggeration and rehearsed answers rarely survive "earlier you said a team of eight, now you built it alone". |
| **Receipts** | Each score quotes the candidate; code checks each quote against the transcript; a score above 1 with no verified quote is discarded. The recommendation is a rule over the scores. | The model cannot assert what it cannot cite, and cannot write the decision. |
| **Swap test** | Re-scores an interview with the answers rewritten: Hinglish, polished, nervous (must not move) and hollowed out (must drop). | Fairness and gaming-resistance, measured on the real interview, with a sensitivity control. |
| **What-if** | Re-decides from the same verified scores with other weights or must-haves, instantly, without a model. | A recruiter sees how fragile or robust a recommendation is. |
| **Unbreakable session** | All interview state lives in Postgres. Any worker resumes any interview; the clock runs only while connected; a second tab takes over. | Refresh, network drop or redeploy mid-answer: the interview carries on. |
| **Self-audit** | `tools/adversary.py`: seven synthetic candidates (strong, nervous, waffler, keyword-stuffer, prompt-injector, exaggerator, interrupter) sit full interviews over real WebSockets with Timbre voices and Prisma ears. Results publish to `/audit`. | Gaming resistance is a number, not a claim. It already found two bugs, now fixed. |

## The engine, in one paragraph

The candidate's turn ends after 800 ms of silence; transcription has usually already run speculatively at the first
380 ms pause. **One** model call (Gnani Evon) reads the answer and returns its quality, gaps, claims, integrity flags and
three short spoken lines. A deterministic, unit-tested policy chooses the act (follow up, move on, read back, raise a
conflict, wrap), and Maya's sentence is assembled from those lines and the recruiter-approved question, pre-synthesised
by Timbre when the interview opened. Decisions are undone if the candidate keeps talking before Maya's first word, so a
pause mid-answer never splits it into two turns. The assessment is time-boxed: if the model is slow or down, the turn
runs on the plan's own words, and evaluations simply wait. Every model output is coerced to a strict shape first.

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
With no Gnani key, offline speech stand-ins run too. `pytest` runs 38 tests in about 90 s with zero credits, including full
interviews over WebSockets, reconnects, a server killed mid-interview and replaced, barge-in, a candidate pausing mid-answer,
the model being down, a forced time-budget wrap, tab takeover, what-if and the swap test.

```bash
python -m tools.adversary --mode fake       # self-audit plumbing, offline
python -m tools.adversary --mode real       # Timbre voices the candidates, Prisma hears them (uses Gnani credits)
python -m tools.loadsim --steps 10 50 100   # concurrency on one worker
```

## Stack

Next.js (TypeScript, AudioWorklet capture, Web Audio playback) · FastAPI · LangGraph (the interviewer is a state graph; the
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
