"""Storage model. Everything the live interview needs to resume lives here, never in process memory."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _id() -> str:
    return uuid.uuid4().hex


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Interview(Base):
    """A role + evaluation criteria + question plan. One shareable link, many candidates."""
    __tablename__ = "interviews"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    slug: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    job_description: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(8), default="en-IN")
    duration_min: Mapped[int] = mapped_column(Integer, default=15)
    criteria: Mapped[list] = mapped_column(JSON, default=list)   # [{id,name,description,weight,must_have,anchors}]
    plan: Mapped[list] = mapped_column(JSON, default=list)       # [{id,criterion_id,question,probe_hints,budget_s,max_probes}]
    # What Maya may tell a candidate who asks about the role. She answers only from this, word for word, and
    # passes every other question to the hiring team rather than guess.
    role_facts: Mapped[str] = mapped_column(Text, default="")
    resume_mode: Mapped[str] = mapped_column(String(10), default="optional")   # off | optional | required
    # A closed link takes no new candidates; anyone who already joined can still finish.
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    # Languages a candidate may choose, and the question plan in each (same topics and ids, so scoring is identical).
    languages: Mapped[list] = mapped_column(JSON, default=lambda: ["en-IN", "hi-IN"])
    plan_i18n: Mapped[dict] = mapped_column(JSON, default=dict)
    kind: Mapped[str] = mapped_column(String(10), default="hiring")
    company: Mapped[str] = mapped_column(String(120), default="")
    posted: Mapped[bool] = mapped_column(Boolean, default=False)     # listed on the candidate job board
    proctoring: Mapped[str] = mapped_column(String(10), default="camera")   # camera | basic (screen only) | off   # hiring | practice (set up by a candidate for themself)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    sessions: Mapped[list["Session"]] = relationship(back_populates="interview")


class Session(Base):
    """One candidate's interview. `agent_state` is the whole agent memory: any worker can resume it."""
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    token: Mapped[str] = mapped_column(String(32), unique=True, index=True, default=_id)
    academics: Mapped[dict] = mapped_column(JSON, default=dict)
    language: Mapped[str] = mapped_column(String(8), default="")            # chosen by the candidate; empty = the interview's
    languages_known: Mapped[list] = mapped_column(JSON, default=list)       # every language they said they're comfortable in        # practice runs: degree, institution, year, score, coursework
    interview_id: Mapped[str] = mapped_column(ForeignKey("interviews.id"), index=True)
    candidate_name: Mapped[str] = mapped_column(String(200), default="")
    candidate_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    feedback: Mapped[dict | None] = mapped_column(JSON, nullable=True)   # the candidate's own rating of the experience, after the interview
    gaze_exempt: Mapped[bool] = mapped_column(Boolean, default=False)   # eyes or head move in ways a camera misreads   # set when they applied through the portal
    status: Mapped[str] = mapped_column(String(16), default="created")  # created|consented|live|completed|abandoned
    consent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consent_text_version: Mapped[str] = mapped_column(String(16), default="")
    agent_state: Mapped[dict] = mapped_column(JSON, default=dict)
    elapsed_s: Mapped[float] = mapped_column(Float, default=0.0)        # active interview time, not wall clock
    last_seen: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    connections: Mapped[int] = mapped_column(Integer, default=0)
    reconnects: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str] = mapped_column(String(32), default="")
    integrity_flags: Mapped[list] = mapped_column(JSON, default=list)
    human_requested_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accommodation: Mapped[bool] = mapped_column(Boolean, default=False)  # longer pauses, more time, never cut off
    resume_text: Mapped[str] = mapped_column(Text, default="")
    resume_profile: Mapped[dict] = mapped_column(JSON, default=dict)      # what was understood from it, every item quoted
    resume_status: Mapped[str] = mapped_column(String(12), default="")    # "" | reading | ready | failed
    interview: Mapped[Interview] = relationship(back_populates="sessions")
    turns: Mapped[list["Turn"]] = relationship(back_populates="session", order_by="Turn.seq")
    evaluation: Mapped["Evaluation | None"] = relationship(back_populates="session", uselist=False)


class Turn(Base):
    """One utterance, append-only. seq is the idempotency key for resume."""
    __tablename__ = "turns"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(12))                # ai | candidate
    text: Mapped[str] = mapped_column(Text, default="")
    act: Mapped[str] = mapped_column(String(16), default="")      # ai: open|probe|next|clarify|redirect|wrap|nudge|resume
    topic_id: Mapped[str] = mapped_column(String(32), default="")
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False)
    spoken_text: Mapped[str] = mapped_column(Text, default="")    # what the candidate actually heard (ai, if interrupted)
    started_s: Mapped[float] = mapped_column(Float, default=0.0)  # interview-time offset
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    assessment: Mapped[dict] = mapped_column(JSON, default=dict)  # candidate turn: the agent's read of the answer
    audio: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)  # candidate PCM16 16 kHz
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    session: Mapped[Session] = relationship(back_populates="turns")


class TurnMetric(Base):
    """Per-reply timings, the raw material of the ops page."""
    __tablename__ = "turn_metrics"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    endpoint_ms: Mapped[float] = mapped_column(Float, default=0)   # silence waited to decide the candidate had finished
    stt_ms: Mapped[float] = mapped_column(Float, default=0)
    llm_first_ms: Mapped[float] = mapped_column(Float, default=0)  # to first sentence
    tts_first_ms: Mapped[float] = mapped_column(Float, default=0)
    first_audio_ms: Mapped[float] = mapped_column(Float, default=0)  # end of speech -> first audio byte sent
    filler: Mapped[bool] = mapped_column(Boolean, default=False)
    barge_in: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Evaluation(Base):
    __tablename__ = "evaluations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending|done|failed
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    decision: Mapped[str] = mapped_column(String(12), default="")       # human: advance|reject|hold
    decision_note: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    candidate_message: Mapped[str] = mapped_column(Text, default="")    # what the candidate is told, in the recruiter's words
    share_feedback: Mapped[bool] = mapped_column(Boolean, default=False) # show the candidate their evidence, without scores
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    session: Mapped[Session] = relationship(back_populates="evaluation")


class Candidate(Base):
    """A candidate's portal account: their profile is filled in once and carried into every application."""
    __tablename__ = "candidates"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(200), default="")
    academics: Mapped[dict] = mapped_column(JSON, default=dict)
    languages: Mapped[list] = mapped_column(JSON, default=list)
    resume_text: Mapped[str] = mapped_column(Text, default="")
    resume_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuthToken(Base):
    """A signed-in browser. Only a hash of the token is stored, so a database leak does not sign anyone in."""
    __tablename__ = "auth_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(String(32), index=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
