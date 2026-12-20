"""One live interview connection.

Authoritative state is the database, never this object, so a refresh, a dropped connection, a second worker or a
redeploy all resume the same interview: connect, load, carry on. What lives here is only the audio plumbing.

Hot path of one reply (no second model call):
    endpoint -> transcript (often already done speculatively at the first pause) -> one assessment call ->
    deterministic policy -> scripted sentences (questions pre-synthesised and cached) -> audio
"""
from __future__ import annotations

import asyncio
import contextlib
import copy
import datetime as dt
import json
import re
import time
import uuid

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from .. import db, models
from ..agent.brain import BACKCHANNEL, Directive, apply_directive, words
from ..agent.plan import initial_state
from ..agent.script import T, one_ask, render

# Acts that put the topic's question in front of the candidate: the screen keeps it pinned while they answer.
QUESTION_ACTS = {"open", "next", "skip_audio", "repeat", "resume", "human_ack", "redirect"}
from ..config import get_settings
from ..deps import Deps
from .vad import SR, Endpointer

FILLER_AFTER_S = 1.0
HOLD_MS = 1700
# Words a sentence does not end on. If the transcript at the first pause ends with one, they are mid-thought.
UNFINISHED = re.compile(r"\b(and|but|so|because|or|like|um+|uh+|er|then|which|that|the|a|an|to|of|with|for|my|our|is|was|were|"
                        r"if|when|where|actually|basically|और|तो|लेकिन|क्योंकि|मतलब|कि|के|की|का)[\s,.…-]*$", re.I)


def _now() -> float:
    return time.monotonic()


PROCTOR_KINDS = {"tab_away", "fullscreen_exit", "face_missing", "multiple_faces", "multiple_people", "looking_down", "looking_away",
                 "phone_seen", "screen_in_view", "virtual_camera", "camera_off", "camera_checks_unavailable", "multiple_screens",
                 "split_screen", "typing", "paste", "copy", "camera_stats"}


class Playback:
    """What the interviewer has sent to the candidate in one utterance, and how much of it was actually heard."""

    def __init__(self, utt: str, turn_id: str):
        self.utt, self.turn_id = utt, turn_id
        self.sentences: list[tuple[str, int]] = []      # (text, duration_ms) as sent to the client
        self.sent_ms = 0
        self.played_ms: int | None = None               # reported by the client
        self.started = _now()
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
        self.last_pb: Playback | None = None            # the last interrupted utterance, for "mm-hm, go on"
        self.play_cursor = 0.0                          # monotonic time at which audio already sent finishes playing
        self.think: asyncio.Task | None = None
        self.speak_task: asyncio.Task | None = None
        self.tasks: list[asyncio.Task] = []
        self.last_voice_at = _now()
        self.seq = 0
        self.last_cand: dict | None = None
        self.inflight: dict | None = None               # the candidate turn being heard/answered: parts, db row
        self.spec: tuple[int, asyncio.Task] | None = None
        self.audio_sent_this_reply = False
        self.nudges_q = 0
        self.close_after_play = False
        self.barge_flag = False
        self.flags: list[str] = []
        self.last_ai_text = ""
        self.name = ""
        self.nudge_after = self.cfg.nudge_after_s
        self.barge_ms = 600
        self.withdrawn = False                          # the candidate withdrew consent: write nothing more, ever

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

    def _plan_item(self, tid: str | None) -> dict:
        return next((p for p in self.interview["plan"] if p["id"] == tid), {})

    async def load(self) -> bool:
        async with db.session() as s:
            sess = (await s.execute(select(models.Session).where(models.Session.token == self.token)
                                    .options(selectinload(models.Session.interview)))).scalar_one_or_none()
            if not sess:
                return False
            self.sid = sess.id
            iv = sess.interview
            lang = sess.language or iv.language            # the language the candidate chose, else the interview's
            base_plan = iv.plan if lang == iv.language else (iv.plan_i18n or {}).get(lang) or iv.plan
            self.interview = {"id": iv.id, "title": iv.title, "language": lang, "duration_min": iv.duration_min, "practice": iv.kind == "practice",
                              "criteria": iv.criteria, "plan": base_plan, "role_facts": iv.role_facts or ""}
            self.accommodation = bool(sess.accommodation)
            self.human_requested = sess.human_requested_at is not None
            self.name = sess.candidate_name or ""
            self.consented = sess.consent_at is not None
            saved = dict(sess.agent_state or {})
            # Resume tailoring and resume claims may be stored before the interview starts: merge, never replace.
            self.st = saved if "order" in saved else {**initial_state(base_plan, iv.criteria), **saved}
            tailored = self.st.get("tailored") or {}
            if tailored:
                self.interview["plan"] = [{**p, "question": tailored[p["id"]]["question"]} if p["id"] in tailored else p for p in base_plan]
            self.elapsed = float(sess.elapsed_s or 0.0)
            self.flags = list(sess.integrity_flags or [])
            self.gaze_exempt = bool(getattr(sess, "gaze_exempt", False))
            self.status = sess.status
            if not self.consented or self.status in ("completed", "abandoned", "withdrawn"):
                return True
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
            last_ai = (await s.execute(select(models.Turn).where(models.Turn.session_id == sess.id, models.Turn.role == "ai")
                                       .order_by(models.Turn.seq.desc()).limit(1))).scalar_one_or_none()
            if last_ai:
                self.last_ai_text = last_ai.spoken_text or last_ai.text
        self.budget = self.interview["duration_min"] * 60.0
        if getattr(self, "accommodation", False):
            # Asked for on the consent page: longer pauses before Maya speaks, more time, and no talking over.
            self.budget *= 1.25
            self.ep = Endpointer(max(self.cfg.endpoint_silence_ms, 1600), self.cfg.max_utterance_s, pause_ms=700)
            self.nudge_after = max(self.cfg.nudge_after_s, 30.0)
            self.barge_ms = 900
        return True

    def prewarm(self) -> None:
        """Synthesise every line this interview can need before it is needed: questions, rephrasings, fixed lines."""
        lang = self._lang()
        t = T.get(lang, T["en-IN"])
        texts = [p["question"] for p in self.interview["plan"]] + [p.get("simple", "") for p in self.interview["plan"]]
        texts += t["transitions"] + list(t["probe_generic"].values())
        texts += [t[k] for k in ("clarify", "redirect", "redirect_q", "empty", "nudge1", "nudge2", "resume", "wrap", "wrap_time")]
        if self.seq == 0:
            texts.insert(0, render(Directive("open"), lang=lang, name=self.name, minutes=self.interview["duration_min"])[0])
        if hasattr(self.d.tts, "prewarm"):
            self.tasks.append(asyncio.create_task(self.d.tts.prewarm(texts, lang)))

    async def save(self, **extra) -> bool:
        """Persist agent state. Returns False if another connection has taken this interview over."""
        if self.withdrawn:
            return False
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
        if self.withdrawn:
            raise asyncio.CancelledError()
        self.seq += 1
        t = models.Turn(session_id=self.sid, seq=self.seq, role=role, text=text, **kw)
        async with db.session() as s:
            s.add(t)
            await s.commit()
        return t

    async def update_turn(self, turn_id: str, **kw) -> None:
        if self.withdrawn:
            return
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

    def kw(self) -> dict:
        return dict(st=self.st, plan=self.interview["plan"], criteria=self.interview["criteria"], elapsed=self.elapsed,
                    budget=self.budget, title=self.interview["title"], language=self._lang(), role_facts=self.interview.get("role_facts", ""))

    # ----------------------------------------------------------------------------------------------- main loop
    async def run(self) -> None:
        if not await self.load():
            await self.ws.close(4404)
            return
        if not self.consented:
            await self.send({"t": "error", "code": "no_consent"})
            await self.ws.close(4403)
            return
        if self.status in ("completed", "abandoned", "withdrawn"):
            await self.send({"t": "ended", "reason": "already_complete"})
            await self.ws.close(1000)
            return
        old = self.d.live.get(self.token)
        if old is not None and old is not self:
            await old.close_with("superseded")
        self.d.live[self.token] = self
        if self.reconnect:
            self.d.counters["reconnects"] += 1
        self.prewarm()
        self.tasks.append(asyncio.create_task(self.ticker()))
        try:
            await self.send({"t": "ready", "resume": self.reconnect and self.seq > 0, "budget_s": self.budget,
                             "question": one_ask(self.st.get("last_question", "")) if not self.st.get("qa") else "",
                             "elapsed_s": round(self.elapsed, 1), "remaining_s": max(0, round(self.budget - self.elapsed)),
                             "history": await self.history(), "topics": len(self.st["order"]),
                             "topic": len(self.st.get("covered", [])) + (1 if self.st.get("current") else 0)})
            self.tasks.append(asyncio.create_task(self.start()))
            while not self.closed:
                msg = await self.ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    await self.on_audio(msg["bytes"])
                elif msg.get("text") is not None:
                    try:
                        m = json.loads(msg["text"])
                        if not isinstance(m, dict):
                            raise TypeError("not an object")
                        await self.on_text(m)
                    except (ValueError, TypeError, KeyError, AttributeError):
                        self.d.counters["bad_messages"] += 1   # a stray message never ends a live interview
        except (WebSocketDisconnect, RuntimeError):
            pass
        except Exception:
            self.d.counters["errors"] += 1
            raise
        finally:
            await self.shutdown()

    async def shutdown(self) -> None:
        self.closed = True
        for t in [self.think, self.speak_task, *self.tasks, *(p.get("task") for p in (self.inflight or {}).get("parts", []))]:
            if t and not t.done() and t is not asyncio.current_task():
                t.cancel()
        if self.spec:
            self.spec[1].cancel()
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
            if last is None:
                d = await self.d.brain.decide(text="", kind="first", **self.kw())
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
                d = await self.d.brain.decide(text="", kind="resume", **self.kw())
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
            if m.get("utt") != "filler":
                self.play_cursor = 0.0
                self.ai_finished_at = _now()          # when the candidate actually heard the end of Maya's line
            self.last_voice_at = _now()
            if self.close_after_play:
                await self.finish("completed")
        elif t == "barge_in":
            if m.get("utt") and self.pb and m["utt"] == self.pb.utt:
                self.pb.played_ms = int(m.get("ms", 0))
            await self.interrupt("client")
        elif t == "end":
            await self.finish("candidate_ended")
        elif t == "integrity" and m.get("kind") in ("looking_down", "looking_away") and getattr(self, "gaze_exempt", False):
            pass                                  # the candidate said a camera misreads their eyes: never noted
        elif t == "integrity" and m.get("kind") in PROCTOR_KINDS:
            num = lambda k, hi: max(0, min(int(m.get(k) or 0) if isinstance(m.get(k), (int, float)) else 0, hi))
            if m["kind"] == "camera_stats":       # running totals: keep the latest
                self.st["camera_stats"] = {"face_pct": num("pct", 100), "attention_pct": num("count", 100), "at_s": round(self.elapsed, 1)}
            else:
                ev = self.st.setdefault("integrity_events", [])
                if len(ev) < 300:
                    ev.append({"kind": m["kind"], "ms": num("ms", 3_600_000), "count": num("count", 10_000),
                               "detail": str(m.get("detail") or "")[:60], "at_s": round(self.elapsed, 1)})
        elif t == "control" and m.get("action") in ("repeat", "moment"):
            await self.control(m["action"])
        elif t == "ping":
            await self.send({"t": "pong", "ts": m.get("ts")})

    def _integrity_meta(self, turn_id: str, text: str, end_at: float, speech_ms: int) -> None:
        """How soon the answer began after Maya finished, kept for the integrity notes; and Maya's live check."""
        from ..integrity import looks_read
        ref = max(self.play_cursor or 0.0, getattr(self, "ai_finished_at", 0.0))
        lead = round((end_at - speech_ms / 1000) - ref, 2) if ref else None
        meta = self.st.setdefault("answer_meta", {})
        meta[turn_id] = {"lead_s": lead, "words": len(text.split())}
        if len(meta) > 80:
            meta.pop(next(iter(meta)))
        ow = self.st.get("own_words")
        if ow and ow.get("pending"):
            # The answer to "in your own words": does it keep the substance, in their words, with some detail?
            orig = set(re.findall(r"[a-z]{4,}|[\u0900-\u097F]{3,}", ow.get("original", "").lower()))
            now = set(re.findall(r"[a-z]{4,}|[\u0900-\u097F]{3,}", text.lower()))
            ok = len(text.split()) >= 15 and len(orig & now) >= 2 and not looks_read(text, lead)
            ow.update(pending=False, result="ok" if ok else "weak", answer_turn=turn_id)
        elif not ow and looks_read(text, lead) and self.st.get("current"):
            self.st["own_words"] = {"pending": True, "queued": True, "at_s": round(self.elapsed, 1), "turn_id": turn_id, "original": text[:600]}

    def ai_playing(self) -> bool:
        return _now() < self.play_cursor

    async def on_audio(self, pcm: bytes) -> None:
        if self.close_after_play or self.st.get("wrapped"):
            return                                          # the goodbye is playing: nothing more to hear
        was_speaking = self.ep.speaking
        emitted = False
        for utt in self.ep.feed(pcm):
            if not utt.partial:
                emitted = True
            if utt.partial:
                # Speculative turn-taking: transcribe at the first pause. If the candidate is really done, the
                # transcript is ready by the time the endpoint fires; if they carry on, it is thrown away.
                if self.spec:
                    self.spec[1].cancel()
                task = asyncio.create_task(self._stt(utt.pcm))
                self.spec = (utt.speech_ms, task)
                speech_ms = utt.speech_ms
                task.add_done_callback(lambda t, ms=speech_ms: self._maybe_hold(t, ms))
                continue
            await self.on_utterance(utt)
        if self.ep.speaking:
            self.last_voice_at = _now()
        inf = self.inflight
        # They started talking again before our reply was audible: hold the reply and let them finish.
        if (self.ep.speaking and self.ep.speech_ms >= 300 and inf and not inf["held"] and not self.audio_sent_this_reply
                and self.think is not None and not self.think.done()):
            self.think.cancel()
            inf["held"], inf["held_by_voice"] = True, True
            self.d.counters["replies_held_for_candidate"] += 1
        # ...and if that turned out to be a cough rather than words, answer what they had said.
        if was_speaking and not self.ep.speaking and not emitted and inf and inf.get("held_by_voice"):
            inf["held"], inf["held_by_voice"] = False, False
            self.think = asyncio.create_task(self.turn(inf["last_utt"], inf["end_at"], True))
        # Server-side barge-in for clients that do not report it: sustained speech while the AI is audible.
        if self.ep.speaking and self.ai_playing() and self.ep.speech_ms >= self.barge_ms and not self.barge_flag:
            await self.interrupt("server")
        if not was_speaking and self.ep.speaking:
            await self.send({"t": "candidate_speaking"})

    def _maybe_hold(self, task: asyncio.Task, speech_ms: int) -> None:
        if task.cancelled() or task.exception() is not None:
            return
        text = task.result() or ""
        if self.ep.speaking and self.ep.speech_ms == speech_ms and UNFINISHED.search(text.strip()):
            self.ep.hold(HOLD_MS + (900 if getattr(self, "accommodation", False) else 0))
            self.d.counters["endpoint_holds"] += 1

    async def _stt(self, pcm: bytes) -> str:
        try:
            return await self.d.stt.transcribe(pcm, self._lang())
        except asyncio.CancelledError:
            raise
        except Exception:
            self.d.counters["stt_errors"] += 1
            return ""

    async def on_utterance(self, utt) -> None:
        end_at = _now() - utt.silence_ms / 1000
        thinking = self.think is not None and not self.think.done()
        cont = self.inflight is not None and (self.inflight["held"] or (thinking and not self.audio_sent_this_reply))
        merged = False
        if cont and thinking:
            self.think.cancel()      # they carried on before we answered: one answer, not two
            merged = True
            if self.pb and not self.pb.sentences:
                await self.delete_turn(self.pb.turn_id)
                self.pb = None
        if not cont:
            self.inflight = {"parts": [], "turn_id": None, "held": False}
        spec, self.spec = self.spec, None
        if spec and spec[0] == utt.speech_ms:
            task, reused = spec[1], True
        else:
            if spec:
                spec[1].cancel()
            task, reused = asyncio.create_task(self._stt(utt.pcm)), False
        self.inflight["parts"].append({"pcm": utt.pcm, "speech_ms": utt.speech_ms, "task": task, "speculative": reused,
                                       "snr_db": utt.snr_db, "clip_pct": utt.clip_pct})
        self.inflight.update(last_utt=utt, end_at=end_at, held_by_voice=False)
        if utt.forced:
            # A monologue longer than one STT request: keep listening, answer when they actually stop.
            self.inflight["held"] = True
            return
        self.inflight["held"] = False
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
            self.last_ai_text = pb.spoken_text()
            self.last_pb = pb
            self.pb = None
        elif self.ai_playing():                              # only a filler was playing: just stop it
            await self.send({"t": "stop_audio", "utt": "filler"})
            self.play_cursor = 0.0
            self.barge_flag = False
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
    async def filler_watch(self, end_at: float, m: dict) -> None:
        """If no reply is audible a second after they stopped, a short 'mm-hm' says we heard them. Once per turn."""
        await asyncio.sleep(max(0.0, end_at + FILLER_AFTER_S - _now()))
        if not self.audio_sent_this_reply and not self.closed and not self.ep.speaking:
            opts = self.d.fillers.get(self._lang())
            if opts:
                pcm = opts[self.seq % len(opts)]
                m["filler"] = True
                await self.send_audio({"t": "audio", "utt": "filler", "i": 0, "ms": len(pcm) // 32, "text": "", "filler": True}, pcm)
                self.play_cursor = max(self.play_cursor, _now()) + len(pcm) / 2 / SR

    async def turn(self, utt, end_at: float, merged: bool) -> None:
        m: dict = {"endpoint_ms": utt.silence_ms, "end_at": end_at}
        self.audio_sent_this_reply = False
        fw = asyncio.create_task(self.filler_watch(end_at, m))
        inf = self.inflight
        try:
            t0 = _now()
            texts = []
            for p in inf["parts"]:
                if "text" not in p:
                    p["text"] = await asyncio.shield(p["task"])
                texts.append(p["text"])
            m["stt_ms"] = (_now() - t0) * 1000
            m["speculative"] = inf["parts"][-1]["speculative"]
            text = " ".join(x for x in texts if x).strip()
            pcm = b"".join(p["pcm"] for p in inf["parts"])
            speech_ms = sum(p["speech_ms"] for p in inf["parts"])
            await self.send({"t": "candidate_text", "text": text, "final": True, "merged": merged})
            if not text or not words(text):
                self.barge_flag = False
                self.inflight = None
                if self.last_pb and self.last_pb.remainder() and speech_ms < 900:
                    await self.speak_remainder()
                elif speech_ms >= 900:
                    d = await self.d.brain.decide(text="", **self.kw())
                    await self.reply(d, m)
                return
            audio = self.audio_quality(inf["parts"], text, speech_ms)
            m["audio"] = audio
            if inf["turn_id"]:
                await self.update_turn(inf["turn_id"], text=text, audio=pcm, duration_s=round(speech_ms / 1000, 1))
            else:
                started = max(0.0, self.elapsed - (_now() - end_at) - speech_ms / 1000)
                t = await self.add_turn("candidate", text, audio=pcm, started_s=round(started, 1), duration_s=round(speech_ms / 1000, 1))
                inf["turn_id"] = t.id
            turn_id = inf["turn_id"]
            self.last_cand = {"id": turn_id, "text": text, "pcm": pcm}
            self.nudges_q = 0
            self._integrity_meta(turn_id, text, end_at, speech_ms)
            if BACKCHANNEL.match(text) and self.last_pb and self.last_pb.remainder():
                await self.update_turn(turn_id, assessment={"backchannel": True, "reason": "a backchannel while Maya spoke; she finished her sentence"})
                self.inflight = None
                await self.speak_remainder()
                return
            if audio["poor"] and self.st.get("unclear_asks", 0) < 2 and not self.st.get("wrapped"):
                # Never judge what we could not hear: ask again, and keep this answer out of the score.
                self.st["unclear_asks"] = self.st.get("unclear_asks", 0) + 1
                self.d.counters["unclear_audio_asks"] += 1
                await self.update_turn(turn_id, assessment={"audio": audio, "unclear": True, "decision": "unclear",
                                                            "reason": f"audio too poor to judge ({audio['why']}); asked to repeat, not scored"})
                await self.save()
                self.inflight = None
                await self.reply(Directive("unclear", topic_id=self.st.get("current"), reason="audio unclear"), m)
                return
            await self.respond_to(text, turn_id, m)
            self.inflight = None
        except asyncio.CancelledError:
            raise
        except Exception:
            self.d.counters["errors"] += 1
            self.barge_flag = False
            self.inflight = None
            await self.send({"t": "notice", "level": "warn", "text": "Sorry, I lost my train of thought. Could you say that again?"})
        finally:
            fw.cancel()

    @staticmethod
    def audio_quality(parts: list[dict], text: str, speech_ms: int) -> dict:
        """How well we could hear this answer. A noisy line, a clipping mic or a transcript far too short for the
        speech behind it means the words on record may not be what the candidate said."""
        total = max(sum(p["speech_ms"] for p in parts), 1)
        snr = round(sum(p.get("snr_db", 0) * p["speech_ms"] for p in parts) / total, 1)
        clip = round(max((p.get("clip_pct", 0) for p in parts), default=0), 2)
        wps = round(len(words(text)) / max(speech_ms / 1000, 0.1), 2)
        why = []
        if snr and snr < 8:
            why.append(f"background noise close to speech level ({snr} dB)")
        if clip > 1.5:
            why.append(f"microphone clipping on {clip}% of samples")
        if speech_ms >= 3000 and wps < 0.35:
            why.append(f"only {len(words(text))} words heard in {speech_ms / 1000:.0f} s of speech")
        return {"snr_db": snr, "clip_pct": clip, "wps": wps, "poor": bool(why), "why": "; ".join(why)}

    async def respond_to(self, text: str, turn_id: str, m: dict) -> None:
        self.barge_flag = False
        t0 = _now()
        snapshot = copy.deepcopy(self.st)
        try:
            d = await self.d.brain.decide(text=text, turn_id=turn_id, seq=self.seq, asked=self.last_ai_text, **self.kw())
        except asyncio.CancelledError:
            self.st.clear()
            self.st.update(snapshot)          # the decision never happened: the merged turn will be decided afresh
            raise
        m["llm_first_ms"] = (_now() - t0) * 1000
        if (d.assessment or {}).get("degraded"):
            self.d.counters["assess_fallbacks"] += 1     # the model was too slow or down; Maya used the plan's own words
        apply_directive(self.st, d, self.elapsed, self.interview["plan"])
        for f in d.flags:
            if f not in self.flags and f != "human_requested":
                self.flags.append(f)
        if self.st.get("human_requested") and not self.human_requested:
            self.human_requested = True
            async with db.session() as s:
                sess = await s.get(models.Session, self.sid)
                sess.human_requested_at = dt.datetime.now(dt.timezone.utc)
                await s.commit()
        await self.update_turn(turn_id, assessment={**{k: v for k, v in d.assessment.items() if k not in ("ack", "probe", "readback")},
                                                     "decision": d.act, "reason": d.reason, "flags": d.flags,
                                                     **({"audio": m["audio"]} if m.get("audio") else {})},
                               topic_id=self.st.get("current") or "")
        await self.send({"t": "progress", "topic": len(self.st["covered"]) + (0 if self.st.get("wrapped") else 1),
                         "topics": len(self.st["order"]), "elapsed_s": round(self.elapsed, 1)})
        try:
            await self.reply(d, m)
        except asyncio.CancelledError:
            if not self.audio_sent_this_reply:   # cancelled before a word was heard: undo the decision too
                self.st.clear()
                self.st.update(snapshot)
            raise
        await self.save()

    # ----------------------------------------------------------------------------------------------- AI speech
    async def reply(self, d: Directive, m: dict) -> None:
        """Run the speaking pipeline as its own task so a barge-in can cancel it without touching the listener."""
        self.speak_task = asyncio.create_task(self.speak(d, m))
        try:
            await self.speak_task
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise                               # we were cancelled ourselves (merge, shutdown): propagate
        finally:
            self.barge_flag = False

    def _ended_by(self, d: Directive) -> str:
        if "time" in d.reason:
            return "time"
        if d.reason.startswith("stop"):
            return "stop"
        return ""

    async def speak(self, d: Directive, m: dict) -> None:
        lang = self._lang()
        sents = render(d, lang=lang, name=self.name, minutes=self.interview["duration_min"], seq=self.seq,
                       simple=self._plan_item(d.topic_id or self.st.get("current")).get("simple", ""), ended_by=self._ended_by(d),
                       practice=bool(self.interview.get("practice")))
        ow = self.st.get("own_words") or {}
        if ow.get("queued") and d.act in ("probe", "readback"):
            from ..agent.script import own_words_line
            sents = [own_words_line(lang)]          # once per interview: the follow-up becomes "in your own words"
            ow["queued"] = False
        elif ow.get("queued") and d.act not in ("probe", "readback"):
            ow.update(queued=False, pending=False, result="not asked")
        norm = lambda x: re.sub(r"\W+", " ", (x or "").lower()).strip()
        if d.act == "probe" and sents and norm(sents[-1]):
            # Never the same follow-up twice on one topic: the candidate already heard it and did not have more to say
            # to it. The next most useful kind of follow-up is asked instead.
            from ..agent.script import _overlap, generic_probe, probe_kind_of
            topic = d.topic_id or self.st.get("current") or ""
            said = self.st.setdefault("probe_lines", {}).setdefault(topic, [])
            kinds = self.st.setdefault("probe_kinds", {}).setdefault(topic, [])
            reworded = any(_overlap(sents[-1], x) >= 0.6 for x in said) or _overlap(sents[-1], d.question or "") >= 0.9
            # ("Which microservice did you target?" twice, or the topic's own question asked again as a follow-up)
            if norm(sents[-1]) in said or norm(sents[-1]) in norm(self.last_ai_text or "") or probe_kind_of(sents[-1], lang) in kinds or reworded:
                alt = generic_probe(d.gaps, lang, avoid={probe_kind_of(x, lang) for x in said} | set(kinds))
                sents = [x for x in sents[:-1] if x] + [alt]
            recent = self.st.setdefault("generic_recent", [])
            k = probe_kind_of(sents[-1], lang)
            if k and k in recent[-2:]:
                # The same fixed follow-up on topic after topic sounds like a recording: rotate across the interview.
                alt = generic_probe(d.gaps, lang, avoid={probe_kind_of(x, lang) for x in said} | set(kinds) | set(recent[-2:]))
                sents, k = [x for x in sents[:-1] if x] + [alt], probe_kind_of(alt, lang)
            said.append(norm(sents[-1]))
            if k:
                recent.append(k)
                del recent[:-4]
                if k not in kinds:
                    kinds.append(k)
        # The same acknowledgement twice in one interview sounds like a recording: say each one once.
        said_acks = self.st.setdefault("acks", [])
        if len(sents) > 1 and re.search(r",\s*(got it|समझ गई)[.।]?$", sents[0], re.I):
            key = re.sub(r"\W+", " ", sents[0].lower()).strip()
            if key in said_acks:
                sents = sents[1:]
            else:
                said_acks.append(key)
                del said_acks[:-30]
        turn = await self.add_turn("ai", "", act=d.act, topic_id=d.topic_id, started_s=round(self.elapsed, 1))
        pb = Playback(uuid.uuid4().hex[:10], turn.id)
        pb.act = d.act
        self.pb = pb
        end_at = m.get("end_at") or _now()
        t_start = _now()
        shown = one_ask(d.question) if d.act in QUESTION_ACTS and d.question else ""
        await self.send({"t": "ai_start", "utt": pb.utt, "act": d.act, **({"question": shown} if shown else {})})
        tasks = [asyncio.create_task(self._tts(x, lang)) for x in sents]     # all at once: cached lines return instantly
        try:
            for i, (sent, task) in enumerate(zip(sents, tasks)):
                pcm = await task
                if pb.cancelled:
                    break
                ms = len(pcm) * 1000 // (2 * SR) if pcm else max(1200, len(sent) * 60)
                await self.send({"t": "ai_text", "utt": pb.utt, "i": i, "text": sent})
                if pcm:
                    await self.send_audio({"t": "audio", "utt": pb.utt, "i": i, "ms": ms, "text": sent}, pcm)
                    self.play_cursor = max(self.play_cursor, _now()) + ms / 1000
                    pb.sent_ms += ms
                else:
                    await self.send({"t": "notice", "level": "info", "text": "Voice is unavailable for a moment, so I'm showing text."})
                pb.sentences.append((sent, ms))
                if not self.audio_sent_this_reply:
                    self.audio_sent_this_reply = True
                    m["first_audio_ms"] = (_now() - end_at) * 1000 if m.get("end_at") else 0
                    m["tts_first_ms"] = (_now() - t_start) * 1000
            await self.send({"t": "ai_done", "utt": pb.utt, "ms": pb.sent_ms, "wrap": d.end_after})
            pb.done = True
            await self.finalize_playback(pb)
            self.last_ai_text = " ".join(x for x, _ in pb.sentences)
            self.last_pb = None
            if d.end_after:
                self.close_after_play = True
                self.tasks.append(asyncio.create_task(self.finish_after(self.play_cursor - _now() + 4.0)))
            if m.get("end_at"):
                await self.record_metrics(m)
            self.last_voice_at = _now()
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            m["barge_in"] = True
            if m.get("end_at") and m.get("first_audio_ms"):
                with contextlib.suppress(Exception):
                    await self.record_metrics(m)
            raise

    async def _tts(self, sent: str, lang: str) -> bytes:
        try:
            return await self.d.tts.synthesize(sent, lang)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.d.counters["tts_errors"] += 1
            return b""

    async def speak_remainder(self) -> None:
        """The candidate only said 'okay' or 'mm-hm' over us: finish what we were saying instead of treating it as an answer."""
        pb = self.last_pb
        rest = pb.remainder() if pb else ""
        self.barge_flag = False
        self.last_pb = None
        if not rest:
            return
        turn = await self.add_turn("ai", rest, act="continue")
        npb = Playback(uuid.uuid4().hex[:10], turn.id)
        self.pb = npb
        await self.send({"t": "ai_start", "utt": npb.utt, "act": "continue"})
        pcm = await self._tts(rest, self._lang())
        ms = len(pcm) * 1000 // (2 * SR) if pcm else 1500
        await self.send({"t": "ai_text", "utt": npb.utt, "i": 0, "text": rest})
        if pcm:
            await self.send_audio({"t": "audio", "utt": npb.utt, "i": 0, "ms": ms, "text": rest}, pcm)
            self.play_cursor = max(self.play_cursor, _now()) + ms / 1000
        npb.sentences, npb.sent_ms = [(rest, ms)], ms
        npb.done = True
        await self.send({"t": "ai_done", "utt": npb.utt, "ms": ms, "wrap": False})
        await self.finalize_playback(npb)
        self.last_ai_text = rest

    async def record_metrics(self, m: dict) -> None:
        row = models.TurnMetric(session_id=self.sid, seq=self.seq, endpoint_ms=m.get("endpoint_ms", 0), stt_ms=m.get("stt_ms", 0),
                                llm_first_ms=m.get("llm_first_ms", 0), tts_first_ms=m.get("tts_first_ms", 0),
                                first_audio_ms=m.get("first_audio_ms", 0), filler=bool(m.get("filler")), barge_in=bool(m.get("barge_in")))
        async with db.session() as s:
            s.add(row)
            await s.commit()
        self.d.counters["replies"] += 1
        if m.get("speculative"):
            self.d.counters["speculative_stt_hits"] += 1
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
                    or (self.speak_task is not None and not self.speak_task.done()) or bool(self.inflight and self.inflight["held"]))
            if self.st.get("wrapped") or self.close_after_play:
                continue
            if self.elapsed >= self.budget + 20 or (self.elapsed >= self.budget and not busy):
                await self.force_wrap()
                continue
            ref = max(self.last_voice_at, self.play_cursor, getattr(self, "moment_until", 0.0))
            if not busy and now - ref > self.nudge_after:
                self.last_voice_at = now
                self.nudges_q += 1
                if self.nudges_q > 3:
                    await self.finish("no_response")
                    return
                if self.nudges_q <= 2:
                    self.think = asyncio.create_task(self.nudge())

    async def control(self, action: str) -> None:
        """A button instead of a spoken request: "Repeat the question" or "Give me a moment". Neither is ever held
        against the candidate; both are in the transcript so a reviewer sees why Maya spoke."""
        if self.st.get("wrapped") or self.close_after_play or self.st.get("qa"):
            return
        if (self.think is not None and not self.think.done()) or self.inflight or self.ep.speaking:
            return                                # Maya is already working on an answer: the button would talk over it
        used = self.st.setdefault("controls", {"repeat": 0, "moment": 0})
        if used.get(action, 0) >= (4 if action == "repeat" else 3):
            await self.send({"t": "notice", "level": "info", "text": "Take your time; just start talking when you're ready."})
            return
        used[action] = used.get(action, 0) + 1
        if self.ai_playing():
            await self.interrupt("client")
        q = one_ask(self.st.get("last_question", ""))   # the words she actually said: a double question is asked as one
        d = Directive(action, q, self.st.get("current") or "", reason=f"candidate pressed '{'Repeat the question' if action == 'repeat' else 'Give me a moment'}'")
        if action == "moment":
            self.nudges_q = 0
            self.moment_until = _now() + 45       # no "take your time" nudge while they think
        self.think = asyncio.create_task(self.reply(d, {}))

    async def nudge(self) -> None:
        self.st["nudge_q"] = self.nudges_q
        d = await self.d.brain.decide(text="", kind="silence", **self.kw())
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
