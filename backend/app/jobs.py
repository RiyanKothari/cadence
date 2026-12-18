"""Background work that must survive restarts: evaluations and abandoned-session cleanup.

Both are driven by database rows, not by memory. A redeploy loses nothing: the next worker's sweeper finds the
same pending rows and finishes them.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging

from sqlalchemy import select, update

from . import db, models
from .config import get_settings
from .deps import Deps, get_deps
from .evaluation.evaluator import evaluate_session
from .providers.speech import FILLERS_TEXT

log = logging.getLogger("cadence.jobs")
_inflight: set[str] = set()
_last_try: dict[str, float] = {}
RETRY_FAILED_AFTER_S = 300
ABANDON_AFTER_S = 600


def kick_evaluation(sid: str) -> None:
    if sid in _inflight:
        return
    _inflight.add(sid)
    asyncio.get_running_loop().create_task(_run(sid))


async def _run(sid: str) -> None:
    deps = get_deps()
    import time
    _last_try[sid] = time.monotonic()
    try:
        for attempt in range(3):
            try:
                await evaluate_session(sid, deps.llm, k=get_settings().eval_samples)
                deps.counters["evaluations"] += 1
                return
            except Exception as e:  # noqa: BLE001
                log.warning("evaluation %s attempt %d failed: %s", sid, attempt + 1, e)
                await asyncio.sleep(2 * (attempt + 1))
        deps.counters["evaluation_failures"] += 1
        async with db.session() as s:
            ev = (await s.execute(select(models.Evaluation).where(models.Evaluation.session_id == sid))).scalar_one_or_none()
            if ev:
                ev.status = "failed"
                await s.commit()
    finally:
        _inflight.discard(sid)


async def sweep_once() -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    out = {"abandoned": 0, "evaluations_started": 0}
    async with db.session() as s:
        cutoff = now - dt.timedelta(seconds=ABANDON_AFTER_S)
        stale = (await s.execute(select(models.Session).where(models.Session.status == "live", models.Session.last_seen < cutoff))).scalars().all()
        deps = get_deps()
        for sess in stale:
            if sess.token in deps.live:
                continue
            sess.status, sess.ended_at, sess.end_reason = "completed", now, "disconnected"
            if not (await s.execute(select(models.Evaluation).where(models.Evaluation.session_id == sess.id))).scalar_one_or_none():
                s.add(models.Evaluation(session_id=sess.id, status="pending"))
            out["abandoned"] += 1
        # Retention: voice recordings go after the configured window; the transcript stays for the hiring record.
        old = now - dt.timedelta(days=get_settings().audio_retention_days)
        expired = (await s.execute(select(models.Turn).join(models.Session).where(
            models.Turn.audio.is_not(None), models.Session.ended_at.is_not(None), models.Session.ended_at < old))).scalars().all()
        for t in expired:
            t.audio = None
        out["audio_purged"] = len(expired)
        await s.commit()
        pend = (await s.execute(select(models.Evaluation.session_id, models.Evaluation.status).where(models.Evaluation.status.in_(["pending", "failed"])))).all()
    import time
    from .providers.llm import ping
    deps.llm_ok = await ping(deps.llm)
    for sid, status in pend:
        if not deps.llm_ok:
            break                       # the model is down: leave everything pending, nothing is lost
        if status == "failed" and time.monotonic() - _last_try.get(sid, 0) < RETRY_FAILED_AFTER_S:
            continue
        if sid not in _inflight:
            kick_evaluation(sid)
            out["evaluations_started"] += 1
    return out


async def sweeper() -> None:
    while True:
        try:
            await sweep_once()
        except Exception as e:  # noqa: BLE001
            log.warning("sweeper: %s", e)
        await asyncio.sleep(30)


async def warm_fillers(deps: Deps) -> None:
    """Pre-synthesise the short 'mm-hm' acknowledgements once, so hiding latency never costs latency."""
    for lang, texts in FILLERS_TEXT.items():
        got = []
        for t in texts:
            with contextlib.suppress(Exception):
                pcm = await deps.tts.synthesize(t, lang)
                if pcm:
                    got.append(pcm)
        if got:
            deps.fillers[lang] = got


_ = (get_settings, update)
