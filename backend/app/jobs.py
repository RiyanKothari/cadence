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
ABANDON_AFTER_S = 600


def kick_evaluation(sid: str) -> None:
    if sid in _inflight:
        return
    _inflight.add(sid)
    asyncio.get_running_loop().create_task(_run(sid))


async def _run(sid: str) -> None:
    deps = get_deps()
    try:
        for attempt in range(3):
            try:
                await evaluate_session(sid, deps.llm, k=3)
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
        await s.commit()
        pend = (await s.execute(select(models.Evaluation.session_id).where(models.Evaluation.status.in_(["pending", "failed"])))).scalars().all()
    for sid in pend:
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
