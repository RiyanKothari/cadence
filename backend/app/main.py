from __future__ import annotations

import asyncio
import re
import contextlib
import datetime as dt
import secrets
from contextlib import asynccontextmanager

from fastapi import Request, Depends, FastAPI, File, Form, Header, HTTPException, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from . import integrity, db, models, portal
from .agent.plan import build_plan, normalize_criteria, suggest_criteria
from .config import get_settings
from .deps import get_deps
from .evaluation.evaluator import explain, recommend
from . import resume as rz
from .evaluation.fairness import swap_test
from .jobs import kick_evaluation, sweeper, warm_fillers
from .providers.audio import pcm_to_wav
from .quality import pct, session_quality, summarize
from .voice.runtime import LiveSession

CONSENT_VERSION = "2026-12-d"
TAB_LINE = "To keep things fair for everyone, we note if this tab is left during the interview and if an answer sounds read out. These notes go to a person; they never change a score."
CONSENT_TEXT = [
    "You are about to speak with Maya, an AI interviewer. You are not speaking with a person.",
    "Your voice will be recorded and turned into text. Both are used only to evaluate you for this role.",
    "If you added a resume, it is used only to choose which of your projects the questions are about. Your scores come from what you say, not from the resume.",
    "The AI does not make the hiring decision: a member of the hiring team reviews the conversation and decides.",
    "To keep things fair for everyone, we note if this tab is left during the interview and if an answer sounds read out. These notes go to a person; they never change a score.",
    "You can stop at any time. You can ask Maya to repeat or rephrase a question.",
    "Afterwards you can see what was recorded about you, and withdraw your consent: that deletes your recording and transcript.",
    "Voice recordings are deleted automatically {days} days after the interview.",
]


PRACTICE_LINES = {
    "To keep things fair for everyone, we note if this tab is left during the interview and if an answer sounds read out. These notes go to a person; they never change a score.":
        "Like a real interview, we note if this tab is left and if an answer sounds read out. The notes are only in your report; they never change a score.",
    "Your voice will be recorded and turned into text. Both are used only to evaluate you for this role.":
        "Your voice will be recorded and turned into text, only to give you feedback on this practice run.",
    "The AI does not make the hiring decision: a member of the hiring team reviews the conversation and decides.":
        "This is practice: no company sees it, and the scores are feedback for you, not a hiring decision.",
}


CAMERA_LINE = ("Your camera is used during the interview to check that it is just you, facing the screen. The check runs on your device: "
               "no video or picture is recorded or sent. Only notes such as \"looked down for 6 seconds\" or \"a phone was in view\" reach a person, "
               "and they never change a score. We also note if you leave the tab, use another screen, type during the interview, or if an answer sounds read out.")


def consent_text(practice: bool = False, proctoring: str = "basic") -> list[str]:
    lines = [PRACTICE_LINES.get(x, x) for x in CONSENT_TEXT] if practice else list(CONSENT_TEXT)
    if not practice and proctoring == "camera":
        lines[lines.index(TAB_LINE)] = CAMERA_LINE
    if not practice and proctoring == "off":
        lines = [x for x in lines if x != TAB_LINE]
    return [x.format(days=get_settings().audio_retention_days) for x in lines]


def consent_version(practice: bool = False, proctoring: str = "basic") -> str:
    return CONSENT_VERSION + ("-practice" if practice else "" if proctoring == "basic" else f"-{proctoring}")


async def loop_lag(deps) -> None:
    """Event-loop lag is the honest saturation signal for an async voice worker: if it grows, audio is late."""
    import time
    samples: list[float] = []
    while True:
        t = time.perf_counter()
        await asyncio.sleep(0.25)
        samples = (samples + [(time.perf_counter() - t - 0.25) * 1000])[-240:]
        deps.loop_lag = {"p50_ms": pct(samples, .5), "p99_ms": pct(samples, .99), "max_ms": round(max(samples), 1)}


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_db()
    deps = get_deps()
    bg = [asyncio.create_task(sweeper()), asyncio.create_task(warm_fillers(deps)), asyncio.create_task(loop_lag(deps))]
    yield
    # Redeploy: tell every attached candidate to reconnect, and persist their clocks first. The next worker resumes them.
    for ls in list(deps.live.values()):
        with contextlib.suppress(Exception):
            await ls.send({"t": "closing", "reason": "server_restart", "reconnect_ms": 400})
            await ls.save()
    for t in bg:
        t.cancel()


app = FastAPI(title="Cadence", version="0.1", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in get_settings().allowed_origins.split(",")],
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(portal.router)


def admin(x_admin: str = Header(default="")) -> None:
    cfg = get_settings()
    pw = cfg.admin_password
    if not pw and not cfg.database_url.startswith("sqlite"):
        # A deployed server without a recruiter password would open every transcript to anyone with the URL.
        raise HTTPException(503, "The recruiter password (ADMIN_PASSWORD) is not set on this server.")
    if pw and not secrets.compare_digest(x_admin.encode(), pw.encode()):
        raise HTTPException(401, "recruiter password required")


# --------------------------------------------------------------------------------------------- recruiter
class CriterionIn(BaseModel):
    name: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2000)
    weight: int = 3
    must_have: bool = False

    @field_validator("weight", mode="before")
    @classmethod
    def _w(cls, v):                       # a blank or typed-in weight is not a reason to refuse the whole role
        try:
            return min(5, max(1, round(float(v))))
        except (TypeError, ValueError):
            return 3

    @field_validator("name", "description", mode="before")
    @classmethod
    def _cut(cls, v):
        return str(v or "")[:2000]


class InterviewIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    job_description: str = Field(default="", max_length=20000)
    language: str = "en-IN"
    duration_min: int = Field(default=15, ge=5, le=45)
    criteria: list[CriterionIn] = []
    role_facts: str = Field(default="", max_length=6000)
    resume_mode: str = Field(default="optional", pattern="^(off|optional|required)$")
    languages: list[str] = ["en-IN", "hi-IN"]   # what a candidate may choose at the start
    company: str = Field(default="", max_length=120)
    posted: bool = False                          # list it on the candidate job board
    proctoring: str = Field(default="camera", pattern="^(camera|basic|off)$")

    @field_validator("duration_min", mode="before")
    @classmethod
    def _dur(cls, v):                     # 3 or 60 minutes becomes the nearest length we run, not an error
        try:
            return min(45, max(5, round(float(v))))
        except (TypeError, ValueError):
            return 15

    @field_validator("job_description", "role_facts", "company", mode="before")
    @classmethod
    def _long(cls, v, info):
        return str(v or "")[:{"job_description": 20000, "role_facts": 6000, "company": 120}[info.field_name]]


class SuggestIn(BaseModel):
    title: str
    job_description: str = ""


from .agent.langs import CODES as LANG_CODES, LANGS  # noqa: E402
LANG_LABEL = {c: v["label"] for c, v in LANGS.items()}


def session_lang(sess: models.Session) -> str:
    return sess.language or sess.interview.language


def session_plan(iv: models.Interview, lang: str) -> list[dict]:
    """The plan in the candidate's language: the interview's own, or its translation with the same ids."""
    return iv.plan if lang == iv.language else (iv.plan_i18n or {}).get(lang) or iv.plan


_LOCALIZING: dict[str, asyncio.Task] = {}


async def ensure_plan(iid: str, lang: str) -> None:
    """Translate an interview's plan into `lang` once; later candidates reuse it."""
    async with db.session() as s:
        iv = await s.get(models.Interview, iid)
        if not iv or lang == iv.language or (iv.plan_i18n or {}).get(lang):
            return
        plan, crit = iv.plan, iv.criteria
    from .agent.plan import localize_plan
    out = await localize_plan(get_deps().llm, plan, crit, lang)
    async with db.session() as s:
        iv = await s.get(models.Interview, iid)
        iv.plan_i18n = {**(iv.plan_i18n or {}), lang: out}
        await s.commit()


def iv_out(iv: models.Interview, n_sessions: int | None = None) -> dict:
    return {"id": iv.id, "slug": iv.slug, "title": iv.title, "job_description": iv.job_description, "language": iv.language,
            "duration_min": iv.duration_min, "criteria": iv.criteria, "plan": iv.plan, "role_facts": iv.role_facts or "", "resume_mode": iv.resume_mode or "optional", "is_open": iv.is_open is not False, "kind": iv.kind or "hiring", "languages": iv.languages or [iv.language], "company": iv.company or "", "posted": bool(iv.posted), "proctoring": iv.proctoring or "basic", "plan_i18n": iv.plan_i18n or {}, "created_at": iv.created_at.isoformat(),
            "candidates": n_sessions}


@app.post("/api/criteria/suggest", dependencies=[Depends(admin)])
async def api_suggest(body: SuggestIn):
    from .agent.plan import suggest_criteria_with_source
    crit, source = await suggest_criteria_with_source(get_deps().llm, body.title, body.job_description)
    return {"criteria": crit, "source": source}


@app.post("/api/interviews", dependencies=[Depends(admin)])
async def api_create_interview(body: InterviewIn):
    llm = get_deps().llm
    if body.language not in LANG_CODES:
        raise HTTPException(400, f"language must be one of {', '.join(LANG_CODES)}")
    # Blank rows left in the form are dropped; if nothing is left, the criteria are proposed from the role as if none were given.
    crit = normalize_criteria([c.model_dump() for c in body.criteria]) or await suggest_criteria(llm, body.title, body.job_description)
    crit = [c for c in crit if not c.get("intro")]
    plan = await build_plan(llm, body.title, body.job_description, body.language, max(4, body.duration_min - 2), crit)
    from .practice import with_intro
    crit, plan = with_intro(crit, plan, body.title, body.language)
    iv = models.Interview(slug=secrets.token_urlsafe(6).replace("-", "x").replace("_", "y")[:8], title=body.title, job_description=body.job_description,
                          language=body.language, duration_min=body.duration_min, criteria=crit, plan=plan, role_facts=body.role_facts, resume_mode=body.resume_mode,
                          languages=[x for x in dict.fromkeys([body.language, *body.languages]) if x in LANG_LABEL],
                          company=" ".join(body.company.split()), posted=body.posted, proctoring=body.proctoring)
    async with db.session() as s:
        s.add(iv)
        await s.commit()
    return iv_out(iv, 0)


class PlanPatch(BaseModel):
    questions: dict[str, str] = {}     # plan item id -> question text
    role_facts: str | None = Field(default=None, max_length=6000)
    resume_mode: str | None = Field(default=None, pattern="^(off|optional|required)$")
    is_open: bool | None = None
    posted: bool | None = None


@app.patch("/api/interviews/{iid}", dependencies=[Depends(admin)])
async def api_patch_interview(iid: str, body: PlanPatch):
    async with db.session() as s:
        iv = await s.get(models.Interview, iid)
        if not iv:
            raise HTTPException(404)
        new_plan = [{**p, "question": body.questions.get(p["id"], p["question"])[:400]} for p in iv.plan]
        if new_plan != iv.plan:
            iv.plan_i18n = {}              # an edited question must not be asked in its old wording in another language
        iv.plan = new_plan
        if body.role_facts is not None:
            iv.role_facts = body.role_facts
        if body.resume_mode is not None:
            iv.resume_mode = body.resume_mode
        if body.is_open is not None:
            iv.is_open = body.is_open
        if body.posted is not None:
            iv.posted = body.posted
        await s.commit()
        return iv_out(iv)


@app.delete("/api/interviews/{iid}", dependencies=[Depends(admin)])
async def api_delete_interview(iid: str):
    """Delete a role with its sessions, transcripts, metrics and evaluations. Refused while an interview is live."""
    async with db.session() as s:
        iv = await s.get(models.Interview, iid)
        if not iv:
            raise HTTPException(404)
        sids = list((await s.execute(select(models.Session.id, models.Session.status)
                                     .where(models.Session.interview_id == iid))).all())
        if any(st == "live" for _, st in sids):
            raise HTTPException(409, "An interview for this role is live right now. Try again when it ends.")
        ids = [i for i, _ in sids]
        if ids:
            for m in (models.Evaluation, models.TurnMetric, models.Turn):
                await s.execute(delete(m).where(m.session_id.in_(ids)))
            await s.execute(delete(models.Session).where(models.Session.id.in_(ids)))
        await s.delete(iv)
        await s.commit()
        return {"deleted": iid, "sessions": len(ids)}


@app.post("/api/interviews/{iid}/replan", dependencies=[Depends(admin)])
async def api_replan(iid: str):
    """Write the question plan again from the role and criteria. For when the model was down at creation and the plan used template
    wording. Applies to candidates who join from now on; anyone mid-interview keeps the plan they started with."""
    async with db.session() as s:
        iv = await s.get(models.Interview, iid)
        if not iv:
            raise HTTPException(404)
        plan = await build_plan(get_deps().llm, iv.title, iv.job_description, iv.language, max(4, iv.duration_min - 2),
                                [c for c in iv.criteria if not c.get("intro")])
        if not any(p.get("source") == "model" for p in plan):
            raise HTTPException(503, "The language model didn't answer, so the plan is unchanged. Try again in a minute.")
        from .practice import with_intro
        iv.criteria, plan = with_intro(list(iv.criteria), plan, iv.title, iv.language)
        iv.plan = plan
        iv.plan_i18n = {}                  # translations of the old wording would be stale; they are rebuilt on first use
        await s.commit()
        return iv_out(iv)


@app.get("/api/interviews", dependencies=[Depends(admin)])
async def api_list_interviews():
    async with db.session() as s:
        rows = (await s.execute(select(models.Interview).where(models.Interview.kind != "practice")
                                .order_by(models.Interview.created_at.desc()))).scalars().all()
        counts = dict((await s.execute(select(models.Session.interview_id, func.count()).group_by(models.Session.interview_id))).all())
    return [iv_out(iv, counts.get(iv.id, 0)) for iv in rows]


@app.get("/api/inbox", dependencies=[Depends(admin)])
async def api_inbox(limit: int = 30):
    """The recruiter's queue: finished interviews, newest first, with the AI's recommendation and whether a person has decided yet."""
    async with db.session() as s:
        rows = (await s.execute(select(models.Session).join(models.Interview).where(models.Interview.kind != "practice",
                                models.Session.status.in_(["completed", "abandoned"]))
                                .order_by(models.Session.created_at.desc()).limit(max(1, min(limit, 100)))
                                .options(selectinload(models.Session.evaluation), selectinload(models.Session.interview)))).scalars().all()
    out = []
    for x in rows:
        ev = x.evaluation
        r = (ev.result if ev and ev.status == "done" else {}) or {}
        out.append({"id": x.id, "name": x.candidate_name, "role": x.interview.title, "interview_id": x.interview_id, "status": x.status,
                    "end_reason": x.end_reason, "created_at": x.created_at.isoformat(), "interview_s": round(x.elapsed_s),
                    "evaluation": ev.status if ev else None, "recommendation": r.get("recommendation"), "overall": r.get("overall"),
                    "confidence": r.get("confidence"), "decision": ev.decision if ev else "", "flags": len(x.integrity_flags or [])})
    return out


@app.get("/api/interviews/{iid}", dependencies=[Depends(admin)])
async def api_get_interview(iid: str):
    async with db.session() as s:
        iv = await s.get(models.Interview, iid)
        if not iv:
            raise HTTPException(404)
        sessions = (await s.execute(select(models.Session).where(models.Session.interview_id == iid).order_by(models.Session.created_at.desc())
                                    .options(selectinload(models.Session.evaluation)))).scalars().all()
    deps = get_deps()
    out = []
    for x in sessions:
        r = (x.evaluation.result if x.evaluation and x.evaluation.status == "done" else {}) or {}
        out.append({"id": x.id, "name": x.candidate_name, "status": x.status, "live": x.token in deps.live, "created_at": x.created_at.isoformat(),
                    "interview_s": round(x.elapsed_s), "recommendation": r.get("recommendation"), "overall": r.get("overall"),
                    "confidence": r.get("confidence"), "evaluation": x.evaluation.status if x.evaluation else None,
                    "decision": x.evaluation.decision if x.evaluation else "", "flags": x.integrity_flags,
                    "scores": {c["criterion_id"]: c.get("score") for c in r.get("criteria", [])}})
    return {**iv_out(iv, len(out)), "sessions": out}


@app.get("/api/interviews/{iid}/export.csv", dependencies=[Depends(admin)])
async def api_export(iid: str):
    """Every candidate for this role in one sheet: recommendation, decision and the score on each criterion."""
    import csv
    import io
    data = await api_get_interview(iid)
    crit = data["criteria"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Candidate", "Status", "Minutes", "AI recommendation", "Overall (1-4)", "Confidence", "Your decision",
                *[c["name"] for c in crit], "Flags", "Joined"])
    for x in data["sessions"]:
        w.writerow([_csv_safe(x["name"]), x["status"], round(x["interview_s"] / 60, 1), x["recommendation"] or "", x["overall"] if x["overall"] is not None else "",
                    x["confidence"] or "", x["decision"] or "", *[x["scores"].get(c["id"], "") if x["scores"].get(c["id"]) is not None else "" for c in crit],
                    " ".join(x["flags"] or []), x["created_at"][:16].replace("T", " ")])
    name = re.sub(r"[^A-Za-z0-9]+", "-", data["title"]).strip("-")[:40] or "interview"
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}-candidates.csv"'})


def _csv_safe(v: str) -> str:
    # A cell starting with = + - @ runs as a formula in a spreadsheet: a candidate's name must stay text.
    return "'" + v if v and v[0] in "=+-@\t\r" else v


@app.get("/api/sessions/{sid}/review", dependencies=[Depends(admin)])
async def api_review(sid: str):
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.id == sid)
                                .options(selectinload(models.Session.turns), selectinload(models.Session.evaluation), selectinload(models.Session.interview)))).scalar_one_or_none()
        if not sess:
            raise HTTPException(404)
        turns = [{"id": t.id, "seq": t.seq, "role": t.role, "text": t.text, "spoken_text": t.spoken_text, "act": t.act, "interrupted": t.interrupted,
                  "started_s": t.started_s, "duration_s": t.duration_s, "has_audio": bool(t.audio),
                  "reason": (t.assessment or {}).get("reason", ""), "quality": (t.assessment or {}).get("quality"), "flags": (t.assessment or {}).get("flags", []), "audio": (t.assessment or {}).get("audio"), "unclear": bool((t.assessment or {}).get("unclear"))}
                 for t in sess.turns]
        ev = sess.evaluation
        iv = sess.interview
        head = {"id": sess.id, "name": sess.candidate_name, "status": sess.status, "end_reason": sess.end_reason, "flags": sess.integrity_flags,
                "created_at": sess.created_at.isoformat(), "consent_at": sess.consent_at.isoformat() if sess.consent_at else None,
                "consent_version": sess.consent_text_version, "accommodation": bool(sess.accommodation),
                "human_requested_at": sess.human_requested_at.isoformat() if sess.human_requested_at else None,
                "candidate_questions": (sess.agent_state or {}).get("candidate_questions", []),
                "resume_profile": sess.resume_profile or None, "resume_status": sess.resume_status or "",
                "tailored": (sess.agent_state or {}).get("tailored", {}),
                "language": session_lang(sess), "languages_known": sess.languages_known or [],
                "integrity": integrity.analyze(sess.turns, sess.agent_state or {}, sess.integrity_flags or []),
                "proctoring": {"mode": iv.proctoring or "basic", "gaze_exempt": bool(sess.gaze_exempt), **integrity.timeline(sess.agent_state or {})},
                "feedback": sess.feedback, "controls": (sess.agent_state or {}).get("controls", {})}
        interview = {"id": iv.id, "title": iv.title, "criteria": iv.criteria, "plan": iv.plan, "language": iv.language, "duration_min": iv.duration_min}
        evaluation = {"status": ev.status, "result": ev.result, "decision": ev.decision, "note": ev.decision_note,
                      "candidate_message": ev.candidate_message, "share_feedback": ev.share_feedback,
                      "decided_at": ev.decided_at.isoformat() if ev.decided_at else None} if ev else None
    return {"session": head, "interview": interview, "turns": turns, "evaluation": evaluation, "quality": await session_quality(sid)}


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(advance|reject|hold)$")
    note: str = ""
    candidate_message: str = Field(default="", max_length=2000)
    share_feedback: bool = False


@app.post("/api/sessions/{sid}/decision", dependencies=[Depends(admin)])
async def api_decision(sid: str, body: DecisionIn):
    async with db.session() as s:
        ev = (await s.execute(select(models.Evaluation).where(models.Evaluation.session_id == sid))).scalar_one_or_none()
        if not ev:
            raise HTTPException(404, "no evaluation yet")
        ev.decision, ev.decision_note, ev.decided_at = body.decision, body.note[:1000], dt.datetime.now(dt.timezone.utc)
        ev.candidate_message, ev.share_feedback = body.candidate_message, body.share_feedback
        await s.commit()
    return {"ok": True}


@app.post("/api/sessions/{sid}/evaluate", dependencies=[Depends(admin)])
async def api_reevaluate(sid: str):
    async with db.session() as s:
        sess = await s.get(models.Session, sid)
        if sess is None:
            raise HTTPException(404)
        if sess.status not in ("completed", "abandoned"):
            raise HTTPException(409, "Only a finished interview can be scored." if sess.status != "withdrawn" else "The candidate withdrew consent; there is nothing to score.")
        ev = (await s.execute(select(models.Evaluation).where(models.Evaluation.session_id == sid))).scalar_one_or_none()
        if not ev:
            s.add(models.Evaluation(session_id=sid, status="pending"))
        else:
            ev.status = "pending"
        await s.commit()
    kick_evaluation(sid)
    return {"ok": True}


class WhatIfRow(BaseModel):
    criterion_id: str
    weight: int = Field(ge=0, le=5)
    must_have: bool = False


class WhatIfIn(BaseModel):
    criteria: list[WhatIfRow]


@app.post("/api/sessions/{sid}/whatif", dependencies=[Depends(admin)])
async def api_whatif(sid: str, body: WhatIfIn):
    """Re-decide from the stored, evidence-checked scores with different weights or must-haves. No model call:
    a recruiter sees exactly how sensitive the recommendation is to their own priorities."""
    async with db.session() as s:
        ev = (await s.execute(select(models.Evaluation).where(models.Evaluation.session_id == sid))).scalar_one_or_none()
        sess = await s.get(models.Session, sid)
    if not ev or ev.status != "done":
        raise HTTPException(409, "evaluation not ready")
    over = {c.criterion_id: c.model_dump() for c in body.criteria}
    rows = [{**r, "weight": int(over.get(r["criterion_id"], {}).get("weight", r["weight"])),
             "must_have": bool(over.get(r["criterion_id"], {}).get("must_have", r["must_have"]))} for r in ev.result["criteria"]]
    rows = [r for r in rows if r["weight"] > 0]
    if not rows:
        raise HTTPException(422, "Give at least one criterion a weight above zero.")
    rec, overall, conf, notes = recommend(rows, ev.result.get("candidate_words", 0), list(sess.integrity_flags or []))
    return {"recommendation": rec, "overall": overall, "confidence": conf, "notes": notes, "reason": explain(rec, overall, rows, notes),
            "flipped": rec != ev.result["recommendation"],
            "was": ev.result["recommendation"]}


@app.post("/api/sessions/{sid}/fairness", dependencies=[Depends(admin)])
async def api_fairness(sid: str):
    async def run():
        try:
            await swap_test(sid, get_deps().llm)
        except Exception:  # noqa: BLE001
            get_deps().counters["fairness_failures"] += 1
    asyncio.create_task(run())
    return {"started": True}


@app.get("/api/turns/{tid}/audio.wav", dependencies=[Depends(admin)])
async def api_turn_audio(tid: str):
    async with db.session() as s:
        t = await s.get(models.Turn, tid)
    if not t or not t.audio:
        raise HTTPException(404)
    return Response(pcm_to_wav(t.audio), media_type="audio/wav")


def attention(deps, recent, ev_status: dict) -> list[dict]:
    """What a person on call should look at now, most urgent first. Each line names the action, not just the number."""
    out = []
    if getattr(deps, "llm_ok", None) is False:
        out.append({"level": "bad", "text": "The language model is unreachable. Live interviews continue on scripted lines; evaluations are queued and will run when it returns."})
    lag = (getattr(deps, "loop_lag", {}) or {}).get("p99_ms", 0)
    if lag > 150:
        out.append({"level": "bad", "text": f"Event-loop lag p99 is {lag:.0f} ms: this worker is saturated. Add a worker; sessions resume on any of them."})
    if ev_status.get("failed"):
        out.append({"level": "warn", "text": f"{ev_status['failed']} evaluation(s) failed. They retry automatically every 5 minutes."})
    fb = deps.counters.get("assess_fallbacks", 0)
    if fb:
        live_lane = (getattr(deps.llm, "inflight", {}) or {}).get("live", 0)
        out.append({"level": "warn", "text": f"Maya fell back to the plan's own words {fb}x because the language model answered after the "
                    f"{get_settings().assess_timeout_s:.0f} s limit ({live_lane} live call(s) in flight now). Add model capacity, or raise ASSESS_TIMEOUT_S."})
    by_sess: dict[str, list[float]] = {}
    for m in recent:
        if m.first_audio_ms > 0:
            by_sess.setdefault(m.session_id, []).append(m.first_audio_ms)
    for ls in list(deps.live.values()):
        who = ls.name or "a candidate"
        slow = by_sess.get(getattr(ls, "sid", ""), [])[:6]
        if len(slow) >= 3 and pct(slow, .5) > 3500:
            out.append({"level": "warn", "session_id": ls.sid, "text": f"{who}: Maya is taking {pct(slow, .5) / 1000:.1f} s to reply (median of the last {len(slow)} turns)."})
        if ls.st.get("unclear_asks", 0) >= 1:
            out.append({"level": "warn", "session_id": ls.sid, "text": f"{who}: audio was too poor to judge {ls.st['unclear_asks']}x. Those answers are excluded from scoring."})
        if getattr(ls, "epoch", 0) >= 3:
            out.append({"level": "warn", "session_id": ls.sid, "text": f"{who}: connection dropped {ls.epoch - 1}x; the interview resumed each time."})
    return out


@app.get("/api/ops/summary", dependencies=[Depends(admin)])
async def api_ops():
    deps = get_deps()
    async with db.session() as s:
        by_status = dict((await s.execute(select(models.Session.status, func.count()).group_by(models.Session.status))).all())
        ev_status = dict((await s.execute(select(models.Evaluation.status, func.count()).group_by(models.Evaluation.status))).all())
        recent = (await s.execute(select(models.TurnMetric).order_by(models.TurnMetric.created_at.desc()).limit(1000))).scalars().all()
        reconnects = (await s.execute(select(func.coalesce(func.sum(models.Session.reconnects), 0)))).scalar()
        fb = [f for (f,) in (await s.execute(select(models.Session.feedback).where(models.Session.feedback.is_not(None)))).all() if f]
        recs: dict[str, int] = {}
        for (r,) in (await s.execute(select(models.Evaluation.result).where(models.Evaluation.status == "done"))).all():
            k = (r or {}).get("recommendation", "?")
            recs[k] = recs.get(k, 0) + 1
    stats = {}
    for name, p in (("stt", deps.stt), ("tts", deps.tts)):
        inner = getattr(p, "inner", p)
        stats[name] = {"provider": type(inner).__name__, **getattr(inner, "stats", {}), **({"cache": p.stats} if inner is not p else {})}
    series = [round(m.first_audio_ms) for m in reversed(recent[:60]) if m.first_audio_ms > 0]
    return {"attention": attention(deps, recent, ev_status),"loop_lag": getattr(deps, "loop_lag", {}), "llm_ok": getattr(deps, "llm_ok", None), "live_now": len(deps.live), "sessions": by_status, "evaluations": ev_status, "recommendations": recs, "reconnects_total": reconnects,
            "candidate_feedback": {"n": len(fb), "avg": round(sum(f["rating"] for f in fb) / len(fb), 2) if fb else None,
                                   "tags": {t: sum(t in f.get("tags", []) for f in fb) for t in sorted(FEEDBACK_TAGS)}},
            "latency": summarize(list(recent)), "latency_series": series, "counters": dict(deps.counters), "providers": stats,
            "llm": deps.llm.name, "llm_lanes": {**getattr(deps.llm, "inflight", {}), "background_queued": getattr(deps.llm, "waiting_background", 0)},
            "stage_p95_ms": {"stt": pct([m.stt_ms for m in recent if m.stt_ms], .95), "llm_first": pct([m.llm_first_ms for m in recent if m.llm_first_ms], .95),
                                                    "tts_first": pct([m.tts_first_ms for m in recent if m.tts_first_ms], .95)}}


# --------------------------------------------------------------------------------------------- candidate
class JoinIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def _real_name(cls, v: str) -> str:
        # The name is shown to the hiring team and Maya says the first word of it aloud: keep letters, spaces and the
        # punctuation names use, and require at least one letter in any script.
        v = re.sub(r"<[^>]*>", " ", v)
        v = " ".join(re.sub(r"[<>{}\[\]\\/|`~^*_=+@#$%&;:\"]", " ", v).split())
        if not re.search(r"[^\W\d_]", v):
            raise ValueError("Please enter your name.")
        return v[:80]


@app.get("/api/join/{slug}")
async def api_join_info(slug: str):
    async with db.session() as s:
        iv = (await s.execute(select(models.Interview).where(models.Interview.slug == slug))).scalar_one_or_none()
    if not iv:
        raise HTTPException(404, "interview not found")
    return {"title": iv.title, "duration_min": iv.duration_min, "language": iv.language, "resume_mode": iv.resume_mode or "optional",
            "is_open": iv.is_open is not False}


@app.post("/api/join/{slug}")
async def api_join(slug: str, body: JoinIn):
    async with db.session() as s:
        iv = (await s.execute(select(models.Interview).where(models.Interview.slug == slug))).scalar_one_or_none()
        if not iv:
            raise HTTPException(404, "interview not found")
        if iv.is_open is False:
            raise HTTPException(410, "This interview is no longer taking new candidates.")
        sess = models.Session(interview_id=iv.id, candidate_name=body.name.strip())
        s.add(sess)
        await s.commit()
    return {"token": sess.token}


@app.get("/api/s/{token}")
async def api_session_public(token: str):
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.token == token).options(selectinload(models.Session.interview)))).scalar_one_or_none()
    if not sess:
        raise HTTPException(404)
    iv = sess.interview
    return {"status": sess.status, "end_reason": sess.end_reason or "", "practice": (iv.kind or "") == "practice", "name": sess.candidate_name,
            "languages": [{"code": x, "label": LANG_LABEL.get(x, x)} for x in (iv.languages or [iv.language])],
            "language_chosen": sess.language or "", "languages_known": sess.languages_known or [], "title": iv.title, "duration_min": iv.duration_min, "language": iv.language,
            "consented": sess.consent_at is not None, "consent": {"version": consent_version(iv.kind == "practice", iv.proctoring or "basic"), "text": consent_text(iv.kind == "practice", iv.proctoring or "basic")},
            "proctoring": "basic" if iv.kind == "practice" else (iv.proctoring or "basic"), "gaze_exempt": bool(sess.gaze_exempt),
            "feedback_given": bool(sess.feedback),
            "remaining_s": max(0, round(iv.duration_min * 60 * (1.25 if sess.accommodation else 1) - sess.elapsed_s)),   # same budget the runtime uses
            # Candidates want to know what is being measured. Names and descriptions only: never weights or anchors.
            "assessed_on": [{"name": c["name"], "description": c.get("description", "")} for c in iv.criteria],
            "accommodation": bool(sess.accommodation), "human_requested": sess.human_requested_at is not None,
            "resume_mode": iv.resume_mode or "optional", "resume_status": sess.resume_status or "",
            "resume_summary": _resume_summary(sess)}


def _resume_summary(sess: models.Session) -> dict | None:
    p = sess.resume_profile or {}
    if not p:
        return None
    t = (sess.agent_state or {}).get("tailored", {})
    return {"headline": p.get("headline", ""), "projects": [x.get("name", "") for x in p.get("projects", [])][:6],
            "skills": p.get("skills", [])[:10], "tailored_topics": len(t)}


_resume_jobs: set[asyncio.Task] = set()


async def _process_resume(sid: str) -> None:
    """Read the resume into a quoted profile, then tailor this candidate's questions. Never blocks the interview."""
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.id == sid).options(selectinload(models.Session.interview)))).scalar_one()
        text, iv = sess.resume_text, sess.interview
        lang = session_lang(sess)
        plan, criteria = session_plan(iv, lang), iv.criteria
    llm = get_deps().llm
    try:
        profile = await rz.build_profile(llm, text)
        tailored = await rz.tailor(llm, plan, criteria, profile, lang) if profile.get("projects") else {}
        status = "ready"
    except Exception:
        profile, tailored, status = {}, {}, "failed"
    async with db.session() as s:
        sess = await s.get(models.Session, sid)
        if sess.status == "withdrawn" or sess.resume_text != text:
            return                                 # consent withdrawn, or a newer resume replaced this one, while it was being read
        if sess.status not in ("created", "consented"):
            sess.resume_profile = profile          # the interview already began: keep the profile for the review only
        else:
            st = dict(sess.agent_state or {})
            st["tailored"] = tailored
            st["claims"] = [c for c in st.get("claims", []) if c.get("turn_id") != "resume"] + rz.resume_claims(profile)
            sess.agent_state, sess.resume_profile = st, profile
        sess.resume_status = status
        await s.commit()


@app.post("/api/s/{token}/resume")
async def api_resume(token: str, file: UploadFile | None = File(default=None), text: str = Form(default="")):
    """The candidate's resume, as a file or pasted text. Read before the interview so every question can be about them."""
    try:
        if file is not None:
            raw = await file.read(rz.MAX_BYTES + 1)
            body = rz.extract_text(file.filename or "", raw)
        else:
            body = rz.extract_text("pasted.txt", text.encode("utf-8"))
    except rz.ResumeError as e:
        raise HTTPException(400, str(e))
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.token == token))).scalar_one_or_none()
        if not sess:
            raise HTTPException(404)
        if sess.status not in ("created", "consented"):
            raise HTTPException(409, "The interview has already started.")
        sess.resume_text, sess.resume_status = body, "reading"
        sid = sess.id
        await s.commit()
    t = asyncio.create_task(_process_resume(sid))
    _resume_jobs.add(t)
    t.add_done_callback(_resume_jobs.discard)
    return {"ok": True, "words": len(body.split())}


_PRACTICE_BY_IP: dict[str, list[float]] = {}


@app.post("/api/practice")
async def api_practice(request: Request, name: str = Form(...), role: str = Form(...), job_text: str = Form(default=""),
                       language: str = Form(default="en-IN"), minutes: int = Form(default=12), focus: str = Form(default="balanced"),
                       degree: str = Form(default=""), institution: str = Form(default=""), year: str = Form(default=""),
                       score: str = Form(default=""), coursework: str = Form(default=""), achievements: str = Form(default=""),
                       resume_text: str = Form(default=""), file: UploadFile | None = File(default=None)):
    """A practice interview a candidate sets up for themself, from their resume, academics and the job they want.
    Same engine as a hiring interview: an introduction first, then the job's technical and behavioural topics."""
    import time as _t
    from . import practice as pr
    ip = request.client.host if request.client else "?"
    recent = [x for x in _PRACTICE_BY_IP.get(ip, []) if _t.time() - x < 3600]
    if len(recent) >= 6:
        raise HTTPException(429, "That's six practice interviews this hour. Take a break and try again later.")
    try:
        name = JoinIn(name=name).name
    except ValueError:
        raise HTTPException(422, "Please enter your name.")
    role = " ".join(role.split())[:120]
    if len(role) < 2:
        raise HTTPException(422, "Tell us the role you're applying for.")
    if language not in ("en-IN", "hi-IN"):
        raise HTTPException(422, "Choose English or Hindi.")
    if focus not in pr.FOCUS_HINT:
        focus = "balanced"
    minutes = max(8, min(25, int(minutes)))
    try:
        if file is not None and file.filename:
            body = rz.extract_text(file.filename, await file.read(rz.MAX_BYTES + 1))
        elif resume_text.strip():
            body = rz.extract_text("pasted.txt", resume_text.encode("utf-8"))
        else:
            raise HTTPException(422, "Add your resume, as a file or pasted text.")
    except rz.ResumeError as e:
        raise HTTPException(400, str(e))
    academics = {"degree": degree, "institution": institution, "year": year, "score": score, "coursework": coursework, "achievements": achievements}
    academics = {k: " ".join(v.split())[:300] for k, v in academics.items() if v and v.strip()}
    _PRACTICE_BY_IP[ip] = recent + [_t.time()]
    llm = get_deps().llm
    job_text = job_text.strip()[:12000]
    crit, plan = await pr.build_practice(llm, role, job_text, language, minutes, focus, academics)
    facts = "\n".join(l.strip() for l in job_text.splitlines() if 20 <= len(l.strip()) <= 200)[:3000]
    iv = models.Interview(slug=secrets.token_urlsafe(6).replace("-", "x").replace("_", "y")[:8], title=role, job_description=job_text,
                          language=language, duration_min=minutes, criteria=crit, plan=plan, role_facts=facts, resume_mode="required",
                          kind="practice", is_open=False, proctoring="basic")
    resume = (body + "\n\n" + pr.academics_text(academics)).strip()
    async with db.session() as s:
        s.add(iv)
        await s.flush()
        sess = models.Session(interview_id=iv.id, candidate_name=name, academics=academics, resume_text=resume, resume_status="reading")
        s.add(sess)
        await s.commit()
        sid, token = sess.id, sess.token
    t = asyncio.create_task(_process_resume(sid))
    _resume_jobs.add(t)
    t.add_done_callback(_resume_jobs.discard)
    return {"token": token, "criteria": [c["name"] for c in crit], "questions": len(plan)}


class LanguageIn(BaseModel):
    comfortable: list[str] = Field(min_length=1)
    choice: str


@app.post("/api/s/{token}/language")
async def api_language(token: str, body: LanguageIn):
    """Asked first: which languages the candidate is comfortable in, and which this interview should be in.
    The questions are prepared in that language before they reach consent, on the same topics as everyone else's."""
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.token == token)
                                .options(selectinload(models.Session.interview)))).scalar_one_or_none()
        if not sess:
            raise HTTPException(404)
        offered = sess.interview.languages or [sess.interview.language]
        if body.choice not in offered:
            raise HTTPException(422, "That language isn't offered for this interview.")
        if sess.status not in ("created", "consented"):
            raise HTTPException(409, "The interview has already started.")
        sess.languages_known = [x[:20] for x in body.comfortable][:6]
        changed = sess.language != body.choice
        sess.language = body.choice
        iid, sid, has_resume = sess.interview.id, sess.id, bool(sess.resume_text)
        await s.commit()
    await ensure_plan(iid, body.choice)
    if changed and has_resume:            # tailoring was done in the old language: redo it in the new one
        async with db.session() as s:
            sess = await s.get(models.Session, sid)
            sess.resume_status = "reading"
            await s.commit()
        t = asyncio.create_task(_process_resume(sid))
        _resume_jobs.add(t)
        t.add_done_callback(_resume_jobs.discard)
    return {"ok": True, "language": body.choice}


class PrefsIn(BaseModel):
    accommodation: bool | None = None   # more time to answer, longer pauses, never talked over
    human: bool | None = None           # would rather speak with a person
    gaze_exempt: bool | None = None     # nystagmus, tics, a camera off to one side: no gaze notes at all


@app.post("/api/s/{token}/prefs")
async def api_prefs(token: str, body: PrefsIn):
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.token == token))).scalar_one_or_none()
        if not sess:
            raise HTTPException(404)
        if body.accommodation is not None and sess.status in ("created", "consented"):
            sess.accommodation = body.accommodation
        if body.gaze_exempt is not None and sess.status in ("created", "consented"):
            sess.gaze_exempt = body.gaze_exempt
        if body.human and sess.human_requested_at is None:
            sess.human_requested_at = dt.datetime.now(dt.timezone.utc)
        await s.commit()
    return {"ok": True}


FEEDBACK_TAGS = {"felt_natural", "clear_questions", "fair", "too_fast", "talked_over_me", "misheard_me", "tech_trouble", "too_long"}


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    tags: list[str] = Field(default_factory=list, max_length=8)
    comment: str = Field(default="", max_length=600)


@app.post("/api/s/{token}/feedback")
async def api_feedback(token: str, body: FeedbackIn):
    """How the interview felt, from the candidate, once it is over. Kept apart from the evaluation: it never reaches
    the score, and the recruiter sees it only as the candidate's view of the experience."""
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.token == token))).scalar_one_or_none()
        if not sess:
            raise HTTPException(404)
        if sess.status not in ("completed", "abandoned"):
            raise HTTPException(409, "Feedback opens when the interview is over.")
        sess.feedback = {"rating": body.rating, "tags": [t for t in body.tags if t in FEEDBACK_TAGS],
                         "comment": body.comment.strip(), "at": dt.datetime.now(dt.timezone.utc).isoformat()}
        await s.commit()
    return {"ok": True}


class ConsentIn(BaseModel):
    agree: bool
    version: str


_HEARD: dict[str, int] = {}


@app.post("/api/s/{token}/hear")
async def api_hear(token: str, request: Request):
    """Practice before the interview: the candidate says a sentence and sees exactly what Maya would hear.
    Nothing is stored or scored. Only after consent, at most three tries, at most eight seconds each."""
    pcm = await request.body()
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.token == token)
                                .options(selectinload(models.Session.interview)))).scalar_one_or_none()
    if not sess:
        raise HTTPException(404)
    if sess.consent_at is None:
        raise HTTPException(409, "Please agree to the consent first.")
    if _HEARD.get(token, 0) >= 3:
        raise HTTPException(429, "That's all the practice tries. You're ready to start.")
    if not pcm or len(pcm) % 2 or len(pcm) > 16000 * 2 * 8:
        raise HTTPException(400, "Send up to eight seconds of 16 kHz audio.")
    _HEARD[token] = _HEARD.get(token, 0) + 1
    try:
        text = await get_deps().stt.transcribe(pcm, sess.interview.language)
    except Exception:  # noqa: BLE001
        raise HTTPException(502, "Speech recognition didn't answer. You can still start; it usually works on the next try.")
    return {"text": (text or "").strip(), "tries_left": 3 - _HEARD[token]}


@app.post("/api/s/{token}/consent")
async def api_consent(token: str, body: ConsentIn):
    if not body.agree:
        raise HTTPException(400, "consent must be given to the current text")
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.token == token)
                                .options(selectinload(models.Session.interview)))).scalar_one_or_none()
        if not sess:
            raise HTTPException(404)
        version = consent_version(sess.interview.kind == "practice", sess.interview.proctoring or "basic")
        if body.version != version:
            raise HTTPException(400, "consent must be given to the current text")
        if (sess.interview.resume_mode or "optional") == "required" and not sess.resume_text:
            raise HTTPException(409, "This interview asks for a resume first.")
        if sess.consent_at is None:
            sess.consent_at, sess.consent_text_version = dt.datetime.now(dt.timezone.utc), version
            if sess.status == "created":
                sess.status = "consented"
            await s.commit()
    return {"ok": True}


async def _candidate_session(s, token: str) -> models.Session:
    sess = (await s.execute(select(models.Session).where(models.Session.token == token)
                            .options(selectinload(models.Session.turns), selectinload(models.Session.interview)))).scalar_one_or_none()
    if not sess:
        raise HTTPException(404)
    return sess


@app.get("/api/s/{token}/receipt")
async def api_receipt(token: str):
    """What the candidate can see about their own interview: exactly what was kept, and their own words.
    Never the score or the notes; the link itself is the credential, as it was for the interview."""
    async with db.session() as s:
        sess = await _candidate_session(s, token)
        ev = (await s.execute(select(models.Evaluation).where(models.Evaluation.session_id == sess.id))).scalar_one_or_none()
    turns = sorted(sess.turns, key=lambda t: t.seq)
    ended = sess.ended_at or sess.last_seen or sess.created_at
    keep_until = ended + dt.timedelta(days=get_settings().audio_retention_days) if ended else None
    st = sess.agent_state or {}
    return {
        "title": sess.interview.title, "name": sess.candidate_name, "status": sess.status, "end_reason": sess.end_reason,
        "consent": {"at": sess.consent_at.isoformat() if sess.consent_at else None, "version": sess.consent_text_version},
        "minutes": round((sess.elapsed_s or 0) / 60, 1), "topics_covered": len(st.get("covered", [])), "topics": len(st.get("order", [])),
        "answers": sum(1 for t in turns if t.role == "candidate"),
        "audio_kept": sum(1 for t in turns if t.role == "candidate" and t.audio),
        "audio_deleted_on": keep_until.date().isoformat() if keep_until else None,
        "review": "decided" if (ev and ev.decision in ("advance", "reject")) else "with the hiring team",
        "outcome": ({"advance": "moving forward", "reject": "not moving forward"}.get(ev.decision) if ev else None),
        "message": ev.candidate_message if ev and ev.decision in ("advance", "reject") else "",
        "feedback": _feedback(ev) if ev and ev.share_feedback and ev.decision in ("advance", "reject") else [],
        "human_requested": sess.human_requested_at is not None,
        "your_questions": [{"q": q["q"], "answered": q.get("answered", False), "answer": q.get("answer", "")}
                           for q in (sess.agent_state or {}).get("candidate_questions", [])],
        "transcript": [{"role": "you" if t.role == "candidate" else "Maya", "text": (t.spoken_text if t.interrupted else t.text) if t.role == "ai" else t.text}
                       for t in turns if t.text],
        "practice": _practice_report(sess, ev, turns) if (sess.interview.kind or "") == "practice" and sess.status != "withdrawn" else None,
    }


def _practice_report(sess: models.Session, ev, turns: list) -> dict:
    """A practice run shows the candidate everything: the scores a recruiter would see, which of their own talking
    points they made, and how they spoke, each turned into a next step."""
    from . import practice as pr
    lang = sess.interview.language
    answers = [t.text for t in turns if t.role == "candidate" and t.text]
    points = pr.talking_points(sess.resume_profile or {}, sess.academics or {}, sess.interview.job_description or "", answers)
    d = pr.delivery(turns, lang)
    r = (ev.result if ev and ev.status == "done" else None) or {}
    return {
        "status": "ready" if r else ("scoring" if sess.status in ("completed", "abandoned") else "after the interview"),
        "overall": r.get("overall"), "recommendation": r.get("recommendation"), "reason": r.get("reason", ""),
        "criteria": [{"name": c["name"], "score": c.get("score"), "status": c.get("status"), "note": candidate_note(c.get("rationale", "")),
                      "stronger": candidate_note(c.get("missing", "")), "your_words": next((e["quote"] for e in c.get("evidence", []) if e.get("verified")), "")}
                     for c in r.get("criteria", [])],
        "talking_points": points, "delivery": d, "tips": pr.tips(d, points, lang),
    }


def _feedback(ev: models.Evaluation) -> list[dict]:
    """What a candidate is shown when the recruiter chooses to share feedback: per criterion, the evaluator's reasoning
    and the candidate's own words behind it. No numbers, no recommendation, no weights."""
    out = []
    for c in (ev.result or {}).get("criteria", []):
        if c.get("status") == "not_reached":
            continue
        quote = next((e["quote"] for e in c.get("evidence", []) if e.get("verified")), "")
        out.append({"criterion": c.get("name", ""), "note": candidate_note(c.get("rationale", "")),
                    "stronger": candidate_note(c.get("missing", "")) if (c.get("score") or 0) < 4 else "", "your_words": quote})
    return out


_SCORE_TALK = re.compile(r"\b(scores?d?|level|rubric|capped|caps?|out of|median|weight|must-have|recommend\w*)\b|\b[0-4](?:\.\d+)?\s*/\s*4\b", re.I)


def candidate_note(text: str) -> str:
    """Evaluator reasoning, re-told for the candidate: the 'Meets level 3:' prefix and every sentence that talks about
    scores, levels or weights removed, so shared feedback explains without grading."""
    text = re.sub(r"^\s*(?:meets|reaches|at)\s+level\s+\d\s*[:.-]\s*", "", str(text or ""), flags=re.I)
    keep = [x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if x and not _SCORE_TALK.search(x)]
    return " ".join(keep)[:400]


@app.post("/api/s/{token}/withdraw")
async def api_withdraw(token: str):
    """Withdrawing consent deletes the candidate's voice and words. What remains is the fact that an interview
    happened and was withdrawn, so the hiring team is not left guessing."""
    async with db.session() as s:
        sess = await _candidate_session(s, token)
        live = get_deps().live.get(token)
        if live is not None:
            live.withdrawn = True
            await live.close_with("withdrawn", 1000)
        for t in sess.turns:
            if t.role == "candidate":
                t.text, t.audio, t.assessment = "", None, {"withdrawn": True}
            else:
                t.text = t.spoken_text = ""
        await s.execute(delete(models.Evaluation).where(models.Evaluation.session_id == sess.id))
        sess.status, sess.end_reason = "withdrawn", "consent_withdrawn"
        sess.agent_state = {"withdrawn_at": dt.datetime.now(dt.timezone.utc).isoformat()}
        sess.integrity_flags = []
        sess.resume_text, sess.resume_profile = "", {}
        await s.commit()
    return {"ok": True}


@app.websocket("/ws/{token}")
async def ws_endpoint(ws: WebSocket, token: str):
    await ws.accept()
    await LiveSession(ws, token, get_deps()).run()


@app.get("/api/health")
async def health():
    d = get_deps()
    return {"ok": True, "llm_ok": getattr(d, "llm_ok", None), "loop_lag": getattr(d, "loop_lag", {}), "live": len(d.live), "llm": d.llm.name, "stt": type(d.stt).__name__, "tts": type(getattr(d.tts, "inner", d.tts)).__name__}
