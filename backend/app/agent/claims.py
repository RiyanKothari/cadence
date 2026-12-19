"""The claim graph: specific facts a candidate states, kept across the whole interview.

Two uses:
  * contradiction probing: the same fact about the same project stated two different ways ("a team of four" /
    "I did it alone") is asked about, neutrally, once. Exaggeration and rehearsed answers rarely survive this.
  * read-back: one key number per topic is read back to the candidate ("so p95 went from 900 to 120 ms?").
    A confirmed claim is evidence the candidate stands behind, not a speech-to-text guess.
Extraction is done by the model (inside the same call that assesses the answer, so no extra latency);
deciding what conflicts is done here, in code.
"""
from __future__ import annotations

import re

KEYS = {"team_size", "my_role", "ownership", "duration", "scale", "latency", "cost", "outcome_metric", "tech", "years_experience", "count"}
READBACK = {"latency", "cost", "outcome_metric", "scale"}   # results worth confirming; team size is checked by contradiction instead
NUMERIC = {"team_size", "duration", "scale", "latency", "cost", "outcome_metric", "years_experience", "count"}
_NUM = re.compile(r"\d+(?:\.\d+)?")
WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
           "twelve": 12, "fifteen": 15, "twenty": 20, "fifty": 50, "hundred": 100, "alone": 1, "solo": 1, "myself": 1}


def number_of(v: str) -> float | None:
    m = _NUM.search(v.replace(",", ""))
    if m:
        return float(m.group())
    for w, n in WORDNUM.items():
        if re.search(rf"\b{w}\b", v.lower()):
            return float(n)
    return None


def _norm_project(p: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", (p or "").lower()).strip()


def _said(c: dict, source: str) -> bool:
    """A claim counts only if the candidate said it: its quote is in their words, and so is every number in that quote.
    (A model once 'heard' 120 ms in an answer that had no such number, copied from an example in its own prompt.)
    The value may be normalised ("two thousand" -> "2000"), so only the verbatim quote's numbers are checked."""
    from ..evaluation.evidence import quote_support
    quote, val = str(c.get("quote") or ""), str(c.get("value") or "")
    spoken = source.lower().replace(",", "")
    present = lambda n: bool(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", spoken))
    if quote:
        return quote_support(quote, source) >= 0.8 and all(present(n) for n in _NUM.findall(quote.replace(",", "")))
    return all(present(n) for n in _NUM.findall(val.replace(",", "")))


def _whole(q: str, source: str | None) -> str:
    from .script import whole_words
    return whole_words(q, source) if source else q


def clean(raw: list, turn_id: str, seq: int, topic_id: str, source: str | None = None) -> list[dict]:
    out = []
    for c in raw or []:
        if not isinstance(c, dict):
            continue
        key = str(c.get("key", "")).strip().lower()
        val = str(c.get("value", "")).strip()
        if key not in KEYS or not val:
            continue
        if source is not None and not _said(c, source):
            continue
        out.append({"key": key, "value": val[:120], "project": str(c.get("project", ""))[:80], "quote": _whole(str(c.get("quote", "")), source)[:240],
                    "turn_id": turn_id, "seq": seq, "topic_id": topic_id, "confirmed": None})
    return out[:6]


GENERIC = {"team", "engineers", "engineer", "people", "members", "member", "developers", "managed", "managing", "built", "with", "that",
           "this", "from", "into", "were", "was", "worked", "work", "project", "about", "alone", "myself", "whole", "everything", "nobody", "else"}


def _work_words(c: dict) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9+#]{3,}", f"{c.get('project', '')} {c.get('quote', '')}".lower()) if w not in GENERIC}


def same_work(resume_claim: dict, spoken: dict) -> bool:
    """A resume line and an answer are compared only if they are visibly about the same piece of work."""
    return bool(_work_words(resume_claim) & _work_words(spoken))


_WN = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|fifty|hundred)"
_TEAM = re.compile(rf"\b(?:team of {_WN}|{_WN}[- ](?:member|person|people|engineers?|developers?)\b|(?:managing|managed|leading|led) {_WN} (?:engineers|people|developers))", re.I)
_SOLO = re.compile(r"\b(?:(?:all |completely |entirely )?(?:alone|by myself|on my own|single[- ]handedly)|nobody else|no one else|just me)\b", re.I)


def rule_claims(text: str) -> list[dict]:
    """Team size and working alone, read from the words themselves. Contradicting these is the commonest way an
    inflated story gives itself away, so it does not depend on the model noticing."""
    out = []
    for sent in re.split(r"(?<=[.!?])\s+|\s+(?=to be honest|honestly|actually)\b", text):
        def around(m):   # the words around the match, so the quote is checkable against what was said
            w0 = sent[:m.start()].split()[-5:]
            w1 = sent[m.end():].split()[:5]
            return " ".join(w0 + [m.group(0)] + w1)[:200]
        m = _TEAM.search(sent)
        if m:
            n = next(g for g in m.groups() if g)
            out.append({"key": "team_size", "value": f"{n} people", "project": "", "quote": around(m)})
        m = _SOLO.search(sent)
        if m:
            out.append({"key": "team_size", "value": "alone", "project": "", "quote": around(m)})
    return out[:3]


def conflicts(a: dict, b: dict) -> bool:
    if a["key"] != b["key"]:
        return False
    if (a.get("source") == "resume") != (b.get("source") == "resume"):
        r, o = (a, b) if a.get("source") == "resume" else (b, a)
        if not same_work(r, o):
            return False                   # the candidate is talking about different work than that resume line
    pa, pb = _norm_project(a["project"]), _norm_project(b["project"])
    if pa and pb and pa != pb and not (pa in pb or pb in pa):
        return False                       # different projects may differ legitimately
    if a["key"] in NUMERIC:
        if _RANGE.search(a["value"]) or _RANGE.search(b["value"]):
            return False                   # "six hours to twelve minutes" is a before and an after, not one number
        if a["key"] in UNIT_KEYS and _unit(a["value"]) != _unit(b["value"]):
            return False                   # hours against milliseconds is not a conflict, it is two different things
        x, y = number_of(a["value"]), number_of(b["value"])
        if x is None or y is None or min(x, y) <= 0:
            return False
        return max(x, y) / min(x, y) >= 1.5
    if a["key"] in ("ownership", "my_role"):
        solo = lambda v: bool(re.search(r"\b(me|myself|alone|solo|i (did|built|led|owned))\b", v.lower()))
        team = lambda v: bool(re.search(r"\b(team|we|others|together|colleague|helped)\b", v.lower()))
        return (solo(a["value"]) and team(b["value"]) and not solo(b["value"])) or (solo(b["value"]) and team(a["value"]) and not solo(a["value"]))
    return False


_RANGE = re.compile(r"\b(from|to|->|→|down to|up to|until|between)\b|\d\s*-\s*\d", re.I)
_UNITS = {"time": r"\b(ms|milli\w*|sec\w*|s|min\w*|hours?|hrs?|days?|weeks?|months?|years?)\b", "money": r"(₹|\$|rs\.?|rupees?|lakhs?|crores?|dollars?|k\b)",
          "pct": r"(%|percent)", "people": r"\b(people|engineers?|members?|developers?|persons?)\b", "rate": r"\b(rps|qps|requests?|per second|/s)\b"}


UNIT_KEYS = {"latency", "duration", "cost", "scale", "outcome_metric"}
_TIME = [("ms", r"\b(ms|millisec\w*)\b"), ("s", r"\b(s|secs?|seconds?)\b"), ("min", r"\b(mins?|minutes?)\b"), ("h", r"\b(h|hrs?|hours?)\b"),
         ("d", r"\b(days?)\b"), ("w", r"\b(weeks?)\b"), ("mo", r"\b(months?)\b"), ("y", r"\b(years?|yrs?)\b")]


def _unit(v: str) -> str:
    """The unit a value is stated in. Times keep their scale: 3 hours and 120 ms are almost always different things
    (a batch job and a request), so they are never compared."""
    low = v.lower()
    for name, pat in _TIME:
        if re.search(pat, low):
            return "time:" + name
    for name, pat in _UNITS.items():
        if name != "time" and re.search(pat, low):
            return name
    return ""


def _sig(c: dict) -> tuple:
    return (c["key"], _norm_project(c.get("project", ""))[:20], str(number_of(c["value"])), c["value"].lower()[:30])


def find_new_contradiction(st: dict, new: list[dict]) -> dict | None:
    probed = {(c["a"], c["b"]) for c in st.get("contradictions", [])}
    # The same disagreement is raised once, however often the claims behind it are repeated, and each kind of fact once.
    seen = {(_sig(c["earlier"]), _sig(c["now"])) for c in st.get("contradictions", []) if "earlier" in c}
    per_key = {}
    for c in st.get("contradictions", []):
        per_key[c.get("key")] = per_key.get(c.get("key"), 0) + 1
    old = st.get("claims", [])
    for nb in new:
        for i, oa in enumerate(old):
            if oa["turn_id"] == nb["turn_id"]:
                continue
            if conflicts(oa, nb):
                key = (i, len(old) + new.index(nb))
                if (_sig(oa), _sig(nb)) in seen or per_key.get(nb["key"], 0) >= 1:
                    continue
                if key not in probed:
                    return {"a": key[0], "b": key[1], "key": nb["key"], "earlier": oa, "now": nb, "resolved_by": None, "probed": False}
    return None


def readback_candidate(new: list[dict], st: dict, topic_id: str) -> dict | None:
    if topic_id in st.get("readback_topics", []):
        return None
    for c in new:
        if c["key"] in READBACK and number_of(c["value"]) is not None and c["quote"]:
            return c
    return None


YES = re.compile(r"^\W*(yes|yeah|yep|yup|correct|right|exactly|that'?s (right|correct)|haan|ha|ji|bilkul|sahi|absolutely|true|mm-?hm|affirmative)\b", re.I)
NO = re.compile(r"\b(no|nope|not quite|actually|sorry|wrong|nahi|incorrect)\b", re.I)


def readback_reply(text: str) -> str:
    """confirmed | corrected | unclear"""
    if NO.search(text):
        return "corrected"
    if YES.search(text):
        return "confirmed"
    return "corrected" if _NUM.search(text) else "unclear"
