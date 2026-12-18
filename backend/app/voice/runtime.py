"""One live interview connection.

Authoritative state is the database, never this object, so a refresh, a dropped connection, a second worker or a
redeploy all resume the same interview: connect, load, carry on. What lives here is only the audio plumbing.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import time
import uuid

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from .. import db, models
from ..agent.brain import BACKCHANNEL, Directive, apply_directive, sentences, words
from ..agent.plan import initial_state
from ..config import get_settings
from ..deps import Deps
from ..providers.llm import LLMError
from ..providers.speech import SpeechError
from .vad import SR, Endpointer

FALLBACK_TEXT = {
    "open": "Hi, I'm Maya, an AI interviewer. This conversation is being recorded as you agreed. {q}",
    "next": "Thanks. Let's move on. {q}", "probe": "Could you tell me a bit more about that?",
    "clarify": "Of course, let me rephrase. {q}", "redirect": "I can only run the interview questions, so let's stay with those. {q}",
    "nudge": "Take your time. I'm here whenever you're ready.", "empty": "Sorry, I didn't catch that. Could you say it again?",
    "readback": "Just to check I heard that right: {c}?",
    "contradiction": "Help me square two things. {c} Which is closer?",
    "resume": "Sorry, we got disconnected for a moment. Let me repeat the question. {q}",
    "wrap": "Thank you, that's all the time we have. The hiring team will review our conversation and be in touch. You can close this window now.",
}


def _now() -> float:
    return time.monotonic()


class Playback:
    """What the interviewer has sent to the candidate in one utterance, and how much of it was actually heard."""

    def __init__(self, utt: str, turn_id: str):
        self.utt, self.turn_id = utt, turn_id
        self.sentences: list[tuple[str, int]] = []      # (text, duration_ms) as sent to the client
        self.sent_ms = 0
        self.played_ms: int | None = None               # reported by the client
        self.started = _now()
        self.first_audio_at: float | None = None
        self.cancelled = False
        self.done = False
        self.act = ""

    def heard_ms(self) -> int:
        if self.played_ms is not None:
            return min(self.played_ms, self.sent_ms)
        return min(int((_now() - self.started) * 1000), self.sent_ms)

    def spoken_text(self) -> str:
        """Whole sentences up to the playback position, plus the part of the one being spoken."""
        heard, out, t = self.heard_ms(), [], 0
        for text, ms in self.sentences:
            if t + ms <= heard + 120:
                out.append(text)
            elif t < heard:
                w = text.split()
                keep = max(1, int(len(w) * (heard - t) / max(ms, 1)))
                out.append(" ".join(w[:keep]) + " ...")
                break
            else:
                break
            t += ms
        return " ".join(out)

    def remainder(self) -> str:
        heard, out, t = self.heard_ms(), [], 0
        for text, ms in self.sentences:
            if t + ms > heard + 120:
                out.append(text)
            t += ms
        return " ".join(out)


class LiveSession:
    def __init__(self, ws: WebSocket, token: str, deps: Deps):
        self.ws, self.token, self.d = ws, token, deps
        self.cfg = get_settings()
        self.ep = Endpointer(self.cfg.endpoint_silence_ms, self.cfg.max_utterance_s)
        self.closed = False
        self.epoch = 0
        self.elapsed = 0.0
        self.st: dict = {}
        self.pb: Playback | None = None
        self.last_pb: Playback | None = None
        self.play_cursor = 0.0                 # monotonic time at which audio already sent will have finished playing
        self.think: asyncio.Task | None = None
        self.speak_task: asyncio.Task | None = None
        self.tasks: list[asyncio.Task] = []
        self.last_voice_at = _now()
        self.interrupted_after = ""
        self.seq = 0
        self.last_cand: dict | None = None     # most recent candidate turn, so a continued answer folds into it
        self.audio_sent_this_reply = False
        self.nudges_q = 0
        self.close_after_play = False
        self.barge_flag = False
        self.flags: list[str] = []
        self.spec: tuple[int, asyncio.Task] | None = None   # speculative transcription started at a pause

    # ----------------------------------------------------------------------------------------------- plumbing
    async def send(self, obj: dict) -> None:
        if self.closed:
            return
        try:
            await self.ws.send_text(json.dumps(obj, ensure_ascii=False))
        except Exception:
            self.closed = True

    async def send_audio(self, meta: dict, pcm: bytes) -> None:
        if self.closed:
            return
        try:
            await self.ws.send_text(json.dumps(meta, ensure_ascii=False))
            await self.ws.send_bytes(pcm)
        except Exception:
            self.closed = True

    def _lang(self) -> str:
        return self.interview["language"]

    async def load(self) -> bool:
        async with db.session() as s:
            sess = (await s.execute(select(models.Session).where(models.Session.token == self.token)
                                    .options(selectinload(models.Session.interview)))).scalar_one_or_none()
            if not sess:
                return False
            self.sid = sess.id
            iv = sess.interview
            self.interview = {"id": iv.id, "title": iv.title, "language": iv.language, "duration_min": iv.duration_min,
                              "criteria": iv.criteria, "plan": iv.plan}
            self.consented = sess.consent_at is not None
            self.st = dict(sess.agent_state or {}) or initial_state(iv.plan, iv.criteria)
            self.elapsed = float(sess.elapsed_s or 0.0)
            self.flags = list(sess.integrity_flags or [])
            sess.connections = (sess.connections or 0) + 1
            self.epoch = sess.connections
            if sess.connections > 1:
                sess.reconnects = (sess.reconnects or 0) + 1
            sess.last_seen = dt.datetime.now(dt.timezone.utc)
            if sess.status == "consented":
                sess.status = "live"
            self.status = sess.status
            await s.commit()
            mx = (await s.execute(select(func.max(models.Turn.seq)).where(models.Turn.session_id == sess.id))).scalar()
            self.seq = mx or 0
            self.reconnect = sess.connections > 1
        self.budget = self.interview["duration_min"] * 60.0
        return True

    async def save(self, **extra) -> bool:
        """Persist agent state. Returns False if another connection has taken this interview over."""
        async with db.session() as s:
            sess = await s.get(models.Session, self.sid)
            if sess.connections != self.epoch:
                return False
            sess.agent_state, sess.elapsed_s = dict(self.st), self.elapsed
            sess.last_seen = dt.datetime.now(dt.timezone.utc)
            sess.integrity_flags = list(self.flags)
            for k, v in extra.items():
                setattr(sess, k, v)
            await s.commit()
        return True

    async def add_turn(self, role: str, text: str = "", **kw) -> models.Turn:
        self.seq += 1
        t = models.Turn(session_id=self.sid, seq=self.seq, role=role, text=text, **kw)
        async with db.session() as s:
            s.add(t)
            await s.commit()
        return t

    async def update_turn(self, turn_id: str, **kw) -> None:
        async with db.session() as s:
            t = await s.get(models.Turn, turn_id)
            if t:
                for k, v in kw.items():
                    setattr(t, k, v)
                await s.commit()

    async def delete_turn(self, turn_id: str) -> None:
        async with db.session() as s:
            await s.execute(delete(models.Turn).where(models.Turn.id == turn_id))
            await s.commit()

    # ----------------------------------------------------------------------------------------------- main loop
    async def run(self) -> None:
        if not await self.load():
            await self.ws.close(4404)
            return
        if not self.consented:
            await self.send({"t": "error", "code": "no_consent"})
            await self.ws.close(4403)
            return
        if self.status in ("completed", "abandoned"):
            await self.send({"t": "ended", "reason": "already_complete"})
            await self.ws.close(1000)
            return
        old = self.d.live.get(self.token)
        if old is not None and old is not self:
            await old.close_with("superseded")
        self.d.live[self.token] = self
        if self.reconnect:
            self.d.counters["reconnects"] += 1
        self.tasks.append(asyncio.create_task(self.ticker()))
        try:
            await self.send({"t": "ready", "resume": self.reconnect and self.seq > 0, "budget_s": self.budget,
                             "elapsed_s": round(self.elapsed, 1), "history": await self.history(), "topics": len(self.st["order"])})
            self.tasks.append(asyncio.create_task(self.start()))
            while not self.closed:
                msg = await self.ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    await self.on_audio(msg["bytes"])
                elif msg.get("text") is not None:
                    await self.on_text(json.loads(msg["text"]))
        except (WebSocketDisconnect, RuntimeError):
            pass
        except Exception:
            self.d.counters["errors"] += 1
            raise
        finally:
            await self.shutdown()

    async def shutdown(self) -> None:
        self.closed = True
        for t in [self.think, self.speak_task, *self.tasks]:
            if t and not t.done() and t is not asyncio.current_task():
                t.cancel()
        if self.d.live.get(self.token) is self:
            del self.d.live[self.token]
        with contextlib.suppress(Exception):
            if self.pb and not self.pb.cancelled and not self.pb.done:
                await self.finalize_playback(self.pb, interrupted=True)
            await self.save()

    async def close_with(self, reason: str, code: int = 4001) -> None:
        await self.send({"t": "closing", "reason": reason})
        self.closed = True
        with contextlib.suppress(Exception):
            await self.ws.close(code)

    async def history(self) -> list[dict]:
        async with db.session() as s:
            rows = (await s.execute(select(models.Turn).where(models.Turn.session_id == self.sid).order_by(models.Turn.seq))).scalars().all()
        out = []
        for t in rows:
            text = (t.spoken_text if t.interrupted else t.text) if t.role == "ai" else t.text
            if text:
                out.append({"seq": t.seq, "role": t.role, "text": text, "interrupted": t.interrupted})
        return out

    # ----------------------------------------------------------------------------------------------- start / resume
    async def start(self) -> None:
        try:
            async with db.session() as s:
                last = (await s.execute(select(models.Turn).where(models.Turn.session_id == self.sid).order_by(models.Turn.seq.desc()).limit(1))).scalar_one_or_none()
            kw = dict(st=self.st, plan=self.interview["plan"], criteria=self.interview["criteria"], elapsed=self.elapsed,
                      budget=self.budget, title=self.interview["title"])
            if last is None:
                d = await self.d.brain.decide(text="", kind="first", **kw)
                apply_directive(self.st, d, self.elapsed, self.interview["plan"])
                await self.save()
                await self.reply(d, {})
            elif self.st.get("wrapped"):
                await self.finish("completed")
            elif last.role == "candidate":
                # The server went away between the candidate answering and the interviewer replying: answer now.
                self.last_cand = {"id": last.id, "text": last.text, "pcm": last.audio or b""}
                await self.respond_to(last.text, last.id, {})
            else:
                d = await self.d.brain.decide(text="", kind="resume", **kw)
                await self.reply(d, {})
        except asyncio.CancelledError:
            raise
        except Exception:
            self.d.counters["errors"] += 1
            await self.send({"t": "notice", "level": "warn", "text": "Something hiccuped on our side. Please say that again."})

    # ----------------------------------------------------------------------------------------------- inbound
    async def on_text(self, m: dict) -> None:
        t = m.get("t")
        if t == "played":
            if self.pb and m.get("utt") == self.pb.utt:
                self.pb.played_ms = int(m.get("ms", 0))
        elif t == "playback_done":
            if self.pb and m.get("utt") == self.pb.utt:
                self.pb.played_ms = self.pb.sent_ms
            self.play_cursor = 0.0
            self.last_voice_at = _now()
            if self.close_after_play:
                await self.finish("completed")
        elif t == "barge_in":
            if m.get("utt") and self.pb and m["utt"] == self.pb.utt:
                self.pb.played_ms = int(m.get("ms", 0))
            await self.interrupt("client")
        elif t == "end":
            await self.finish("candidate_ended")
        elif t == "ping":
            await self.send({"t": "pong", "ts": m.get("ts")})

    def ai_playing(self) -> bool:
        return _now() < self.play_cursor

    async def on_audio(self, pcm: bytes) -> None:
        was_speaking = self.ep.speaking
        for utt in self.ep.feed(pcm):
            if utt.partial:
                # Speculative turn-taking: transcribe at the first pause. If the candidate is really done, the
                # transcript is ready by the time the endpoint fires; if they carry on, it is thrown away.
                if self.spec:
                    self.spec[1].cancel()
                self.spec = (utt.speech_ms, asyncio.create_task(self.d.stt.transcribe(utt.pcm, self._lang())))
                continue
            await self.on_utterance(utt)
        if self.ep.speaking:
            self.last_voice_at = _now()
        # Server-side barge-in for clients that do not report it: sustained speech while the AI is audible.
        if self.ep.speaking and self.ai_playing() and self.ep.speech_ms >= 360 and not self.barge_flag:
            await self.interrupt("server")
        if not was_speaking and self.ep.speaking:
            await self.send({"t": "candidate_speaking"})

    async def on_utterance(self, utt) -> None:
        end_at = _now() - utt.silence_ms / 1000
        merged = False
        if self.think and not self.think.done() and not self.audio_sent_this_reply and self.last_cand:
            self.think.cancel()          # they carried on talking before we answered: fold both parts into one turn
            merged = True
            if self.pb and not self.pb.sentences:
                await self.delete_turn(self.pb.turn_id)
                self.pb = None
        if self.ai_playing():
            await self.interrupt("late")
        self.think = asyncio.create_task(self.turn(utt, end_at, merged))

    # ----------------------------------------------------------------------------------------------- interruption
    async def interrupt(self, who: str) -> None:
        if self.barge_flag:
            return
        self.barge_flag = True
        pb = self.pb
        if pb and not pb.cancelled and (self.ai_playing() or (self.speak_task and not self.speak_task.done())):
            pb.cancelled = True
            self.d.counters["barge_ins"] += 1
            self.st["interruptions"] = self.st.get("interruptions", 0) + 1
            if self.speak_task and not self.speak_task.done():
                self.speak_task.cancel()
            await self.send({"t": "stop_audio", "utt": pb.utt})
            self.play_cursor = 0.0
            await self.finalize_playback(pb, interrupted=True)
            self.interrupted_after = pb.spoken_text()[-160:]
            self.last_pb = pb
            self.pb = None
        else:
            self.barge_flag = False

    async def finalize_playback(self, pb: Playback, interrupted: bool = False) -> None:
        if not pb.sentences:
            await self.delete_turn(pb.turn_id)
            return
        text = " ".join(t for t, _ in pb.sentences)
        cut = interrupted or pb.cancelled
        await self.update_turn(pb.turn_id, text=text, interrupted=cut, spoken_text=pb.spoken_text() if cut else text,
                               duration_s=round(pb.sent_ms / 1000, 1))

    # ----------------------------------------------------------------------------------------------- candidate turn
    async def turn(self, utt, end_at: float, merged: bool) -> None:
        m: dict = {"endpoint_ms": utt.silence_ms}
        try:
            t0 = _now()
            spec, self.spec = self.spec, None
            try:
                if spec and spec[0] == utt.speech_ms and not spec[1].cancelled():
                    text = await spec[1]
                    m["speculative"] = True
                else:
                    if spec:
                        spec[1].cancel()
                    text = await self.d.stt.transcribe(utt.pcm, self._lang())
            except Exception:
                self.d.counters["stt_errors"] += 1
                text = ""
                await self.send({"t": "notice", "level": "warn", "text": "Having trouble hearing you. Please try again."})
            m["stt_ms"] = (_now() - t0) * 1000
            m["end_at"] = end_at
            await self.send({"t": "candidate_text", "text": text, "final": True, "merged": merged})
            if not text.strip() or not words(text):
                self.barge_flag = False
                if self.last_pb and self.last_pb.remainder() and utt.speech_ms < 900:
                    await self.speak_remainder()
                elif utt.speech_ms >= 900:
                    kw = dict(st=self.st, plan=self.interview["plan"], criteria=self.interview["criteria"], elapsed=self.elapsed,
                              budget=self.budget, title=self.interview["title"])
                    d = await self.d.brain.decide(text="", **kw)
                    await self.reply(d, m)
                return
            if merged and self.last_cand:
                text = (self.last_cand["text"] + " " + text).strip()
                pcm = self.last_cand["pcm"] + utt.pcm
                turn_id = self.last_cand["id"]
                await self.update_turn(turn_id, text=text, audio=pcm)
            else:
                pcm = utt.pcm
                started = max(0.0, self.elapsed - utt.speech_ms / 1000 - utt.silence_ms / 1000)
                t = await self.add_turn("candidate", text, audio=pcm, started_s=round(started, 1), duration_s=round(utt.speech_ms / 1000, 1))
                turn_id = t.id
            self.last_cand = {"id": turn_id, "text": text, "pcm": pcm}
            self.nudges_q = 0
            if BACKCHANNEL.match(text.strip()) and self.last_pb and self.last_pb.remainder():
                await self.update_turn(turn_id, assessment={"backchannel": True})
                await self.speak_remainder()
                return
            await self.respond_to(text, turn_id, m)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.d.counters["errors"] += 1
            self.barge_flag = False
            await self.send({"t": "notice", "level": "warn", "text": "Sorry, I lost my train of thought. Could you say that again?"})

    async def respond_to(self, text: str, turn_id: str, m: dict) -> None:
        self.barge_flag = False
        d = await self.d.brain.decide(text=text, st=self.st, plan=self.interview["plan"], criteria=self.interview["criteria"],
                                      elapsed=self.elapsed, budget=self.budget, title=self.interview["title"], turn_id=turn_id, seq=self.seq)
        apply_directive(self.st, d, self.elapsed, self.interview["plan"])
        for f in d.flags:
            if f not in self.flags:
                self.flags.append(f)
        await self.update_turn(turn_id, assessment={**d.assessment, "decision": d.act, "reason": d.reason, "flags": d.flags},
                               topic_id=self.st.get("current") or "")
        await self.save()
        await self.send({"t": "progress", "topic": len(self.st["covered"]) + (0 if self.st.get("wrapped") else 1),
                         "topics": len(self.st["order"]), "elapsed_s": round(self.elapsed, 1)})
        await self.reply(d, m)

    # ----------------------------------------------------------------------------------------------- AI speech
    async def reply(self, d: Directive, m: dict) -> None:
        """Run the speaking pipeline as its own task so a barge-in can cancel it without touching the listener."""
        self.audio_sent_this_reply = False
        self.speak_task = asyncio.create_task(self.speak(d, m))
        try:
            await self.speak_task
        except asyncio.CancelledError:
            if self.pb is not None and not self.pb.cancelled and not self.speak_task.cancelled():
                raise
            if self.think is not None and self.think.cancelled():
                raise
        finally:
            self.barge_flag = False

    async def filler(self, m: dict) -> None:
        opts = self.d.fillers.get(self._lang())
        if not opts:
            return
        pcm = opts[int(time.time()) % len(opts)]
        m["filler"] = True
        await self.send_audio({"t": "audio", "utt": "filler", "i": 0, "ms": len(pcm) // 32, "text": "", "filler": True}, pcm)
        self.play_cursor = max(self.play_cursor, _now()) + len(pcm) / 2 / SR

    async def speak(self, d: Directive, m: dict) -> None:
        lang = self._lang()
        turn = await self.add_turn("ai", "", act=d.act, topic_id=d.topic_id, started_s=round(self.elapsed, 1))
        pb = Playback(uuid.uuid4().hex[:10], turn.id)
        pb.act = d.act
        self.pb = pb
        end_at = m.get("end_at") or _now()
        t_start = _now()
        await self.send({"t": "ai_start", "utt": pb.utt, "act": d.act})
        out_q: asyncio.Queue = asyncio.Queue()
        interrupted_after, self.interrupted_after = self.interrupted_after, ""
        first_llm: list[float] = []

        async def gen() -> None:
            try:
                try:
                    stream = self.d.brain.compose(d, title=self.interview["title"], language=lang,
                                                  minutes=self.interview["duration_min"], interrupted_after=interrupted_after)
                    async for sent in sentences(stream):
                        if not first_llm:
                            first_llm.append(_now())
                        await out_q.put((sent, asyncio.create_task(self._tts(sent, lang))))
                except LLMError:
                    self.d.counters["llm_errors"] += 1
                    text = FALLBACK_TEXT[d.act].format(q=d.question, c=d.claim)
                    for sent in [x for x in text.replace("? ", "?|").replace(". ", ".|").split("|") if x]:
                        await out_q.put((sent, asyncio.create_task(self._tts(sent, lang))))
            finally:
                await out_q.put(None)

        g = asyncio.create_task(gen())
        filler_timer = None
        if d.act in ("next", "probe", "clarify", "redirect") and m.get("end_at"):
            async def late_filler() -> None:
                await asyncio.sleep(1.15)       # only when the real answer is slow: a filler hides latency, it must not add any
                if not self.audio_sent_this_reply and not pb.cancelled:
                    await self.filler(m)
            filler_timer = asyncio.create_task(late_filler())
        idx = 0
        try:
            while True:
                item = await out_q.get()
                if item is None:
                    break
                sent, task = item
                pcm = await task
                if filler_timer and not filler_timer.done():
                    filler_timer.cancel()
                ms = len(pcm) * 1000 // (2 * SR) if pcm else max(1200, len(sent) * 60)
                if pb.cancelled:
                    break
                await self.send({"t": "ai_text", "utt": pb.utt, "i": idx, "text": sent, "final": False})
                if pcm:
                    await self.send_audio({"t": "audio", "utt": pb.utt, "i": idx, "ms": ms, "text": sent}, pcm)
                    self.play_cursor = max(self.play_cursor, _now()) + ms / 1000
                    pb.sent_ms += ms
                else:
                    await self.send({"t": "notice", "level": "info", "text": "Voice is unavailable for a moment, so I'm showing text."})
                pb.sentences.append((sent, ms))
                if not self.audio_sent_this_reply:
                    self.audio_sent_this_reply = True
                    pb.first_audio_at = _now()
                    m["first_audio_ms"] = (pb.first_audio_at - end_at) * 1000 if m.get("end_at") else 0
                    m["llm_first_ms"] = (first_llm[0] - t_start) * 1000 if first_llm else 0
                    m["tts_first_ms"] = (pb.first_audio_at - (first_llm[0] if first_llm else t_start)) * 1000
                idx += 1
            await g
            await self.send({"t": "ai_done", "utt": pb.utt, "ms": pb.sent_ms, "wrap": d.end_after})
            pb.done = True
            await self.finalize_playback(pb)
            self.last_pb = None
            if d.end_after:
                self.close_after_play = True
                self.tasks.append(asyncio.create_task(self.finish_after(self.play_cursor - _now() + 4.0)))
            if m.get("end_at"):
                await self.record_metrics(m)
            self.last_voice_at = _now()
        except asyncio.CancelledError:
            g.cancel()
            if filler_timer:
                filler_timer.cancel()
            m["barge_in"] = True
            if m.get("end_at") and m.get("first_audio_ms"):
                with contextlib.suppress(Exception):
                    await self.record_metrics(m)
            raise

    async def _tts(self, sent: str, lang: str) -> bytes:
        try:
            return await self.d.tts.synthesize(sent, lang)
        except Exception:
            self.d.counters["tts_errors"] += 1
            return b""

    async def speak_remainder(self) -> None:
        """The candidate only said 'okay' or 'mm-hm' over us: finish the sentence they cut off instead of treating it as an answer."""
        pb = self.last_pb
        rest = pb.remainder() if pb else ""
        self.barge_flag = False
        if not rest:
            return
        turn = await self.add_turn("ai", rest, act="continue")
        npb = Playback(uuid.uuid4().hex[:10], turn.id)
        self.pb, self.last_pb = npb, None
        await self.send({"t": "ai_start", "utt": npb.utt, "act": "continue"})
        pcm = await self._tts(rest, self._lang())
        ms = len(pcm) * 1000 // (2 * SR) if pcm else 1500
        await self.send({"t": "ai_text", "utt": npb.utt, "i": 0, "text": rest, "final": False})
        if pcm:
            await self.send_audio({"t": "audio", "utt": npb.utt, "i": 0, "ms": ms, "text": rest}, pcm)
            self.play_cursor = max(self.play_cursor, _now()) + ms / 1000
        npb.sentences, npb.sent_ms = [(rest, ms)], ms
        npb.done = True
        await self.send({"t": "ai_done", "utt": npb.utt, "ms": ms, "wrap": False})
        await self.finalize_playback(npb)

    async def record_metrics(self, m: dict) -> None:
        row = models.TurnMetric(session_id=self.sid, seq=self.seq, endpoint_ms=m.get("endpoint_ms", 0), stt_ms=m.get("stt_ms", 0),
                                llm_first_ms=m.get("llm_first_ms", 0), tts_first_ms=m.get("tts_first_ms", 0),
                                first_audio_ms=m.get("first_audio_ms", 0), filler=bool(m.get("filler")), barge_in=bool(m.get("barge_in")))
        async with db.session() as s:
            s.add(row)
            await s.commit()
        self.d.counters["replies"] += 1
        await self.send({"t": "metrics", "first_audio_ms": round(m.get("first_audio_ms", 0)), "stt_ms": round(m.get("stt_ms", 0)),
                         "llm_ms": round(m.get("llm_first_ms", 0)), "tts_ms": round(m.get("tts_first_ms", 0))})

    # ----------------------------------------------------------------------------------------------- clock
    async def ticker(self) -> None:
        last = _now()
        n = 0
        while not self.closed:
            await asyncio.sleep(1.0)
            now = _now()
            self.elapsed += now - last
            last = now
            n += 1
            if n % 5 == 0 and not await self.save():
                await self.close_with("superseded")
                return
            if n % 2 == 0:
                await self.send({"t": "clock", "elapsed_s": round(self.elapsed, 1), "remaining_s": max(0, round(self.budget - self.elapsed))})
            busy = (self.ep.speaking or self.ai_playing() or (self.think is not None and not self.think.done())
                    or (self.speak_task is not None and not self.speak_task.done()))
            if self.st.get("wrapped") or self.close_after_play:
                continue
            if self.elapsed >= self.budget + 15 or (self.elapsed >= self.budget and not busy):
                await self.force_wrap()
                continue
            ref = max(self.last_voice_at, self.play_cursor)
            if not busy and now - ref > self.cfg.nudge_after_s:
                self.last_voice_at = now
                self.nudges_q += 1
                if self.nudges_q > 3:
                    await self.finish("no_response")
                    return
                if self.nudges_q <= 2:
                    self.think = asyncio.create_task(self.nudge())

    async def nudge(self) -> None:
        d = await self.d.brain.decide(text="", st=self.st, plan=self.interview["plan"], criteria=self.interview["criteria"],
                                      elapsed=self.elapsed, budget=self.budget, title=self.interview["title"], kind="silence")
        await self.reply(d, {})

    async def force_wrap(self) -> None:
        if self.think and not self.think.done():
            self.think.cancel()
        if self.speak_task and not self.speak_task.done():
            self.speak_task.cancel()
        d = Directive("wrap", end_after=True, reason="time budget reached")
        apply_directive(self.st, d, self.elapsed, self.interview["plan"])
        await self.save()
        self.think = asyncio.create_task(self.reply(d, {}))

    async def finish_after(self, delay: float) -> None:
        await asyncio.sleep(max(1.0, delay))
        if not self.closed:
            await self.finish("completed")

    async def finish(self, reason: str) -> None:
        if self.closed:
            return
        self.st["wrapped"] = True
        await self.save(status="completed", ended_at=dt.datetime.now(dt.timezone.utc), end_reason=reason)
        async with db.session() as s:
            if not (await s.execute(select(models.Evaluation).where(models.Evaluation.session_id == self.sid))).scalar_one_or_none():
                s.add(models.Evaluation(session_id=self.sid, status="pending"))
                await s.commit()
        await self.send({"t": "ended", "reason": reason})
        from ..jobs import kick_evaluation
        kick_evaluation(self.sid)
        self.closed = True
        with contextlib.suppress(Exception):
            await self.ws.close(1000)
