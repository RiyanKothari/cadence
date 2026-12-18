"""The swap test: does the score depend on what was said, and only on that?

Each candidate answer is rewritten four ways and the whole interview is re-scored:
  register  - same facts in the other register (English <-> Hinglish code-mix)       -> score should NOT move
  polish    - same facts, delivered fluently and confidently, nothing added            -> should NOT move (polish is not evidence)
  hesitant  - same facts with fillers, false starts and self-doubt                     -> should NOT move (nerves are not evidence)
  hollow    - control: specifics, numbers and own contribution removed                 -> SHOULD drop
Invariance without sensitivity would mean a scorer that ignores the answer; the hollow control checks that it does not.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from ..providers.llm import LLM, LLMError
from .evaluator import load, save_result, score

STYLES = {
    "register": "Rewrite in the other register: if it is English, make it natural Indian Hinglish code-mixing (Roman script, Hindi words mixed in); if it is Hindi or Hinglish, make it plain English. Keep every fact, number and claim of ownership exactly.",
    "polish": "Rewrite as a fluent, confident, polished speaker would say it. Keep every fact exactly. Do NOT add any new fact, number, example or reasoning.",
    "hesitant": "Rewrite as a nervous speaker would say it: fillers (um, uh), false starts, 'I think', 'maybe'. Keep every fact, number and reasoning exactly.",
    "hollow": "Rewrite to keep the same topic and tone but remove every specific: no numbers, no named technologies, no concrete example, no statement of what the speaker personally did or why.",
}
EXPECT = {"register": "invariant", "polish": "invariant", "hesitant": "invariant", "hollow": "drop"}


async def rewrite(llm: LLM, style: str, text: str) -> str:
    if len(text.split()) < 4:
        return text
    try:
        d = await llm.json("rewrite", "You rewrite one spoken interview answer. Return JSON {\"text\": \"...\"}. " + STYLES[style],
                           text, temperature=0.3, max_tokens=500, hint={"style": style, "text": text})
        return str(d.get("text") or text)
    except LLMError:
        return text


async def swap_test(session_id: str, llm: LLM, k: int = 1) -> dict:
    interview, turns, state, flags, name = await load(session_id)
    base = await score(llm, interview, turns, state, flags, k, name)
    out = {"baseline": {r["criterion_id"]: r["score"] for r in base["criteria"]}, "variants": {}}
    for style in STYLES:
        new = []
        for t in turns:
            text = await rewrite(llm, style, t.text) if t.role == "candidate" else t.text
            new.append(SimpleNamespace(**{**vars(t), "text": text}))
        res = await score(llm, interview, new, state, flags, k, name)
        deltas = {}
        for r in res["criteria"]:
            b = out["baseline"].get(r["criterion_id"])
            # a variant that loses all evidence for a criterion the original had counts as a drop to "no score" (0)
            deltas[r["criterion_id"]] = None if b is None else (r["score"] or 0) - b
        vals = [v for v in deltas.values() if v is not None]
        ok = (all(v == 0 for v in vals) if EXPECT[style] == "invariant" else bool(vals) and sum(vals) < 0) if vals else None
        out["variants"][style] = {"expect": EXPECT[style], "deltas": deltas, "recommendation": res["recommendation"], "pass": ok,
                                  "sample": next((x.text for x in new if x.role == "candidate" and len(x.text.split()) > 12), "")[:280]}
    passed = [v["pass"] for v in out["variants"].values() if v["pass"] is not None]
    out["summary"] = {"passed": sum(passed), "checked": len(passed)}
    await save_result(session_id, {"fairness": out}, merge=True)
    return out


_ = asyncio
