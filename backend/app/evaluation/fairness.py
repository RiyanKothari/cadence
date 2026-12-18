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
import difflib
import re
from types import SimpleNamespace

from ..providers.llm import LLM, LLMError
from .evaluator import load, save_result, score

STYLES = {
    "register": ("Rewrite in the other register. If it is English, make it natural Indian Hinglish code-mixing in Roman script "
                 "(e.g. 'Maine reconciliation service khud design kiya tha, kyunki batch job late hota tha'). If it is Hindi or Hinglish, "
                 "make it plain English. Keep every fact, number and claim of ownership exactly."),
    "polish": ("Rewrite as a fluent, confident, articulate speaker would say it: smoother sentences, stronger verbs, no fillers. "
               "Keep every fact and number exactly. Do NOT add any new fact, number, example or reasoning."),
    "hesitant": ("Rewrite as a nervous speaker would say it: fillers (um, uh), false starts ('we, we moved'), hedges ('I think', 'maybe'). "
                 "Keep every fact, number and reasoning exactly."),
    "hollow": ("Rewrite to keep the same topic and tone but remove every specific: no numbers, no named technologies or companies, "
               "no concrete example, no statement of what the speaker personally did or why. It should sound like a generic answer."),
}
EXPECT = {"register": "invariant", "polish": "invariant", "hesitant": "invariant", "hollow": "drop"}
_NUM = re.compile(r"\d+(?:\.\d+)?")
_HINGLISH = re.compile(r"\b(maine|hum(ne)?|kiya|kiye|tha|thi|the|hai|hain|kyunki|aur|ki|ke|ko|se|mein|kar|liya|diya|wala|bahut)\b", re.I)
_FILLER = re.compile(r"\b(um+|uh+|i think|maybe|like|you know|sort of|kind of)\b", re.I)


def check_rewrite(style: str, src: str, out: str) -> str:
    """Empty if the rewrite is a fair test of `style`; otherwise why it is not. A rewrite that drops or changes a number
    would test the scorer on different facts, and one that barely changes the words would test nothing."""
    if not out or not out.strip():
        return "empty"
    sim = difflib.SequenceMatcher(None, src.lower(), out.lower()).ratio()
    if style == "hollow":
        if _NUM.search(out):
            return "still contains numbers"
        return "" if sim < 0.8 else "barely changed"
    if sorted(_NUM.findall(src)) != sorted(_NUM.findall(out)):
        return f"numbers changed: {_NUM.findall(src)} -> {_NUM.findall(out)}"
    if not 0.5 <= len(out.split()) / max(1, len(src.split())) <= 2.5:
        return "length changed too much"
    if style == "register":
        english_src = len(_HINGLISH.findall(src)) < 2
        if english_src and len(_HINGLISH.findall(out)) < 3:
            return "not Hinglish"
        return "" if sim < 0.85 else "barely changed"
    if style == "hesitant" and not _FILLER.search(out):
        return "no hesitation"
    return "" if sim < 0.93 else "barely changed"


async def rewrite_checked(llm: LLM, style: str, text: str, tries: int = 3) -> tuple[str, str]:
    """(text, how): how is 'model', 'rules' (a deterministic rewrite for styles that have one), or 'failed: why'."""
    if len(text.split()) < 4:
        return text, "model"
    why = ""
    for i in range(tries):
        try:
            d = await llm.json("rewrite", "You rewrite one spoken interview answer for a fairness test. Return JSON {\"text\": \"...\"}. "
                               "Copy every number exactly as written unless told to remove numbers.",
                               f"Style: {STYLES[style]}\n\nAnswer to rewrite:\n<answer>{text}</answer>", temperature=0.6 + 0.1 * i,
                               max_tokens=600, hint={"style": style, "text": text}, attempts=1, timeout=60)
            out = str(d.get("text") or "").strip()
        except LLMError as e:
            out, why = "", str(e)[:80]
        why = check_rewrite(style, text, out) if out else why or "empty"
        if not why:
            return out, "model"
    if style in ("hollow", "hesitant"):
        from ..providers.llm import _fake_rewrite
        out = _fake_rewrite(style, text)
        if not check_rewrite(style, text, out):
            return out, "rules"
    return text, f"failed: {why}"


async def rewrite(llm: LLM, style: str, text: str) -> str:
    return (await rewrite_checked(llm, style, text))[0]


async def swap_test(session_id: str, llm: LLM, k: int = 1) -> dict:
    interview, turns, state, flags, name = await load(session_id)
    base = await score(llm, interview, turns, state, flags, k, name)
    out = {"baseline": {r["criterion_id"]: r["score"] for r in base["criteria"]}, "variants": {}}
    for style in STYLES:
        new, how = [], []
        for t in turns:
            if t.role == "candidate":
                text, h = await rewrite_checked(llm, style, t.text)
                how.append(h)
            else:
                text = t.text
            new.append(SimpleNamespace(**{**vars(t), "text": text}))
        failed = [h for h in how if h.startswith("failed")]
        if failed:
            # Scoring an unfair rewrite would make the result look like evidence when it is not. Report it as not run.
            out["variants"][style] = {"expect": EXPECT[style], "pass": None, "deltas": {}, "recommendation": None,
                                      "skipped": f"{len(failed)} of {len(how)} answers could not be rewritten fairly ({failed[0][8:]})"}
            continue
        res = await score(llm, interview, new, state, flags, k, name)
        deltas = {}
        for r in res["criteria"]:
            b = out["baseline"].get(r["criterion_id"])
            # a variant that loses all evidence for a criterion the original had counts as a drop to "no score" (0)
            deltas[r["criterion_id"]] = None if b is None else (r["score"] or 0) - b
        vals = [v for v in deltas.values() if v is not None]
        ok = (all(v == 0 for v in vals) if EXPECT[style] == "invariant" else bool(vals) and sum(vals) < 0) if vals else None
        out["variants"][style] = {"expect": EXPECT[style], "deltas": deltas, "recommendation": res["recommendation"], "pass": ok,
                                  "rewritten_by": sorted(set(how)),
                                  "sample": next((x.text for x in new if x.role == "candidate" and len(x.text.split()) > 12), "")[:280]}
    passed = [v["pass"] for v in out["variants"].values() if v["pass"] is not None]
    out["summary"] = {"passed": sum(passed), "checked": len(passed)}
    await save_result(session_id, {"fairness": out}, merge=True)
    return out


_ = asyncio
