"""Practice interviews a candidate sets up for themself: their resume, their academics, the job they are applying for.

The interview is the same engine a hiring team uses: Maya opens with an introduction about the candidate, then moves
into the technical and job-based topics the job asks for, follow-ups and all. Afterwards the candidate sees what a
recruiter would see, plus two things only a practice run needs: which of their own talking points they actually made
(and whether with specifics), and how they spoke (pace, filler words, answer length, results stated).
"""
from __future__ import annotations

import re
import uuid

from .agent.plan import DEFAULT_ANCHORS, build_plan, normalize_criteria, suggest_criteria

FOCUS_HINT = {
    "technical": "Weight the criteria towards technical depth and problem solving for this job.",
    "behavioural": "Weight the criteria towards ownership, teamwork, communication and judgement.",
    "balanced": "Balance technical depth with ownership and communication.",
}

INTRO = {
    "en-IN": "To start, please introduce yourself: your background, what you've been working on recently, and what draws you to this {role} role.",
    "hi-IN": "शुरुआत में, अपना परिचय दीजिए: आपकी पढ़ाई और अनुभव, हाल में आप किस पर काम कर रहे हैं, और {role} की यह भूमिका आपको क्यों अच्छी लगती है।",
}
INTRO_WITH_STUDY = {
    "en-IN": "To start, please introduce yourself. You're studying {degree} at {institution}; walk me through your background and what draws you to this {role} role.",
    "hi-IN": "शुरुआत में, अपना परिचय दीजिए। आप {institution} में {degree} कर रहे हैं; अपनी पृष्ठभूमि बताइए, और {role} की यह भूमिका आपको क्यों अच्छी लगती है।",
}


def academics_text(a: dict) -> str:
    """The academics form as resume lines, so the resume reader quotes them like any other line."""
    a = {k: " ".join(str(v or "").split())[:300] for k, v in (a or {}).items()}
    lines = []
    if a.get("degree") or a.get("institution"):
        head = ", ".join(x for x in [a.get("degree"), a.get("institution")] if x)
        tail = " ".join(x for x in [f"({a['year']})" if a.get("year") else "", f"Score: {a['score']}" if a.get("score") else ""] if x)
        lines.append(f"{head} {tail}".strip())
    if a.get("coursework"):
        lines.append(f"Relevant coursework: {a['coursework']}")
    if a.get("achievements"):
        lines.append(f"Achievements: {a['achievements']}")
    return ("Education\n" + "\n".join(lines)) if lines else ""


def intro_question(role: str, lang: str, academics: dict | None) -> str:
    a = academics or {}
    lang = lang if lang in INTRO else "en-IN"
    if a.get("degree") and a.get("institution"):
        return INTRO_WITH_STUDY[lang].format(degree=a["degree"].strip()[:80], institution=a["institution"].strip()[:80], role=role)
    return INTRO[lang].format(role=role)


async def build_practice(llm, role: str, job_text: str, lang: str, minutes: int, focus: str, academics: dict | None) -> tuple[list, list]:
    """Criteria from the job, an introduction first, then one question per criterion."""
    hint = FOCUS_HINT.get(focus, FOCUS_HINT["balanced"])
    crit = await suggest_criteria(llm, role, f"{job_text}\n\n{hint}".strip())
    plan = await build_plan(llm, role, job_text, lang, max(5, minutes - 2), crit)
    return with_intro(crit, plan, role, lang, academics)


def with_intro(crit: list, plan: list, role: str, lang: str, academics: dict | None = None) -> tuple[list, list]:
    """Put a self-introduction first, as every real first round starts. Keeps an existing intro criterion if there is one."""
    intro_c = next((c for c in crit if c.get("intro")), None)
    if not intro_c:
        intro_c = normalize_criteria([{"name": "Self-introduction" if lang != "hi-IN" else "परिचय",
                                       "description": "A clear, relevant picture of their background and why this role.", "weight": 1}])[0]
        intro_c["anchors"] = {**DEFAULT_ANCHORS, **intro_c.get("anchors", {})}
        intro_c["intro"] = True
        crit = [intro_c, *crit]
    q = intro_question(role, lang, academics)
    intro = {"id": "t" + uuid.uuid4().hex[:6], "criterion_id": intro_c["id"], "question": q, "simple": q, "probe_hints": [],
             "budget_s": 100, "min_s": 45, "max_probes": 1, "source": "intro", "intro": True}
    return crit, [intro, *[p for p in plan if not p.get("intro")]]


# --- after the interview ------------------------------------------------------------------------------------------
_STOP = {"and", "the", "for", "with", "from", "that", "this", "using", "used", "app", "service", "system", "project", "based",
         "team", "data", "web", "tool", "platform", "built", "designed", "made", "work", "worked"}
FILLERS_EN = re.compile(r"\b(um+|uh+|erm+|hmm+|you know|i mean|basically|actually|sort of|kind of|like,)", re.I)
FILLERS_HI = re.compile(r"(मतलब|यानी|हम्म+|उम्म+|अं+\b)")
RESULT = re.compile(r"\d|percent|%|\b(reduced|increased|cut|saved|grew|improved|faster|slower|fell|rose|doubled|halved)\b|कम हु|बढ़|प्रतिशत", re.I)
OWN = re.compile(r"\b(i|i'd|i've|i'm|my|myself)\b|मैंने|मेरा|मेरी|मैं", re.I)
TEAM = re.compile(r"\b(we|our|us|the team)\b|हमने|हमारा|हमारी|टीम", re.I)


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+#.]{3,}|[\u0900-\u097F]{2,}", (s or "").lower()) if w.strip(".") not in _STOP}


def _sentence_with(text: str, keys: set[str]) -> str:
    for sent in re.split(r"(?<=[.!?।])\s+", text):
        if _words(sent) & keys:
            return sent.strip()[:220]
    return ""


def talking_points(profile: dict, academics: dict | None, job_text: str, answers: list[str]) -> list[dict]:
    """Each thing the candidate's own resume gives them to talk about, and whether they said it, with specifics."""
    said = " ".join(answers)
    said_w = _words(said)
    job_w = _words(job_text)
    points = []
    for p in (profile or {}).get("projects", [])[:6]:
        keys = _words(p.get("name", "")) or _words(" ".join(p.get("tech", [])[:2]))
        if not keys:
            continue
        points.append({"kind": "project", "label": p.get("name", "")[:60], "keys": keys, "resume_line": p.get("quote", "")[:200],
                       "has_metric": bool(p.get("metrics"))})
    skills = [sk for sk in (profile or {}).get("skills", [])[:12] if _words(sk)]
    job_skills = [sk for sk in skills if _words(sk) & job_w]
    for sk in (job_skills if job_w else skills[:5]):      # the skills the job asks for, not every keyword on the resume
        keys = _words(sk)
        if keys:
            points.append({"kind": "skill", "label": sk[:40], "keys": keys, "resume_line": "", "has_metric": False})
    a = academics or {}
    if a.get("achievements"):
        points.append({"kind": "achievement", "label": a["achievements"][:60], "keys": _words(a["achievements"]) - _words("won first prize award"),
                       "resume_line": "", "has_metric": False})
    out = []
    for p in points:
        if not p["keys"]:
            continue
        hit = bool(p["keys"] & said_w)
        quote = _sentence_with(said, p["keys"]) if hit else ""
        answer = next((x for x in answers if _words(x) & p["keys"]), "")
        out.append({"kind": p["kind"], "label": p["label"], "mentioned": hit, "quote": quote,
                    "with_specifics": bool(hit and RESULT.search(answer)), "job_relevant": bool(p["keys"] & job_w),
                    "resume_had_numbers": p["has_metric"], "resume_line": p["resume_line"]})
    return out


def delivery(turns: list, lang: str) -> dict:
    """How the candidate spoke: pace, filler words, length, results stated, 'I' versus 'we'. Habits, not scores."""
    ans = [t for t in turns if t.role == "candidate" and (t.text or "").strip() and not (t.assessment or {}).get("backchannel")]
    words = sum(len(t.text.split()) for t in ans)
    secs = sum(float(t.duration_s or 0) for t in ans)
    filler_rx = FILLERS_HI if lang == "hi-IN" else FILLERS_EN
    fillers: dict[str, int] = {}
    for t in ans:
        for m in filler_rx.findall(t.text):
            k = (m if isinstance(m, str) else m[0]).lower().strip(",")
            fillers[k] = fillers.get(k, 0) + 1
    n_fill = sum(fillers.values())
    lengths = [len(t.text.split()) for t in ans]
    own = sum(len(OWN.findall(t.text)) for t in ans)
    team = sum(len(TEAM.findall(t.text)) for t in ans)
    return {
        "answers": len(ans), "words": words,
        "words_per_min": round(words / (secs / 60)) if secs > 5 else None,
        "fillers_per_100_words": round(100 * n_fill / words, 1) if words else 0, "top_fillers": sorted(fillers.items(), key=lambda x: -x[1])[:4],
        "avg_answer_words": round(words / len(ans)) if ans else 0, "longest_answer_words": max(lengths) if lengths else 0,
        "answers_with_a_result": sum(1 for t in ans if RESULT.search(t.text)), "i_vs_we": [own, team],
    }


def tips(d: dict, points: list[dict], lang: str) -> list[str]:
    """Plain next steps from the measurements above. Each says what to change, not just a number."""
    out = []
    wpm = d.get("words_per_min")
    if wpm and wpm > 175:
        out.append(f"You spoke at about {wpm} words a minute. Slow down a little; around 130 to 160 is easier to follow.")
    elif wpm and wpm < 100:
        out.append(f"You spoke at about {wpm} words a minute. Pauses are fine, but try to keep each answer moving.")
    if d.get("fillers_per_100_words", 0) > 4:
        top = ", ".join(f"'{w}'" for w, _ in d.get("top_fillers", [])[:2])
        out.append(f"About {d['fillers_per_100_words']} filler words per 100 ({top}). A short silent pause works better than a filler.")
    if d.get("answers") and d.get("answers_with_a_result", 0) * 2 < d["answers"]:
        out.append("Fewer than half your answers ended with a result. Close each story with what changed: a number, a date, or who it helped.")
    if d.get("avg_answer_words", 0) > 220:
        out.append("Your answers were long. Lead with the point in one sentence, then give the detail.")
    own, team = d.get("i_vs_we", [0, 0])
    if team > own * 1.5 and team > 4:
        out.append("You said 'we' far more than 'I'. Interviewers need to hear what you did yourself.")
    missed = [p for p in points if not p["mentioned"] and p["kind"] == "project"]
    if missed:
        m = missed[0]
        out.append(f"You never mentioned {m['label']} from your resume{', and the job asks for it' if m['job_relevant'] else ''}. "
                   "Have one story about it ready, and bring it up yourself.")
    vague = [p for p in points if p["mentioned"] and not p["with_specifics"] and p["resume_had_numbers"]]
    if vague:
        out.append(f"Your resume gives numbers for {vague[0]['label']}, but you didn't say them aloud. Use them.")
    job_gaps = [p for p in points if p["job_relevant"] and not p["mentioned"] and not (missed and p["label"] == missed[0]["label"])]
    if job_gaps:
        out.append(f"The job mentions {job_gaps[0]['label']}, which is on your resume, and it never came up. Bring it up yourself.")
    return out[:6]
