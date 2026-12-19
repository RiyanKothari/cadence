"""The candidate portal: an account, a profile filled in once, a job board of company postings, and applications.

Applying to a posting starts that posting's AI interview with the profile carried in: the resume is read and the
questions tailored before the candidate reaches consent, and the language step asks which languages they speak,
pre-ticked from their profile. Every application is the same interview a candidate with a link would take.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
import secrets
import time

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from . import db, models
from . import resume as rz
from .agent.langs import LANGS

router = APIRouter()
TOKEN_DAYS = 14
_FAILS: dict[str, list[float]] = {}


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2$200000${salt.hex()}${h.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, n, salt, h = stored.split("$")
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(n)).hex(), h)
    except ValueError:
        return False


def _thash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _issue(candidate_id: str) -> str:
    token = secrets.token_urlsafe(32)
    async with db.session() as s:
        s.add(models.AuthToken(token_hash=_thash(token), candidate_id=candidate_id,
                               expires_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=TOKEN_DAYS)))
        await s.commit()
    return token


async def current(authorization: str = Header(default="")) -> models.Candidate:
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(401, "Please sign in.")
    async with db.session() as s:
        t = await s.get(models.AuthToken, _thash(token))
        exp = t.expires_at if t else None
        if exp is not None and exp.tzinfo is None:
            exp = exp.replace(tzinfo=dt.timezone.utc)
        if not t or exp < dt.datetime.now(dt.timezone.utc):
            raise HTTPException(401, "Your session has expired. Please sign in again.")
        c = await s.get(models.Candidate, t.candidate_id)
    if not c:
        raise HTTPException(401, "Please sign in.")
    return c


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", v):
            raise ValueError("Enter a valid email address.")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        from .main import JoinIn
        return JoinIn(name=v).name


class LoginIn(BaseModel):
    email: str
    password: str


def me_out(c: models.Candidate) -> dict:
    return {"id": c.id, "name": c.name, "email": c.email, "academics": c.academics or {}, "languages": c.languages or [],
            "resume_name": c.resume_name or "", "resume_words": len((c.resume_text or "").split())}


@router.post("/api/auth/register")
async def register(body: RegisterIn):
    async with db.session() as s:
        if (await s.execute(select(models.Candidate).where(models.Candidate.email == body.email))).scalar_one_or_none():
            raise HTTPException(409, "An account with that email already exists. Sign in instead.")
        c = models.Candidate(email=body.email, name=body.name, password_hash=hash_password(body.password))
        s.add(c)
        await s.commit()
        cid = c.id
    return {"token": await _issue(cid), "me": me_out(c)}


@router.post("/api/auth/login")
async def login(body: LoginIn):
    email = body.email.strip().lower()
    recent = [x for x in _FAILS.get(email, []) if time.time() - x < 900]
    if len(recent) >= 8:
        raise HTTPException(429, "Too many attempts. Wait fifteen minutes and try again.")
    async with db.session() as s:
        c = (await s.execute(select(models.Candidate).where(models.Candidate.email == email))).scalar_one_or_none()
    if not c or not check_password(body.password, c.password_hash):
        _FAILS[email] = recent + [time.time()]
        raise HTTPException(401, "That email and password don't match.")
    _FAILS.pop(email, None)
    return {"token": await _issue(c.id), "me": me_out(c)}


@router.post("/api/auth/logout")
async def logout(authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ").strip()
    if token:
        async with db.session() as s:
            t = await s.get(models.AuthToken, _thash(token))
            if t:
                await s.delete(t)
                await s.commit()
    return {"ok": True}


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    academics: dict | None = None
    languages: list[str] | None = None


@router.get("/api/me")
async def me(authorization: str = Header(default="")):
    return me_out(await current(authorization))


@router.put("/api/me")
async def update_me(body: ProfileIn, authorization: str = Header(default="")):
    c = await current(authorization)
    keys = ("degree", "institution", "year", "score", "coursework", "achievements")
    async with db.session() as s:
        c = await s.get(models.Candidate, c.id)
        if body.name is not None:
            from .main import JoinIn
            try:
                c.name = JoinIn(name=body.name).name
            except ValueError:
                raise HTTPException(422, "Please enter your name.")
        if body.academics is not None:
            c.academics = {k: " ".join(str(body.academics.get(k) or "").split())[:300] for k in keys if str(body.academics.get(k) or "").strip()}
        if body.languages is not None:
            c.languages = [x for x in body.languages if x in LANGS]
        await s.commit()
        return me_out(c)


@router.post("/api/me/resume")
async def upload_resume(file: UploadFile = File(...), authorization: str = Header(default="")):
    c = await current(authorization)
    try:
        text = rz.extract_text(file.filename or "", await file.read(rz.MAX_BYTES + 1))
    except rz.ResumeError as e:
        raise HTTPException(400, str(e))
    async with db.session() as s:
        c = await s.get(models.Candidate, c.id)
        c.resume_text, c.resume_name = text, (file.filename or "resume")[:200]
        await s.commit()
        return me_out(c)


def job_out(iv: models.Interview) -> dict:
    jd = (iv.job_description or "").strip()
    return {"slug": iv.slug, "title": iv.title, "company": iv.company or "", "duration_min": iv.duration_min,
            "languages": iv.languages or [iv.language], "summary": jd[:280] + ("…" if len(jd) > 280 else ""), "description": jd,
            "assessed_on": [{"name": c["name"], "description": c.get("description", "")} for c in iv.criteria],
            "resume_mode": iv.resume_mode or "optional", "posted_at": iv.created_at.isoformat()}


@router.get("/api/jobs")
async def jobs(q: str = ""):
    async with db.session() as s:
        rows = (await s.execute(select(models.Interview).where(models.Interview.posted.is_(True), models.Interview.kind != "practice",
                                                                models.Interview.is_open.is_not(False))
                                .order_by(models.Interview.created_at.desc()))).scalars().all()
    q = q.strip().lower()
    out = [job_out(iv) for iv in rows]
    return [j for j in out if not q or q in f"{j['title']} {j['company']} {j['description']}".lower()]


@router.get("/api/jobs/{slug}")
async def job(slug: str):
    async with db.session() as s:
        iv = (await s.execute(select(models.Interview).where(models.Interview.slug == slug))).scalar_one_or_none()
    if not iv or not iv.posted or iv.kind == "practice":
        raise HTTPException(404, "This posting isn't available.")
    return {**job_out(iv), "is_open": iv.is_open is not False}


@router.post("/api/jobs/{slug}/apply")
async def apply(slug: str, authorization: str = Header(default="")):
    """Apply with the profile. Applying twice returns the same application, never a second interview."""
    from .main import _process_resume, _resume_jobs
    from .practice import academics_text
    import asyncio
    c = await current(authorization)
    async with db.session() as s:
        iv = (await s.execute(select(models.Interview).where(models.Interview.slug == slug))).scalar_one_or_none()
        if not iv or not iv.posted or iv.kind == "practice":
            raise HTTPException(404, "This posting isn't available.")
        prior = (await s.execute(select(models.Session).where(models.Session.interview_id == iv.id, models.Session.candidate_id == c.id))).scalars().first()
        if prior:
            return {"token": prior.token, "existing": True}
        if iv.is_open is False:
            raise HTTPException(410, "This posting is no longer taking applications.")
        if (iv.resume_mode or "optional") == "required" and not c.resume_text:
            raise HTTPException(409, "This posting asks for a resume. Add one to your profile first.")
        resume = "" if (iv.resume_mode or "optional") == "off" else (c.resume_text + "\n\n" + academics_text(c.academics or {})).strip()
        sess = models.Session(interview_id=iv.id, candidate_id=c.id, candidate_name=c.name, academics=c.academics or {},
                              languages_known=[x for x in (c.languages or []) if x in (iv.languages or [iv.language])],
                              resume_text=resume, resume_status="reading" if resume else "")
        s.add(sess)
        await s.commit()
        sid, token = sess.id, sess.token
    if resume:
        t = asyncio.create_task(_process_resume(sid))
        _resume_jobs.add(t)
        t.add_done_callback(_resume_jobs.discard)
    return {"token": token, "existing": False}


@router.get("/api/me/applications")
async def applications(authorization: str = Header(default="")):
    c = await current(authorization)
    from sqlalchemy.orm import selectinload
    async with db.session() as s:
        rows = (await s.execute(select(models.Session).where(models.Session.candidate_id == c.id)
                                .options(selectinload(models.Session.interview), selectinload(models.Session.evaluation))
                                .order_by(models.Session.created_at.desc()))).scalars().all()
    out = []
    for x in rows:
        ev = x.evaluation
        decided = ev.decision if ev and ev.decision in ("advance", "reject") else ""
        step = ("withdrawn" if x.status == "withdrawn" else "decided" if decided else "with the hiring team" if x.status in ("completed", "abandoned")
                else "interview in progress" if x.status == "live" else "interview not started")
        out.append({"token": x.token, "title": x.interview.title, "company": x.interview.company or "", "status": x.status, "step": step,
                    "outcome": {"advance": "moving forward", "reject": "not moving forward"}.get(decided, ""),
                    "applied_at": x.created_at.isoformat()})
    return out
