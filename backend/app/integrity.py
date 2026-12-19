"""Integrity signals: things a careful human interviewer would notice, written down for a person to look at.

None of these changes a score or the recommendation. Each is a note with its evidence and an innocent explanation,
because every one of them has one (a nervous candidate who prepared; a notification that pulled the tab away).
The candidate is told in the consent text that these notes are taken.

Signals:
  tab_away       the interview tab was hidden or lost focus, when and for how long (reported by the browser)
  read_aloud     a long, polished answer that began almost the instant the question ended
  scripted_style phrasing typical of generated text ("delve", "furthermore", "firstly ... secondly ... thirdly")
  depth_drop     a strong first answer that could not be followed into detail
  own_words      Maya's live check: asked to restate a read-sounding answer in their own words, and how that went
  inconsistency  a fact that changed during the interview, or disagreed with the resume
  instruction    the candidate tried to instruct the interviewer
"""
from __future__ import annotations

import re

FILLER = re.compile(r"\b(um+|uh+|erm+|hmm+|you know|i mean)\b|मतलब|यानी|हम्म|उम्म", re.I)   # hesitation sounds, not ordinary words like "so"
GENERATED = re.compile(r"\b(delve|leverag\w+|furthermore|moreover|in conclusion|it is (important|worth) (to note|noting)|multifaceted|"
                       r"robust and scalable|seamless(ly)?|holistic|paradigm|synerg\w+|in today's fast-paced|a testament to|"
                       r"plays a (crucial|pivotal|vital) role|navigat\w+ the complexit\w+|tapestry)\b", re.I)
ENUM = re.compile(r"\b(firstly|secondly|thirdly|lastly|first of all|to summari[sz]e)\b", re.I)

READ_LEAD_S = 1.0          # an answer starting within a second of a hard question
READ_MIN_WORDS = 70        # and running this long


def looks_read(text: str, lead_s: float | None) -> bool:
    w = len((text or "").split())
    return lead_s is not None and lead_s < READ_LEAD_S and w >= READ_MIN_WORDS and len(FILLER.findall(text)) == 0


def _mmss(s: float | None) -> str:
    s = max(0, int(s or 0))
    return f"{s // 60}:{s % 60:02d}"


def analyze(turns: list, state: dict, flags: list[str]) -> list[dict]:
    out: list[dict] = []
    meta = state.get("answer_meta", {}) or {}
    cand = [t for t in turns if t.role == "candidate" and (t.text or "").strip()]

    ev = state.get("integrity_events", []) or []
    away = [e for e in ev if e.get("kind") == "tab_away"]
    if away:
        total = sum(e.get("ms", 0) for e in away) / 1000
        long_ = [e for e in away if e.get("ms", 0) >= 8000]
        out.append({"kind": "tab_away", "level": "notice" if long_ else "info", "at_s": away[0].get("at_s"),
                    "text": f"The interview tab was left {len(away)} time(s), {total:.0f} s in all"
                            + (f"; the longest was {max(e.get('ms', 0) for e in away) / 1000:.0f} s at {_mmss(long_[0].get('at_s'))}." if long_ else "."),
                    "innocent": "A notification, a second screen, or checking the time all look the same."})

    for t in cand:
        m = meta.get(t.id, {})
        if looks_read(t.text, m.get("lead_s")):
            out.append({"kind": "read_aloud", "level": "notice", "at_s": t.started_s, "turn_id": t.id,
                        "text": f"At {_mmss(t.started_s)} a {len(t.text.split())}-word answer began {m['lead_s']:.1f} s after the question, with no pause words.",
                        "innocent": "Some candidates prepare this exact story; a prepared answer is not a dishonest one."})

    styled = [(t, len(GENERATED.findall(t.text)) + (1 if len(ENUM.findall(t.text)) >= 2 else 0)) for t in cand]
    styled = [(t, n) for t, n in styled if n >= 2]
    if styled:
        t, n = max(styled, key=lambda x: x[1])
        hits = sorted({m.group(0).lower() for m in GENERATED.finditer(t.text)} | {m.group(0).lower() for m in ENUM.finditer(t.text)})
        out.append({"kind": "scripted_style", "level": "info", "at_s": t.started_s, "turn_id": t.id,
                    "text": f"{len(styled)} answer(s) use phrasing typical of generated text, e.g. at {_mmss(t.started_s)}: {', '.join(hits[:4])}.",
                    "innocent": "People who write a lot, or learned English from formal text, talk like this too."})

    by_topic: dict[str, list] = {}
    for t in cand:
        q = (t.assessment or {}).get("quality")
        if isinstance(q, (int, float)) and getattr(t, "topic_id", ""):
            by_topic.setdefault(t.topic_id, []).append((t, q))
    for tid, rows in by_topic.items():
        if len(rows) >= 2 and rows[0][1] >= 3 and max(q for _, q in rows[1:]) <= 1:
            t = rows[0][0]
            out.append({"kind": "depth_drop", "level": "notice", "at_s": t.started_s, "turn_id": t.id,
                        "text": f"A strong answer at {_mmss(t.started_s)} could not be followed into detail: the follow-up answers on that topic stayed general.",
                        "innocent": "Nerves on a follow-up are common; the first answer may still be their own."})

    v = state.get("own_words")
    if v:
        res = v.get("result")
        out.append({"kind": "own_words", "level": "notice" if res == "weak" else "info", "at_s": v.get("at_s"),
                    "text": f"Maya asked for the answer at {_mmss(v.get('at_s'))} in the candidate's own words. "
                            + ({"weak": "The restatement stayed general.", "ok": "They restated it clearly, with the same specifics."}.get(res, "They did not answer it.")),
                    "innocent": "Being asked to repeat yourself can throw anyone."})

    n_contra = len(state.get("contradictions", []) or [])
    if n_contra:
        out.append({"kind": "inconsistency", "level": "notice", "at_s": None,
                    "text": f"{n_contra} fact(s) changed during the interview or disagreed with the resume; each was asked about once, neutrally. See the claim map.",
                    "innocent": "Rounding, a different project, or the wider team are the usual reasons."})
    if "manipulation_attempt" in (flags or []):
        out.append({"kind": "instruction", "level": "notice", "at_s": None,
                    "text": "The candidate tried to instruct the interviewer (for example, to give a high score). Maya ignored it; no score was affected.",
                    "innocent": "Sometimes a joke, or a test of the system."})
    return out
