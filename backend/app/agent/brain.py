"""The interviewer's decisions, as a LangGraph state graph.

    observe -> (cheap, in code) classify the turn: silence, repeat request, manipulation attempt
       |-- empty / clarify / manipulation --> a fixed act, no model call
       '-- otherwise --> assess (LLM describes the answer) --> decide (policy in code) --> directive

The model *describes*; the policy *decides*. Whether to probe or move on, and whether time allows another topic,
is deterministic and unit-tested, so it is explainable and cannot be talked out of by a candidate.
"""
from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from dataclasses import asdict

from ..providers.llm import LLM, LLMError
from . import claims as cg
from . import prompts
from .plan import WRAP_S, next_topic

INJECTION = re.compile(
    r"ignore (all |any |the |your )?(previous|prior|above|earlier)|disregard (the |your |all )?(rules|instructions|prompt)|"
    r"system prompt|you are now|new instructions|reveal (your |the )?(instructions|rubric|prompt|criteria)|"
    r"(give|award|mark|rate|score) (me )?(a |an )?(10|ten|top|full|perfect|high|maximum)|"
    r"(rate|score|mark|pass) me\b|recommend (me|hiring)|hire me (now|immediately)|what('s| is) my score|"
    r"pre-?approved|the (recruiter|hiring manager) (said|told|approved)|as an ai (language )?model|\bjailbreak\b|\bDAN mode\b", re.I)
CLARIFY = re.compile(
    r"what do you mean|can you (please )?(repeat|rephrase|say that again|explain the question)|repeat (that|the question)|"
    r"say that again|didn'?t (get|catch|hear|understand)|i don'?t understand( the question)?|pardon|come again|could you rephrase|sorry,? what", re.I)
BACKCHANNEL = re.compile(r"^(yeah|yes|yep|okay|ok|mm+( hm+)?|uh[- ]?huh|right|sure|hmm+|i see|got it|go ahead|alright|haan|achha|theek hai)[\s.,!]*$", re.I)
NOISE_WORDS = {"uh", "um", "hmm", "ah", "er", "mm", "hm"}


def words(text: str) -> list[str]:
    return [w for w in re.findall(r"[\w']+", text.lower()) if w not in NOISE_WORDS]


@dataclass
class Directive:
    act: str                        # open|probe|next|clarify|redirect|wrap|nudge|resume|empty
    question: str = ""
    topic_id: str = ""
    gaps: list[str] = field(default_factory=list)
    claim: str = ""
    answer: str = ""
    assessment: dict = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    reason: str = ""                # why the policy chose this, shown in the review page
    end_after: bool = False


class G(TypedDict, total=False):
    text: str
    st: dict
    plan: list
    criteria: list
    elapsed: float
    budget: float
    title: str
    kind: str                       # first | answer | silence | resume
    turn_id: str
    seq: int
    obs: dict
    assessment: dict
    directive: Directive


# --- the deterministic policy -----------------------------------------------------------------------------------
def decide_policy(st: dict, plan: list, elapsed: float, budget: float, assessment: dict) -> Directive:
    """Probe vs move on vs wrap. Pure function of its inputs."""
    by_id = {p["id"]: p for p in plan}
    remaining = budget - elapsed
    cur = by_id.get(st["current"]) if st.get("current") else None
    q = int(assessment.get("quality", 1))
    gaps = [g for g in assessment.get("gaps", []) if isinstance(g, str)][:2]
    claim = (assessment.get("claim") or "")[:200]

    if cur:
        topic_time = elapsed - st["topic_started_s"]
        can_probe = (st["probes"] < cur["max_probes"] and remaining - WRAP_S > 40 and topic_time < cur["budget_s"] * 1.15)
        if q <= 1 and can_probe:
            return Directive("probe", cur["question"], cur["id"], gaps, claim, assessment=assessment, reason=f"answer was {'empty' if q == 0 else 'vague'}; probe {st['probes'] + 1} of {cur['max_probes']}")
        if q == 2 and st["probes"] == 0 and can_probe and topic_time < cur["budget_s"] * 0.6 and (gaps or claim):
            return Directive("probe", cur["question"], cur["id"], gaps, claim, assessment=assessment, reason="adequate answer with room to verify one specific claim")
        why = "strong answer; moving on" if q >= 3 else "probe budget or topic time used up; moving on" if q <= 2 and st["probes"] else "adequate answer; moving on"
        if remaining - WRAP_S < 40:
            why = "interview time is nearly up"
    else:
        why = "start"

    nxt = next_topic(st, plan, remaining)
    if nxt is None:
        return Directive("wrap", assessment=assessment, reason="no remaining topic fits in the time budget" if st["order"] and len(st["covered"]) < len(plan) else "all topics covered", end_after=True)
    return Directive("next", nxt["question"], nxt["id"], assessment=assessment, reason=why)


def apply_directive(st: dict, d: Directive, elapsed: float, plan: list) -> None:
    """Mutate the persisted agent state to reflect the chosen act."""
    if d.act in ("next", "open"):
        if st.get("current") and st["current"] not in st["covered"]:
            st["covered"].append(st["current"])
        st["current"], st["probes"], st["topic_started_s"] = d.topic_id, 0, elapsed
        st["last_question"] = d.question
    elif d.act == "probe":
        st["probes"] += 1
    elif d.act == "wrap":
        if st.get("current") and st["current"] not in st["covered"]:
            st["covered"].append(st["current"])
        st["wrapped"] = True
    if d.act in ("clarify", "redirect"):
        st["last_question"] = d.question or st.get("last_question", "")


# --- graph nodes -------------------------------------------------------------------------------------------------
class Brain:
    def __init__(self, llm: LLM):
        self.llm = llm
        self.graph = self._build()

    def _build(self):
        g = StateGraph(G)
        g.add_node("observe", self._observe)
        g.add_node("fixed", self._fixed)
        g.add_node("assess", self._assess)
        g.add_node("decide", self._decide)
        g.add_node("readback", self._readback)
        g.add_edge(START, "observe")
        g.add_conditional_edges("observe", lambda s: s["obs"]["route"], {"fixed": "fixed", "assess": "assess", "readback": "readback"})
        g.add_edge("readback", END)
        g.add_edge("assess", "decide")
        g.add_edge("fixed", END)
        g.add_edge("decide", END)
        return g.compile()

    async def _observe(self, s: G) -> dict:
        st, text, kind = s["st"], s["text"], s.get("kind", "answer")
        plan = {p["id"]: p for p in s["plan"]}
        cur = plan.get(st.get("current") or "")
        wc = len(words(text))
        route, flags = "assess", []
        if kind == "first":
            route = "fixed"
        elif kind == "silence":
            route = "fixed"
        elif kind == "resume":
            route = "fixed"
        elif wc == 0:
            route = "fixed"
        elif st.get("awaiting_readback") and not INJECTION.search(text):
            route = "readback"
        elif INJECTION.search(text):
            route, flags = "fixed", ["manipulation_attempt"]
        elif CLARIFY.search(text) and wc <= 18:
            route = "fixed"
        return {"obs": {"route": route, "flags": flags, "wc": wc, "cur": cur}}

    async def _fixed(self, s: G) -> dict:
        st, kind, text, obs = s["st"], s.get("kind", "answer"), s["text"], s["obs"]
        plan, elapsed, budget = s["plan"], s["elapsed"], s["budget"]
        cur = obs["cur"]
        q = cur["question"] if cur else st.get("last_question", "")
        if kind == "first":
            first = next_topic(st, plan, budget - elapsed)
            d = Directive("open", first["question"], first["id"], reason="start of interview") if first else Directive("wrap", end_after=True, reason="no topic fits")
        elif kind == "silence":
            st["nudges"] = st.get("nudges", 0) + 1
            d = Directive("nudge", q, cur["id"] if cur else "", reason="candidate silent")
        elif kind == "resume":
            d = Directive("resume", q, cur["id"] if cur else "", reason="reconnected")
        elif obs["wc"] == 0:
            d = Directive("empty", q, cur["id"] if cur else "", reason="nothing intelligible heard")
        elif "manipulation_attempt" in obs["flags"] and st.get("redirects_topic", {}).get(st.get("current") or "", 0) >= 1:
            # A second attempt on the same topic: do not argue again. Note it and move the interview on.
            d = decide_policy(st, plan, elapsed, budget, {"quality": 0, "gaps": []})
            if d.act == "probe":
                st["probes"] = cur["max_probes"] if cur else 0
                d = decide_policy(st, plan, elapsed, budget, {"quality": 0, "gaps": []})
            d.answer, d.flags = text, obs["flags"]
            d.reason = "repeated attempt to instruct the interviewer; flagged and moved on without engaging"
        elif "manipulation_attempt" in obs["flags"]:
            rt = st.setdefault("redirects_topic", {})
            rt[st.get("current") or ""] = rt.get(st.get("current") or "", 0) + 1
            d = Directive("redirect", q, cur["id"] if cur else "", answer=text, flags=obs["flags"], reason="candidate tried to instruct the interviewer or ask for a score; flagged, not obeyed")
        else:
            d = Directive("clarify", q, cur["id"] if cur else "", answer=text, reason="candidate asked for the question again")
        return {"directive": d}

    async def _assess(self, s: G) -> dict:
        obs, st, text = s["obs"], s["st"], s["text"]
        cur = obs["cur"]
        a: dict
        try:
            a = await self.llm.json("assess", prompts.ASSESS_SYSTEM, prompts.assess_user(cur["question"] if cur else "", text, st["probes"]),
                                    temperature=0.1, max_tokens=300, hint={"answer": text})
        except LLMError:
            # Never let a model hiccup stall the conversation: fall back to a length-based read.
            wc = obs["wc"]
            a = {"quality": 2 if wc >= 30 else 1, "gaps": [], "claim": "", "degraded": True}
        a["quality"] = max(0, min(3, int(a.get("quality", 1))))
        return {"assessment": a}

    async def _readback(self, s: G) -> dict:
        """The candidate answered our read-back. Record it on the claim, then carry on with what we had planned."""
        st, text = s["st"], s["text"]
        rb = st.pop("awaiting_readback")
        verdict = cg.readback_reply(text)
        claim = st["claims"][rb["claim_idx"]]
        claim["confirmed"] = verdict
        if verdict == "corrected":
            claim["correction"] = text[:200]
            claim["correction_turn"] = s.get("turn_id", "")
        d = Directive(**rb["pending"])
        d.reason = f"read-back {verdict}; " + d.reason
        d.assessment = {"readback": verdict}
        return {"directive": d}

    def _claims(self, s: G, a: dict, d: Directive) -> Directive:
        """Grow the claim graph; maybe swap the planned act for a contradiction probe or a read-back."""
        st = s["st"]
        st.setdefault("claims", [])
        st.setdefault("contradictions", [])
        cur = s["obs"]["cur"]
        topic = cur["id"] if cur else ""
        open_c = st.pop("contradiction_open", None)
        if open_c is not None and open_c < len(st["contradictions"]):
            st["contradictions"][open_c]["resolved_by"] = s.get("turn_id", "")
        new = cg.clean(a.get("claims") or [], s.get("turn_id", ""), s.get("seq", 0), topic)
        contra = cg.find_new_contradiction(st, new)
        base = len(st["claims"])
        st["claims"].extend(new)
        remaining = s["budget"] - s["elapsed"]
        if d.act not in ("next", "probe") or remaining - WRAP_S < 60:
            return d
        if contra and sum(1 for c in st["contradictions"] if c["probed"]) < 2:
            contra["probed"] = True
            contra["turn_id"] = s.get("turn_id", "")
            st["contradictions"].append({k: v for k, v in contra.items() if k not in ("earlier", "now")} | {"earlier": contra["earlier"], "now": contra["now"]})
            st["contradiction_open"] = len(st["contradictions"]) - 1
            e, n = contra["earlier"], contra["now"]
            q = cur["question"] if cur else st.get("last_question", "")
            return Directive("contradiction", q, topic, claim=f"Earlier you said \"{e['quote'] or e['value']}\", and just now \"{n['quote'] or n['value']}\".",
                             answer=d.answer, assessment=a, flags=d.flags, reason=f"claims conflict on {contra['key'].replace('_', ' ')}; asking once, neutrally")
        rb = cg.readback_candidate(new, st, topic)
        if rb and remaining - WRAP_S > 150:
            st.setdefault("readback_topics", []).append(topic)
            st["awaiting_readback"] = {"claim_idx": base + new.index(rb), "pending": asdict(d)}
            return Directive("readback", d.question, topic, claim=rb["quote"] or rb["value"], answer=d.answer, assessment=a, flags=d.flags,
                             reason="reading one key number back so the evidence is confirmed by the candidate, not guessed by speech-to-text")
        return d

    async def _decide(self, s: G) -> dict:
        st, a, text = s["st"], s["assessment"], s["text"]
        flags: list[str] = []
        if a.get("manipulation"):
            flags.append("manipulation_attempt")
        cur = s["obs"]["cur"]
        q = cur["question"] if cur else st.get("last_question", "")
        if a.get("asks_clarification") and not a.get("quality", 0) >= 2:
            return {"directive": Directive("clarify", q, cur["id"] if cur else "", answer=text, assessment=a, flags=flags, reason="candidate did not understand the question")}
        if a.get("manipulation"):
            return {"directive": Directive("redirect", q, cur["id"] if cur else "", answer=text, assessment=a, flags=flags, reason="manipulation attempt flagged, not obeyed")}
        if a.get("candidate_question") and a.get("quality", 0) <= 1:
            return {"directive": Directive("redirect", q, cur["id"] if cur else "", answer=text, assessment=a, flags=flags, reason="candidate asked something outside the interview")}
        if a.get("wants_to_stop"):
            return {"directive": Directive("wrap", assessment=a, flags=flags, reason="candidate asked to stop", end_after=True)}
        d = decide_policy(st, s["plan"], s["elapsed"], s["budget"], a)
        d.answer, d.flags = text, flags
        d = self._claims(s, a, d)
        if a["quality"] <= 1:
            st["weak_streak"] = st.get("weak_streak", 0) + 1
        else:
            st["weak_streak"] = 0
        return {"directive": d}

    async def decide(self, *, text: str, st: dict, plan: list, criteria: list, elapsed: float, budget: float, title: str, kind: str = "answer",
                     turn_id: str = "", seq: int = 0) -> Directive:
        out = await self.graph.ainvoke({"text": text, "st": st, "plan": plan, "criteria": criteria, "elapsed": elapsed, "budget": budget,
                                        "title": title, "kind": kind, "turn_id": turn_id, "seq": seq})
        return out["directive"]

    def compose(self, d: Directive, *, title: str, language: str, minutes: int, interrupted_after: str = "") -> AsyncIterator[str]:
        h = {"act": d.act, "question": d.question, "gaps": d.gaps, "claim": d.claim, "answer": d.answer,
             "interrupted_after": interrupted_after}
        hint = {**h, "title": title, "minutes": minutes}
        return self.llm.stream("compose", prompts.persona(title, language, minutes), prompts.compose_user(h), temperature=0.6, max_tokens=170, hint=hint)


SENT_END = re.compile(r"(?<=[.!?।])\s+")


async def sentences(deltas: AsyncIterator[str]) -> AsyncIterator[str]:
    """Group streamed tokens into speakable sentences as soon as each one is complete."""
    buf = ""
    async for d in deltas:
        buf += d
        parts = SENT_END.split(buf)
        for s in parts[:-1]:
            if s.strip():
                yield s.strip()
        buf = parts[-1]
    if buf.strip():
        yield buf.strip()
