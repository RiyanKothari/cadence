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

    out += proctor_notes(state)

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


# How each proctoring event reads to a reviewer: a label, how to describe the total, when it deserves attention
# (rather than just being listed), and the innocent reading that always goes with it.
PROCTOR = {
    "tab_away": ("left the tab", "The interview tab was left {n} time(s), {total} in all", 8000,
                 "A notification, a second screen, or checking the time all look the same."),
    "looking_down": ("looked down", "Looked down for longer than a glance {n} time(s), {total} in all", 6000,
                     "People look down to think, or at a keyboard or notes they were allowed."),
    "looking_away": ("looked away", "Looked away from the screen {n} time(s), {total} in all", 8000,
                     "Looking away while thinking is normal; so is a camera placed to one side."),
    "face_missing": ("out of view", "Their face was out of view {n} time(s), {total} in all", 5000,
                     "Leaning back, poor light, or adjusting the camera."),
    "multiple_faces": ("another face", "Another face was in view {n} time(s), {total} in all", 1,
                       "Someone walking past in a shared home or a picture on the wall."),
    "multiple_people": ("another person", "Another person was detected in the room {n} time(s)", 1,
                        "Someone passing behind them in a shared space."),
    "phone_seen": ("phone in view", "A phone was detected in view {n} time(s)", 1,
                   "A phone lying on the desk, or picked up to silence it."),
    "screen_in_view": ("screen in view", "Another screen or laptop was detected in view {n} time(s)", 1,
                       "A second monitor that is switched off or shows nothing relevant."),
    "virtual_camera": ("virtual camera", "The camera was a virtual camera ({detail}), which can show a recorded or edited video", 1,
                       "Some people route their webcam through such software for lighting or effects."),
    "camera_off": ("camera stopped", "The camera stopped during the interview {n} time(s)", 1,
                   "A camera disconnecting or another app taking it."),
    "camera_checks_unavailable": ("checks unavailable", "The camera checks could not run in this browser", 10**9,
                                  "Older browsers and some networks block them; nothing is implied."),
    "multiple_screens": ("two displays", "More than one display was connected", 1,
                         "Many people work with a second monitor."),
    "split_screen": ("window shrunk", "The interview window was made narrow, leaving room for another window, {n} time(s), {total} in all", 1,
                     "A small laptop screen or a habit of tiling windows."),
    "fullscreen_exit": ("left full screen", "Left full screen {n} time(s), {total} in all", 5000,
                        "A notification or pressing Escape by habit."),
    "typing": ("typing", "Sustained typing during a spoken interview {n} time(s)", 1,
               "Taking their own notes."),
    "paste": ("pasted", "Something was pasted {n} time(s) during the interview", 1, "An accidental shortcut."),
    "copy": ("copied", "Something was copied {n} time(s) during the interview", 1, "An accidental shortcut."),
}


def _dur(ms: float) -> str:
    s = round(ms / 1000)
    return f"{s} s" if s < 90 else f"{s // 60} min {s % 60} s"


def proctor_notes(state: dict) -> list[dict]:
    """One note per kind of event, with how many, how long and the first time; a notice only past its threshold."""
    ev = state.get("integrity_events", []) or []
    out = []
    for kind, (label, text, threshold, innocent) in PROCTOR.items():
        rows = [e for e in ev if e.get("kind") == kind]
        if not rows:
            continue
        total = sum(e.get("ms", 0) for e in rows)
        longest = max(e.get("ms", 0) for e in rows)
        weight = longest if threshold > 1 and any(e.get("ms") for e in rows) else len(rows)
        out.append({"kind": kind, "label": label, "level": "notice" if weight >= threshold else "info", "at_s": rows[0].get("at_s"),
                    "count": len(rows), "total_ms": total,
                    "text": text.format(n=len(rows), total=_dur(total), detail=rows[0].get("detail") or "unknown")
                            + (f"; the longest was {_dur(longest)}, first at {_mmss(rows[0].get('at_s'))}." if total else f", first at {_mmss(rows[0].get('at_s'))}."),
                    "innocent": innocent})
    stats = state.get("camera_stats")
    if stats and stats.get("face_pct", 100) < 85:
        out.append({"kind": "attention", "label": "attention", "level": "notice" if stats["face_pct"] < 70 else "info", "at_s": None,
                    "text": f"Their face was in view {stats['face_pct']}% of the time, and facing the screen {stats.get('attention_pct', 0)}% of that.",
                    "innocent": "A low or side-placed camera, or moving around while talking."})
    return out


def timeline(state: dict) -> dict:
    """Every proctoring event in time order, for the reviewer's strip, plus the overall camera figures."""
    ev = sorted((e for e in state.get("integrity_events", []) or [] if e.get("kind") in PROCTOR),
                key=lambda e: e.get("at_s") or 0)
    return {"events": [{"kind": e["kind"], "label": PROCTOR[e["kind"]][0], "at_s": e.get("at_s"), "ms": e.get("ms", 0)} for e in ev],
            "camera": state.get("camera_stats")}
