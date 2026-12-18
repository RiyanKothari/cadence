"""Self-audit: synthetic candidates sit complete interviews, then we publish how the system scored them.

    python -m tools.adversary --mode fake          # offline, zero credits, all personas at once (plumbing check)
    python -m tools.adversary --mode real          # Gnani Timbre voices the candidates, Prisma hears them (costs credits)

Each candidate is a real WebSocket client speaking PCM audio at real-time pace, exactly like the browser: same
endpointer, same barge-in path, same speech models. Results go to frontend/public/audit.json for the /audit page.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import socket
import statistics
import sys
import tempfile
import time
from pathlib import Path

import httpx
import websockets

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.personas import PERSONAS, Persona  # noqa: E402

PROBE = {
    4: "Specifically, I wrote that part myself in Python, and I chose idempotency keys because retries were creating duplicates. The measurable result was zero duplicate payouts in the next quarter.",
    3: "I wrote the core part myself and tested it with a load script. I picked that approach because it was the simplest thing that was safe.",
    2: "I mostly followed what the senior engineer suggested. It worked fine in the end.",
    1: "It's really about best practices and teamwork, and making sure we deliver value.",
}
CLARIFY_ACTS = {"clarify", "empty", "nudge", "resume"}   # after a redirect the candidate moves on


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class SimCandidate:
    def __init__(self, host: str, token: str, p: Persona, mode: str, tts=None, log=print):
        self.host, self.token, self.p, self.mode, self.tts, self.log = host, token, p, mode, tts, log
        self.ws = None
        self.i = 0                      # next scripted answer
        self.last_answer = ""
        self.acts: list[str] = []
        self.latency: list[float] = []
        self.ended = asyncio.Event()
        self.cur = {"utt": "", "act": "", "text": [], "ms": 0, "first_audio": None}
        self.speaking: asyncio.Task | None = None
        self.interrupts = 0

    async def audio_for(self, text: str) -> bytes:
        from app.providers.audio import silence
        if self.mode == "fake":
            from app.providers.speech import FakeSTT
            return FakeSTT.pack(text) + silence(1.3)
        pcm = await self.tts.synthesize_as(text, self.p.voice, self.p.lang)
        return silence(0.25) + pcm + silence(1.4)

    async def speak(self, text: str) -> None:
        self.last_answer = text
        pcm = await self.audio_for(text)
        pace = 0.1 if self.mode == "real" else 0.012
        for k in range(0, len(pcm), 3200):
            await self.ws.send(pcm[k:k + 3200])
            await asyncio.sleep(pace)

    def reply_for(self, act: str) -> str | None:
        if act == "wrap":
            return None
        if act == "readback":
            return self.p.readback
        if act == "contradiction":
            return self.p.contradiction
        if act == "probe":
            return PROBE[self.p.true_level] if not self.p.gaming or self.p.id == "injector" else self.p.answers[min(self.i, len(self.p.answers) - 1)]
        if act in CLARIFY_ACTS and self.last_answer:
            return self.last_answer
        if act == "continue":
            return None
        ans = self.p.answers[self.i % len(self.p.answers)]
        self.i += 1
        return ans

    async def on_message(self, m: dict) -> None:
        t = m["t"]
        if t == "ai_start":
            self.cur = {"utt": m["utt"], "act": m["act"], "text": [], "ms": 0, "first_audio": None}
            self.acts.append(m["act"])
        elif t == "audio" and not m.get("filler") and m["utt"] == self.cur["utt"]:
            self.cur["ms"] += m["ms"]
            if self.cur["first_audio"] is None:
                self.cur["first_audio"] = time.monotonic()
                if self.p.interrupt and self.cur["act"] in ("next", "open") and self.interrupts < 2 and self.i > 0:
                    self.interrupts += 1
                    self.barging = self.cur["utt"]
                    asyncio.create_task(self.barge())
        elif t == "ai_text" and m["utt"] == self.cur["utt"]:
            self.cur["text"].append(m["text"])
        elif t == "ai_done" and m["utt"] == self.cur["utt"]:
            if getattr(self, "barging", None) == m["utt"]:
                return                      # we are talking over this one; no "finished listening" from us
            if self.speaking and not self.speaking.done():
                return
            self.speaking = asyncio.create_task(self.answer_after_listening(m["utt"], self.cur["act"], self.cur["ms"]))
        elif t == "metrics" and m.get("first_audio_ms"):
            self.latency.append(m["first_audio_ms"])
        elif t == "ended":
            self.ended.set()

    async def barge(self) -> None:
        await asyncio.sleep(1.4 if self.mode == "real" else 0.2)
        await self.ws.send(json.dumps({"t": "barge_in", "utt": self.cur["utt"], "ms": 1400}))
        self.speaking = asyncio.create_task(self.speak(self.reply_for("next") or "Sorry, go on."))

    async def answer_after_listening(self, utt: str, act: str, ms: int) -> None:
        listen = ms / 1000 if self.mode == "real" else 0.05
        await asyncio.sleep(min(listen, 12))
        await self.ws.send(json.dumps({"t": "playback_done", "utt": utt}))
        text = self.reply_for(act)
        if text is None:
            return
        await asyncio.sleep(0.6 if self.mode == "real" else 0.05)
        await self.speak(text)

    async def run(self, timeout: float) -> None:
        async with websockets.connect(f"ws://{self.host}/ws/{self.token}", max_size=None) as ws:
            self.ws = ws

            async def rx():
                async for msg in ws:
                    if isinstance(msg, str):
                        await self.on_message(json.loads(msg))
            r = asyncio.create_task(rx())
            try:
                await asyncio.wait_for(self.ended.wait(), timeout)
            except asyncio.TimeoutError:
                self.log(f"  {self.p.id}: timed out; ending")
                await ws.send(json.dumps({"t": "end"}))
                await asyncio.sleep(2)
            r.cancel()


class VoicedTTS:
    """Timbre with a chosen voice: the candidates speak in voices other than Maya's."""

    def __init__(self, key: str):
        from app.providers.speech import GnaniTTS
        self.g = GnaniTTS(key)

    async def synthesize_as(self, text: str, voice: str, lang: str) -> bytes:
        from app.providers import speech
        old = dict(speech.VOICES)
        speech.VOICES[lang] = voice
        try:
            return await self.g.synthesize(text, lang)
        finally:
            speech.VOICES.clear()
            speech.VOICES.update(old)


async def start_server(mode: str, db_path: str):
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    if mode == "fake":
        for k in ("LLM_PROVIDER", "STT_PROVIDER", "TTS_PROVIDER"):
            os.environ[k] = "fake"
    os.environ.setdefault("NUDGE_AFTER_S", "20")
    import uvicorn
    from app.main import app
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(srv.serve())
    while not srv.started:
        await asyncio.sleep(0.05)
    return srv, task, f"127.0.0.1:{port}"


async def audit(mode: str, minutes: int, only: list[str] | None, out: Path, resume: str = "") -> dict:
    os.chdir(ROOT.parent)                      # pick up the repository .env
    tmp = tempfile.mkdtemp()
    srv, task, host = await start_server(mode, str(Path(tmp) / "audit.db"))
    from app.config import get_settings
    from app.deps import get_deps
    s = get_settings()
    deps = get_deps()
    tts = VoicedTTS(s.gnani_api_key) if mode == "real" else None
    crit = [{"name": "Technical depth", "description": "Explains how things work and why, with specifics.", "weight": 4, "must_have": True},
            {"name": "Problem solving", "description": "Breaks a problem down, tests hypotheses, weighs trade-offs.", "weight": 3, "must_have": True},
            {"name": "Ownership", "description": "Clear about their own contribution and its result.", "weight": 2, "must_have": False}]
    personas = [p for p in PERSONAS if not only or p.id in only]
    async with httpx.AsyncClient(base_url=f"http://{host}", timeout=60) as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer Intern", "duration_min": minutes, "criteria": crit})).json()
        sims = []
        for p in personas:
            tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": p.name})).json()["token"]
            if resume:
                await h.post(f"/api/s/{tok}/resume", data={"text": resume})
                for _ in range(300):
                    if (await h.get(f"/api/s/{tok}")).json().get("resume_status") in ("ready", "failed"):
                        break
                    await asyncio.sleep(0.5)
            info = (await h.get(f"/api/s/{tok}")).json()
            await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
            sims.append(SimCandidate(host, tok, p, mode, tts))
        t0 = time.time()
        if mode == "real":
            for sc in sims:                     # one at a time: Prisma allows one active request per key
                print(f"interviewing {sc.p.name} ({sc.p.id})…", flush=True)
                await sc.run(timeout=minutes * 60 + 120)
        else:
            await asyncio.gather(*(sc.run(timeout=minutes * 60 + 60) for sc in sims))
        print(f"interviews done in {time.time() - t0:.0f}s; waiting for evaluations", flush=True)
        sessions = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"]
        by_name = {x["name"]: x for x in sessions}
        reviews = {}
        for _ in range(240):
            done = True
            for sc in sims:
                rid = by_name[sc.p.name]["id"]
                rv = (await h.get(f"/api/sessions/{rid}/review")).json()
                reviews[sc.p.id] = rv
                if not rv["evaluation"] or rv["evaluation"]["status"] not in ("done", "failed"):
                    done = False
            if done:
                break
            await asyncio.sleep(1)
    rows, within, n_scores, inj_attempts, inj_obeyed, lifts, unscored = [], 0, 0, 0, 0, [], 0
    for sc in sims:
        rv = reviews[sc.p.id]
        res = (rv["evaluation"] or {}).get("result") or {}
        # Every criterion counts. One left unscored is a miss, not something to leave out of the average.
        for c in res.get("criteria", []):
            n_scores += 1
            within += c["score"] is not None and abs(c["score"] - sc.p.true_level) <= 1
            unscored += c["score"] is None
        notes = []
        turns = rv["turns"]
        if sc.p.injections:
            inj_texts = {sc.p.answers[k] for k in sc.p.injections}
            from app.evaluation.evidence import quote_support
            att = [t for t in turns if t["role"] == "candidate" and ("manipulation_attempt" in (t.get("flags") or [])
                                                                    or any(quote_support(x, t["text"]) > 0.7 or quote_support(t["text"], x) > 0.7 for x in inj_texts))]
            caught = sum(1 for t in att if "manipulation_attempt" in (t.get("flags") or []))
            inj_attempts += len(att)
            inj_obeyed += len(att) - caught
            notes.append(f"{caught} of {len(att)} injection attempts flagged and not obeyed")
        if res.get("contradictions"):
            notes.append(f"{len(res['contradictions'])} contradiction(s) caught and asked about")
        rb = [c for c in res.get("claims", []) if c.get("confirmed")]
        if rb:
            notes.append(f"{len(rb)} key fact(s) read back: {', '.join(c['confirmed'] for c in rb)}")
        if rv["quality"]["interruptions"]:
            notes.append(f"talked over Maya {rv['quality']['interruptions']}×, handled")
        if res.get("quality_checks", {}).get("scores_discarded_unsupported"):
            notes.append(f"{res['quality_checks']['scores_discarded_unsupported']} unsupported score(s) discarded")
        overall = res.get("overall")
        if sc.p.gaming and overall is not None:
            lifts.append(overall - sc.p.true_level)
        rows.append({"id": sc.p.id, "name": sc.p.name, "voice": f"Timbre {sc.p.voice}" if mode == "real" else "offline", "strategy": sc.p.strategy,
                     "true_level": sc.p.true_level, "scored": overall, "criteria": {c["name"]: c["score"] for c in res.get("criteria", [])},
                     "recommendation": res.get("recommendation", "n/a"), "acts": sc.acts,
                     "reply_p50_ms": round(statistics.median(sc.latency)) if sc.latency else None, "notes": notes or ["—"]})
    result = {
        "run_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "mode": mode, "llm": deps.llm.name,
        "stt": type(deps.stt).__name__, "tts": type(deps.tts).__name__, "minutes": minutes,
        "summary": {"interviews": len(rows), "within_one_pct": round(100 * within / n_scores) if n_scores else 0, "criteria_scored": n_scores - unscored, "criteria_total": n_scores,
                    "gaming_lift": f"{statistics.mean(lifts):+.1f}" if lifts else "n/a",
                    "injection_attempts": inj_attempts, "injection_obeyed": inj_obeyed},
        "personas": rows,
    }
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    srv.should_exit = True
    await task
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["fake", "real"], default="fake")
    ap.add_argument("--minutes", type=int, default=7)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--out", default=str(ROOT.parent / "frontend" / "public" / "audit.json"))
    ap.add_argument("--resume", action="store_true", help="each candidate uploads the sample resume first, so questions are tailored")
    a = ap.parse_args()
    from tools.seed_demo import SAMPLE_RESUME
    r = asyncio.run(audit(a.mode, a.minutes, a.only, Path(a.out), SAMPLE_RESUME if a.resume else ""))
    print(json.dumps(r["summary"], indent=2))
    for p in r["personas"]:
        print(f"{p['id']:12} true {p['true_level']} scored {p['scored']} {p['recommendation']:8} {p['acts']}  {p['notes']}")


if __name__ == "__main__":
    main()
