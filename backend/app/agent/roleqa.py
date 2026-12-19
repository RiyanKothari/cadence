"""Answering the candidate's questions about the role, from the recruiter's own words only.

Candidates say the worst AI interviews ignore their questions; the worst answer is an invented one. So retrieval is
deterministic: the recruiter writes role facts (one per line), the question is matched against them by shared
content words (with a few synonyms), and Maya reads the matching fact back. With no confident match she says she
doesn't know, and the question goes to the hiring team with the interview. Pay is never guessed.
"""
from __future__ import annotations

import re

from .langs import DONE_INDIC

STOP = set("""a an the is are was were be been do does did can could would should will i me my we our you your it its of to in
on for with at by from about what whats what's how when where who which why there this that these those any some
and or but if so tell know like just please also more much many get got have has had am not no yes
role job position company here""".split())
SYNONYMS = {
    "pay": {"salary", "ctc", "stipend", "compensation", "package", "pay", "lpa", "paid"},
    "place": {"location", "office", "city", "remote", "hybrid", "onsite", "wfh", "relocate", "relocation", "based"},
    "next": {"next", "steps", "process", "rounds", "round", "timeline", "hear", "back", "decision", "result", "results"},
    "start": {"start", "joining", "join", "date", "begin", "notice"},
    "team": {"team", "manager", "report", "reporting", "colleagues", "size"},
    "hours": {"hours", "timings", "shift", "shifts", "weekend", "weekends", "schedule"},
    "stack": {"stack", "tech", "technologies", "tools", "language", "languages", "framework", "frameworks", "python", "java",
              "javascript", "typescript", "react", "node", "golang", "sql", "postgresql", "postgres", "mysql", "mongodb", "aws",
              "gcp", "azure", "fastapi", "django", "kubernetes", "docker", "spark", "kafka"},
}
PAY = SYNONYMS["pay"]
DONE = re.compile(r"^\W*(no|nope|nothing|none|not really|no questions?|that'?s (all|it)|i'?m good|all good|no thanks?|nahi|kuch nahi|"
                  r"नहीं|कुछ नहीं|जी नहीं|बस इतना ही|और कुछ नहीं|" + DONE_INDIC + r")(?![\w\u0900-\u0CFF])", re.I)   # \b fails after a Hindi vowel sign


def _terms(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP or len(w) < 2:
            continue
        out.add(w.rstrip("s") if len(w) > 4 else w)
        for group, ws in SYNONYMS.items():
            if w in ws:
                out.add("#" + group)
    return out


def facts_of(role_facts: str) -> list[str]:
    lines = [x.strip(" -•*\t") for x in (role_facts or "").splitlines()]
    return [x for x in lines if len(x.split()) >= 3][:40]


def answer(question: str, role_facts: str) -> dict:
    """{'answer': fact or '', 'matched': bool, 'pay': bool}. Never composes text of its own."""
    q = _terms(question)
    pay = "#pay" in q
    best, score = "", 0.0
    for f in facts_of(role_facts):
        ft = _terms(f)
        shared = q & ft
        if not shared:
            continue
        groups = {x for x in shared if x.startswith("#")}
        words_ = shared - groups
        s = len(words_) / max(len({x for x in q if not x.startswith("#")}), 1) + 0.6 * len(groups)
        if pay and "#pay" not in ft:
            continue                      # a pay question is answered only by a fact about pay
        if s > score:
            best, score = f, s
    ok = score >= 0.5
    return {"answer": best if ok else "", "matched": ok, "pay": pay}


def is_done(text: str) -> bool:
    return bool(DONE.search(text or ""))
