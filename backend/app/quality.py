"""Conversation-quality numbers: what happened in the call, measured, not judged."""
from __future__ import annotations

from sqlalchemy import select

from . import db, models


def pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    v = sorted(vals)
    k = (len(v) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)


def summarize(metrics: list[models.TurnMetric]) -> dict:
    fa = [m.first_audio_ms for m in metrics if m.first_audio_ms > 0]
    return {
        "replies": len(metrics),
        "first_audio_p50_ms": pct(fa, 0.5), "first_audio_p95_ms": pct(fa, 0.95),
        "endpoint_p50_ms": pct([m.endpoint_ms for m in metrics], 0.5),
        "stt_p50_ms": pct([m.stt_ms for m in metrics if m.stt_ms > 0], 0.5),
        "llm_first_p50_ms": pct([m.llm_first_ms for m in metrics if m.llm_first_ms > 0], 0.5),
        "tts_first_p50_ms": pct([m.tts_first_ms for m in metrics if m.tts_first_ms > 0], 0.5),
        "fillers": sum(1 for m in metrics if m.filler), "barge_ins": sum(1 for m in metrics if m.barge_in),
        "under_2s": round(sum(1 for x in fa if x <= 2000) / len(fa), 2) if fa else None,
    }


async def session_quality(sid: str) -> dict:
    async with db.session() as s:
        sess = await s.get(models.Session, sid)
        iv = await s.get(models.Interview, sess.interview_id)
        turns = (await s.execute(select(models.Turn).where(models.Turn.session_id == sid).order_by(models.Turn.seq))).scalars().all()
        metrics = (await s.execute(select(models.TurnMetric).where(models.TurnMetric.session_id == sid))).scalars().all()
    cand = [t for t in turns if t.role == "candidate"]
    ai = [t for t in turns if t.role == "ai"]
    cw = sum(len(t.text.split()) for t in cand)
    aw = sum(len(t.text.split()) for t in ai)
    st = sess.agent_state or {}
    budget = iv.duration_min * 60 * (1.25 if sess.accommodation else 1)   # the same budget the runtime gave this candidate
    return {
        **summarize(list(metrics)),
        "interview_s": round(sess.elapsed_s), "budget_s": budget, "time_used_pct": round(100 * sess.elapsed_s / budget) if budget else None,
        "candidate_turns": len(cand), "ai_turns": len(ai), "candidate_share": round(cw / (cw + aw), 2) if cw + aw else None,
        "probes": sum(1 for t in ai if t.act == "probe"), "clarifications": sum(1 for t in ai if t.act == "clarify"),
        "interrupted_ai_turns": sum(1 for t in ai if t.interrupted), "interruptions": st.get("interruptions", 0),
        "reconnects": sess.reconnects, "nudges": sum(1 for t in ai if t.act == "nudge"),
        "topics_covered": len(st.get("covered", [])), "topics_skipped": len(st.get("skipped", [])), "topics_total": len(iv.plan),
        "end_reason": sess.end_reason, "extra_time": bool(sess.accommodation),
    }
