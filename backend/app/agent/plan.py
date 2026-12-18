"""Turning a role and criteria into a question plan, and choosing what to ask next under a time budget."""
from __future__ import annotations

import re
import uuid

from ..providers.llm import LLM, LLMError

DEFAULT_ANCHORS = {
    "1": "No usable evidence: vague, buzzwords, or wrong.",
    "2": "Correct but general: describes the idea without specifics or their own part in it.",
    "3": "Specific: concrete example, their own contribution, and the reasoning behind it.",
    "4": "Specific and reflective: trade-offs weighed, measurable result, adapts when probed.",
}
OPEN_S, WRAP_S = 45, 50   # seconds reserved for the introduction and the close


def _cid() -> str:
    return "c" + uuid.uuid4().hex[:6]


def normalize_criteria(raw: list[dict]) -> list[dict]:
    out = []
    for c in raw:
        name = (c.get("name") or "").strip()
        if not name:
            continue
        out.append({
            "id": c.get("id") or _cid(), "name": name[:80], "description": (c.get("description") or "").strip()[:300],
            "weight": max(1, min(5, int(c.get("weight") or 3))), "must_have": bool(c.get("must_have")),
            "anchors": {**DEFAULT_ANCHORS, **(c.get("anchors") or {})},
        })
    return out[:6]


async def suggest_criteria(llm: LLM, title: str, jd: str) -> list[dict]:
    system = ("You design structured first-round screening criteria for a hiring team. Return JSON: "
              '{"criteria":[{"name","description","weight":1-5,"must_have":bool}]} with 3 to 5 criteria that can be judged '
              "from a spoken 15-minute conversation. Criteria must be job-related and behavioural. Never use protected attributes.")
    user = f"Role: {title}\nJob description:\n{jd[:3000] or '(none given)'}"
    try:
        data = await llm.json("criteria", system, user, hint={"title": title})
        got = normalize_criteria(data.get("criteria", []))
        if len(got) >= 2:
            return got
    except LLMError:
        pass
    from ..providers.llm import _fake_criteria
    return normalize_criteria(_fake_criteria(title)["criteria"])


async def build_plan(llm: LLM, title: str, jd: str, language: str, duration_min: int, criteria: list[dict]) -> list[dict]:
    total = duration_min * 60 - OPEN_S - WRAP_S
    wsum = sum(c["weight"] for c in criteria) or 1
    system = ("You write first-round voice-interview questions. Return JSON "
              '{"questions":[{"criterion_id","question","simple","probe_hints":[...]}]} with exactly one question per criterion, in order. '
              "Each question must be answerable aloud in about a minute, ask for a specific past example (not a definition), "
              "contain one idea only, and be natural when spoken (no lists, no parentheses, under 30 words). "
              "simple is the same question in plainer, shorter words, for a candidate who did not understand it. "
              "probe_hints are 2-3 things a strong answer would contain. Write question and simple in the interview language.")
    user = (f"Role: {title}\nLanguage: {language}\nJob description:\n{jd[:2000] or '(none)'}\n"
            "Criteria:\n" + "\n".join(f"- id={c['id']} | {c['name']}: {c['description']}" for c in criteria))
    qs: list[dict] = []
    try:
        data = await llm.json("plan", system, user, hint={"title": title, "criteria": criteria, "duration_min": duration_min})
        qs = data.get("questions", [])
    except LLMError:
        qs = []
    by_c = {q.get("criterion_id"): q for q in qs if isinstance(q, dict)}
    plan = []
    for c in criteria:
        q = by_c.get(c["id"]) or {}
        question = (q.get("question") or f"Tell me about a time you showed {c['name'].lower()} at work. What was the situation, and what did you do?").strip()
        budget = max(75.0, total * c["weight"] / wsum)
        plan.append({
            "id": "t" + uuid.uuid4().hex[:6], "criterion_id": c["id"], "question": question,
            "simple": str(q.get("simple") or "").strip()[:300] or question,
            "probe_hints": [h for h in (q.get("probe_hints") or []) if isinstance(h, str)][:3],
            "budget_s": round(budget), "min_s": round(budget * 0.45), "max_probes": 2 if c["must_have"] else 1,
        })
    return plan


def topic_order(plan: list[dict], criteria: list[dict]) -> list[str]:
    """Must-haves first, then by weight, so a time squeeze drops the least important topic, never a must-have."""
    cmap = {c["id"]: c for c in criteria}
    return [p["id"] for p in sorted(plan, key=lambda p: (not cmap[p["criterion_id"]]["must_have"], -cmap[p["criterion_id"]]["weight"]))]


def next_topic(state: dict, plan: list[dict], remaining_s: float) -> dict | None:
    """The next uncovered topic that still fits. A topic that cannot fit is skipped and recorded, never rushed."""
    by_id = {p["id"]: p for p in plan}
    for tid in state["order"]:
        if tid in state["covered"] or tid in state["skipped"] or tid == state.get("current"):
            continue
        p = by_id[tid]
        if remaining_s - WRAP_S >= p["min_s"]:
            return p
        state["skipped"].append(tid)
    return None


def initial_state(plan: list[dict], criteria: list[dict]) -> dict:
    return {"order": topic_order(plan, criteria), "current": None, "probes": 0, "topic_started_s": 0.0, "covered": [], "skipped": [],
            "weak_streak": 0, "opened": False, "wrapped": False, "interruptions": 0, "nudges": 0, "last_question": ""}


_ = re
