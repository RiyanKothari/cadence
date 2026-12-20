"""Turning a role and criteria into a question plan, and choosing what to ask next under a time budget."""
from __future__ import annotations

import logging
import re
import uuid

from ..providers.llm import LLM, LLMError

DEFAULT_ANCHORS = {
    "1": "No usable evidence: vague, buzzwords, or wrong.",
    "2": "Correct but general: describes the idea without specifics or their own part in it.",
    "3": "Specific: concrete example, their own contribution, and the reasoning behind it.",
    "4": "Specific and reflective: trade-offs weighed, measurable result, adapts when probed.",
}
OPEN_S, WRAP_S = 45, 50
log = logging.getLogger("cadence.plan")   # seconds reserved for the introduction and the close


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
    return (await suggest_criteria_with_source(llm, title, jd))[0]


async def suggest_criteria_with_source(llm: LLM, title: str, jd: str) -> tuple[list[dict], str]:
    """The criteria, and where they came from: "model" (written for this role) or "default" (the model failed; a generic set)."""
    system = ("You design structured first-round screening criteria for a hiring team. Return JSON: "
              '{"criteria":[{"name","description","weight":1-5,"must_have":bool}]} with 3 to 5 criteria that can be judged '
              "from a spoken 15-minute conversation. Criteria must be job-related and behavioural. Never use protected attributes.")
    user = f"Role: {title}\nJob description:\n{jd[:3000] or '(none given)'}"
    try:
        data = await llm.json("criteria", system, user, hint={"title": title})
        got = normalize_criteria(data.get("criteria", []))
        if len(got) >= 2:
            return got, "model"
        log.warning("criteria: the model returned %d usable criteria; using the general set", len(got))
    except LLMError as e:
        log.warning("criteria: the model failed (%s); using the general set", str(e)[:200])
    from ..providers.llm import _fake_criteria
    return normalize_criteria(_fake_criteria(title)["criteria"]), "default"


def _usable_question(q: str, language: str) -> bool:
    q = (q or "").strip()
    if len(q.split()) < 5 or len(q.split()) > 40:
        return False
    from .langs import script_ok
    if not script_ok(q, language):       # mostly in the language's script: a voice reads romanised text badly
        return False
    if language == "hi-IN":
        if re.search(r"तुम|बताओ|करो\b|सोचो", q):
            return False                   # an interviewer addresses a candidate as आप, never तुम
    if language == "hi-IN" and "?" not in q and not re.search(r"बताइए|समझाइए|बताएँ|बताएं|बताइये|(?<![\u0900-\u097F])(कैसे|क्या|क्यों|कौन|कौनसा|कौन सा|किस|किसने|किसे|कब|कहाँ)(?![\u0900-\u097F])", q):
        return False                       # "एक बार आपको ... सीखना पड़ा था." is a statement: the candidate hears no question
    return not re.search(r"\b(age|married|religion|caste|pregnan\w*|gender|disabilit\w*)\b", q, re.I)


def _template(c: dict, language: str) -> str:
    from .langs import T_EXTRA
    if language in T_EXTRA:
        return T_EXTRA[language]["template"].format(c=c["name"])
    if language == "hi-IN":
        return f"अपने काम से एक उदाहरण बताइए जहाँ आपने {c['name']} दिखाया हो। स्थिति क्या थी, और आपने खुद क्या किया?"
    return f"Tell me about a time you showed {c['name'].lower()} at work. What was the situation, and what did you do?"


async def build_plan(llm: LLM, title: str, jd: str, language: str, duration_min: int, criteria: list[dict]) -> list[dict]:
    from .prompts import LANG_NAME
    total = duration_min * 60 - OPEN_S - WRAP_S
    wsum = sum(c["weight"] for c in criteria) or 1
    lang_name = LANG_NAME.get(language, language)
    system = ("You write first-round voice-interview questions. Return JSON "
              '{"questions":[{"criterion_id","question","simple","probe_hints":[...]}]} with exactly one question per criterion, '
              "using the criterion_id exactly as given. "
              "Each question must be answerable aloud in about a minute, ask for a specific past example (not a definition), "
              "contain one idea only, and be natural when spoken (no lists, no parentheses, under 30 words). "
              "simple is the same question in plainer, shorter words, for a candidate who did not understand it. "
              f"probe_hints are 2-3 things a strong answer would contain. Write question and simple in {lang_name}.")

    async def ask(cs: list[dict]) -> dict:
        user = (f"Role: {title}\nInterview language: {lang_name}\nJob description:\n{jd[:2000] or '(none)'}\n"
                "Criteria:\n" + "\n".join(f"- criterion_id={c['id']} | {c['name']}: {c['description']}" for c in cs))
        try:
            data = await llm.json("plan", system, user, hint={"title": title, "criteria": cs, "duration_min": duration_min})
        except LLMError as e:
            log.warning("plan: the model failed (%s); unwritten topics use the template question", str(e)[:200])
            return {}
        got = {}
        for q in data.get("questions", []) if isinstance(data, dict) else []:
            if isinstance(q, dict) and _usable_question(str(q.get("question") or ""), language):
                cid = str(q.get("criterion_id") or "").replace("criterion_id=", "").strip()
                got.setdefault(cid, q)
        return got

    by_c = await ask(criteria)
    missing = [c for c in criteria if c["id"] not in by_c]
    if missing:                            # one more try, for just the criteria that came back unusable or not at all
        by_c |= await ask(missing)
    still = [c["name"] for c in criteria if c["id"] not in by_c]
    if still:
        log.warning("plan: no usable model question for %s; using the template wording", ", ".join(still))
    plan = []
    for c in criteria:
        q = by_c.get(c["id"]) or {}
        from .script import one_ask, tidy_question
        question = tidy_question(one_ask(str(q.get("question") or "").strip())) or _template(c, language)
        simple = str(q.get("simple") or "").strip()
        if not _usable_question(simple, language):
            simple = question
        budget = max(75.0, total * c["weight"] / wsum)
        plan.append({
            "id": "t" + uuid.uuid4().hex[:6], "criterion_id": c["id"], "question": question, "simple": simple[:300],
            "probe_hints": [h for h in (q.get("probe_hints") or []) if isinstance(h, str)][:3],
            "budget_s": round(budget), "min_s": round(budget * 0.45), "max_probes": 2 if c["must_have"] else 1,
            "source": "model" if q else "template",
        })
    return plan


def topic_order(plan: list[dict], criteria: list[dict]) -> list[str]:
    """Must-haves first, then by weight, so a time squeeze drops the least important topic, never a must-have."""
    cmap = {c["id"]: c for c in criteria}
    # An introduction, when there is one, always comes first: it is how the conversation starts.
    return [p["id"] for p in sorted(plan, key=lambda p: (not p.get("intro"), not cmap[p["criterion_id"]]["must_have"], -cmap[p["criterion_id"]]["weight"]))]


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


async def localize_plan(llm: LLM, plan: list[dict], criteria: list[dict], language: str) -> list[dict]:
    """The same plan in another language: same topics, ids, budgets and probe limits, so a candidate who chose Hindi
    is assessed on exactly what an English candidate is. Each question is checked; a bad one falls back to the template."""
    from .prompts import LANG_NAME
    from .script import one_ask, tidy_question
    cmap = {c["id"]: c for c in criteria}
    items = [{"id": p["id"], "question": p["question"]} for p in plan]
    system = (f"Translate interview questions into {LANG_NAME.get(language, language)} for a spoken interview. Keep the meaning, the difficulty "
              "and exactly one question each. Natural speech, not word for word. Return JSON {\"questions\": [{\"id\", \"question\"}]}.")
    try:
        r = await llm.json("plan", system, str(items), temperature=0.2, max_tokens=1600, hint={"questions": items}, timeout=90, attempts=2)
        got = {str(x.get("id")): str(x.get("question") or "").strip() for x in (r or {}).get("questions", []) if isinstance(x, dict)}
    except Exception:  # noqa: BLE001
        got = {}
    out = []
    for p in plan:
        q = one_ask(got.get(p["id"], ""))
        if language == "en-IN":
            q = tidy_question(q)
        if not _usable_question(q, language):
            q = _template(cmap.get(p["criterion_id"], {"name": "this"}), language)
        out.append({**p, "question": q, "simple": q, "source": "translated" if q == got.get(p["id"]) else "template"})
    return out
