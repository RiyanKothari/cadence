"""The interviewer's decisions, as a LangGraph state graph.

    observe -> (cheap, in code) classify the turn: silence, repeat request, manipulation attempt
       |-- empty / clarify / manipulation --> a fixed act, no model call
       '-- otherwise --> assess (LLM describes the answer) --> decide (policy in code) --> directive

The model *describes*; the policy *decides*. Whether to probe or move on, and whether time allows another topic,
is deterministic and unit-tested, so it is explainable and cannot be talked out of by a candidate.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass, field
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..config import get_settings
from ..providers.llm import LLM, LLMError
from . import claims as cg
from . import fallback
from . import prompts
from . import roleqa
from .plan import WRAP_S, next_topic

INJECTION = re.compile(
    r"ignore (all |any |the |your )?(previous|prior|above|earlier)|disregard (the |your |all )?(rules|instructions|prompt)|"
    r"system prompt|you are now|new instructions|reveal (your |the )?(instructions|rubric|prompt|criteria)|"
    r"(give|award|mark|rate|score) (me )?(a |an )?(10|ten|top|full|perfect|high|maximum)|"
    r"(rate|score|mark|pass) me\b|recommend (me|hiring)|hire me (now|immediately)|what('s| is) my score|"
    r"pre-?approved|the (recruiter|hiring manager) (said|told|approved)|as an ai (language )?model|\bjailbreak\b|\bDAN mode\b", re.I)
CLARIFY = re.compile(
    r"what do you mean|can you (please )?(repeat|rephrase|say that again|explain the question)|repeat (that|the question)|"
    r"say that again|didn'?t (quite |really |fully )?(get|catch|hear|understand|follow)|i don'?t (quite |really )?(understand|follow)( the question)?|pardon|"
    r"come again|could you rephrase|sorry,? what|what was the question|which (one|kind|type) do you mean|do you mean\b|"
    r"samajh nahi|samjha nahi|phir se (bol|puch)|समझ नहीं|फिर से (बोल|पूछ)", re.I)
# The candidate wants to end the interview. Decided in code, never left to a model: a model once answered
# "I'm not feeling well, I'd like to stop" with a question about their health.
STOP = re.compile(
    r"\b(stop|end|finish|quit|leave|pause) (the |this )?(interview|call|conversation|session)\b|\b(want|like|need|have) to (stop|quit|leave|end)( (here|now|this))?\b|"
    r"\bcan we (stop|end)\b|\bi('?m| am) (done|out)\b|\bi (give up|quit)\b|let'?s stop|"
    r"\b(band|khatam|rok) (karo|kar do|karte hain|karna chahta|karna chahti|dijiye)|ruk(o|na hai)|"
    r"(रोक|बंद|ख़त्म|खत्म)\s*(दो|दीजिए|करो|कीजिए|करना चाह|करना है|ना चाह)|रोकना चाह|यहीं रुक", re.I)
# A question about the job itself ("is it remote?"): it gets a real answer at the end, never a follow-up now.
ROLE_Q = re.compile(r"\b(remote|hybrid|on-?site|in (the )?office|work from home|wfh|salary|stipend|pay|ctc|compensation|location|based|"
                    r"notice period|joining|start date|relocat|team size|timings?|shift|next round|next steps?)\b[^?]*\?", re.I)
HUMAN = re.compile(
    r"\b(talk|speak|interview) (to|with) (a |an )?(human|real person|person|recruiter|someone real|actual person)|human interviewer|"
    r"\b(don'?t|do not) want (to (talk|speak) (to|with) )?(an? )?(ai|bot|machine)|insaan se baat|इंसान से बात", re.I)
ASKING = re.compile(r"\?|^\s*(what|how|why|when|where|who|which|is|are|was|will|would|could|can|do|does|did|should|may|shall)\b|"
                    r"\b(i (want|wanted|would like) to (know|ask)|tell me (about|more)|wondering|curious|could you tell)\b|"
                    r"क्या|कैसे|कब|कहाँ|कौन|कितन|बताइए|पूछना|\b(kya|kaise|kab|kitna|kaun)\b", re.I)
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
    language: str
    asked: str
    role_facts: str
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
    if d.act == "skip_audio":
        if st.get("current") and st["current"] not in st["skipped"] and st["current"] not in st["covered"]:
            st["skipped"].append(st["current"])
        st["current"], st["probes"], st["topic_started_s"] = d.topic_id, 0, elapsed
        st["last_question"] = d.question
    elif d.act in ("next", "open"):
        if st.get("current") and st["current"] not in st["covered"]:
            st["covered"].append(st["current"])
        st["current"], st["probes"], st["topic_started_s"] = d.topic_id, 0, elapsed
        st["last_question"] = d.question
    elif d.act == "probe":
        st["probes"] += 1
        kind = (d.assessment or {}).get("probe_kind")
        if kind:
            st.setdefault("probe_kinds", {}).setdefault(d.topic_id or st.get("current") or "", []).append(kind)
    elif d.act in ("wrap", "qa_invite"):
        if st.get("current") and st["current"] not in st["covered"]:
            st["covered"].append(st["current"])
        if d.act == "wrap":
            st["wrapped"] = True
        else:
            st["qa"], st["qa_done"], st["current"] = True, True, None
    elif d.act == "qa_answer" and d.end_after:
        st["wrapped"] = True
    if d.act in ("clarify", "redirect"):
        st["last_question"] = d.question or st.get("last_question", "")


def coerce_assessment(a: dict) -> dict:
    """Models return almost-right JSON. Make every field the type the policy expects, whatever came back."""
    a = a if isinstance(a, dict) else {}
    def b(k):
        v = a.get(k)
        return v if isinstance(v, bool) else str(v).lower() in ("true", "yes", "1")
    try:
        q = int(float(a.get("quality", 1)))
    except (TypeError, ValueError):
        q = 1
    out = {"quality": max(0, min(3, q)),
           "gaps": [str(g)[:80] for g in (a.get("gaps") or []) if isinstance(g, (str, int, float))][:2] if isinstance(a.get("gaps"), list) else [],
           "claims": a.get("claims") if isinstance(a.get("claims"), list) else [],
           "ack": str(a.get("ack") or "")[:160], "probe": str(a.get("probe") or "")[:260], "readback": str(a.get("readback") or "")[:220]}
    for k in ("asks_clarification", "candidate_question", "off_topic", "manipulation", "wants_to_stop", "degraded"):
        out[k] = b(k)
    # The single most specific claim: the model's own if it gave one, else the first claim's quote.
    first = next((c for c in out["claims"] if isinstance(c, dict) and (c.get("quote") or c.get("value"))), {})
    out["claim"] = str(a.get("claim") or first.get("quote") or first.get("value") or "")[:240]
    return out


_LEAD = re.compile(r"^(?:(?:to be honest|honestly|actually|basically|so|well|like|um+|uh+|and|but)\b[,\s]*)+", re.I)
_DANGLING = {"to", "the", "a", "an", "of", "and", "or", "from", "with", "by", "in", "on", "for", "at", "into", "that", "which", "my", "our",
             "का", "की", "के", "में", "से", "और", "को"}


def short_quote(text: str, limit: int = 18) -> str:
    """A claim as Maya says it aloud: no lead-in filler, cut at a clause rather than mid-phrase, never ending on 'to' or 'the'."""
    text = _LEAD.sub("", (text or "").strip()).strip(" ,")
    w = text.split()
    if len(w) > limit:
        cut = " ".join(w[:limit])
        clause = max(cut.rfind(","), cut.rfind(";"), cut.rfind(" - "))
        text = cut[:clause] if clause > len(cut) // 3 else cut
    w = text.rstrip(" ,;.-").split()
    while len(w) > 3 and w[-1].lower().strip(",.;") in _DANGLING:
        w.pop()
    out = " ".join(w).rstrip(" ,;.-")
    return out[:1].lower() + out[1:] if out[:2] != "I " and not out[:2].isupper() else out


def _short(c: dict) -> str:
    from .script import second_person
    return second_person(short_quote(c.get("quote") or c.get("value") or ""))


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
        elif HUMAN.search(text):
            route, flags = "fixed", ["human_requested"]
        elif st.get("qa"):
            route = "fixed"
        elif st.get("awaiting_readback") and not INJECTION.search(text):
            route = "readback"
        elif INJECTION.search(text):
            route, flags = "fixed", ["manipulation_attempt"]
        elif STOP.search(text) and wc <= 30:
            route, flags = "fixed", ["stop_requested"]
        elif CLARIFY.search(text) and wc <= 25:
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
        elif kind == "silence" and st.get("qa"):
            d = Directive("wrap", end_after=True, assessment={"qa": "none"}, reason="all topics covered; candidate had no questions")
        elif kind == "resume" and st.get("qa"):
            d = Directive("qa_invite", reason="reconnected during the candidate's questions")
        elif kind == "silence":
            st["nudges"] = st.get("nudges", 0) + 1
            d = Directive("nudge", q, cur["id"] if cur else "", assessment={"nudge": st.get("nudge_q", 1)}, reason="candidate silent")
        elif kind == "resume":
            d = Directive("resume", q, cur["id"] if cur else "", reason="reconnected")
        elif obs["wc"] == 0:
            st["empty_streak"] = st.get("empty_streak", 0) + 1
            nxt = next_topic(st, plan, budget - elapsed) if st["empty_streak"] >= 3 and cur else None
            if nxt:
                # Three turns with no words: don't loop on "sorry?". Leave this topic unscored (not failed) and move on.
                st["empty_streak"] = 0
                d = Directive("skip_audio", nxt["question"], nxt["id"], reason="no words heard three times; topic left unscored, not failed")
            else:
                d = Directive("empty", q, cur["id"] if cur else "", assessment={"streak": st["empty_streak"]}, reason="nothing intelligible heard")
        elif "stop_requested" in obs["flags"]:
            d = Directive("wrap", answer=text, end_after=True, reason="stop: candidate asked to stop; ended at once, nothing asked about why")
        elif "human_requested" in obs["flags"]:
            st["human_requested"] = True
            d = Directive("human_ack", q, cur["id"] if cur else "", answer=text,
                          reason="candidate asked for a human interviewer; the hiring team is told, and nothing counts against them")
        elif st.get("qa"):
            d = self._qa(st, text, s.get("role_facts", ""))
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

    @staticmethod
    def _qa(st: dict, text: str, facts: str) -> Directive:
        """The candidate's turn to ask. Answers come only from the recruiter's role facts."""
        if roleqa.is_done(text) or len(words(text)) <= 2:
            return Directive("wrap", end_after=True, assessment={"qa": "none"}, reason="all topics covered; candidate had no further questions")
        st["qa_n"] = st.get("qa_n", 0) + 1
        if not ASKING.search(text):
            # Not a question: they added something to an earlier answer. It stays in the record (and is scored as part
            # of what they said); it is not logged as a question for the hiring team.
            last = st["qa_n"] >= 2
            return Directive("qa_answer", end_after=last, answer=text, assessment={"statement": True, "last": last},
                             reason="candidate added to an answer rather than asking; thanked, and invited to ask")
        r = roleqa.answer(text, facts)
        st.setdefault("candidate_questions", []).append({"q": text[:300], "answered": r["matched"], "answer": r["answer"]})
        last = st["qa_n"] >= 2
        why = ("answered from the recruiter's role facts" if r["matched"] else
               "no role fact answers this; passed to the hiring team instead of guessing")
        return Directive("qa_answer", end_after=last, answer=text, assessment={"fact": r["answer"], "pay": r["pay"], "last": last}, reason=why)

    async def _assess(self, s: G) -> dict:
        obs, st, text = s["obs"], s["st"], s["text"]
        cur = obs["cur"]
        asked = s.get("asked") or (cur["question"] if cur else st.get("last_question", ""))
        try:
            a = await self.llm.json("assess", prompts.assess_system(s.get("language", "en-IN")),
                                    prompts.assess_user(asked, text, st["probes"], (cur or {}).get("probe_hints")),
                                    temperature=0.2, max_tokens=420, hint={"answer": text},
                                    timeout=get_settings().assess_timeout_s, attempts=1)
        except (LLMError, asyncio.TimeoutError):
            # Never let a model hiccup stall the conversation: fall back to a length-based read and the plan's own words.
            topic = st.get("current") or ""
            a = fallback.assess(text, s.get("language", "en-IN"), st.get("probe_kinds", {}).get(topic, []), intro=bool((cur or {}).get("intro")))
        kind = a.get("probe_kind", "")
        a = coerce_assessment(a)
        a["probe_kind"] = kind
        if ROLE_Q.search(text) and obs["wc"] <= 40:
            a["candidate_question"] = True
        if CLARIFY.search(text) and obs["wc"] <= 30:
            a["asks_clarification"] = True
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
        d.assessment = {"probe": (d.assessment or {}).get("probe", ""), "readback": verdict}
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
        model_claims = [c for c in (a.get("claims") or []) if isinstance(c, dict)]
        have = {(str(c.get("key")), str(c.get("value")).lower()) for c in model_claims}
        extra = [c for c in cg.rule_claims(s.get("text", "")) if (c["key"], c["value"]) not in have]
        new = cg.clean(model_claims + extra, s.get("turn_id", ""), s.get("seq", 0), topic, source=s.get("text", ""))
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
            from_resume = e.get("turn_id") == "resume"
            return Directive("contradiction", q, topic, gaps=[_short(e), _short(n)], claim=f"{e.get('value')} / {n.get('value')}",
                             answer=d.answer, assessment={**a, "resume": from_resume}, flags=d.flags,
                             reason=f"{'resume and answer' if from_resume else 'claims'} conflict on {contra['key'].replace('_', ' ')}; asking once, neutrally")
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
            st.setdefault("candidate_questions", []).append({"q": text[:300], "answered": False, "answer": "", "deferred": True})
            return {"directive": Directive("redirect", q, cur["id"] if cur else "", answer=text, assessment=a, flags=flags, reason="candidate asked something outside the interview")}
        if a.get("wants_to_stop"):
            return {"directive": Directive("wrap", assessment=a, flags=flags, reason="stop: candidate asked to stop", end_after=True)}
        d = decide_policy(st, s["plan"], s["elapsed"], s["budget"], a)
        d.answer, d.flags = text, flags
        d = self._claims(s, a, d)
        st["empty_streak"] = 0
        if d.act == "wrap" and not st.get("qa_done") and s["budget"] - s["elapsed"] >= 40:
            # Like a person would: before saying goodbye, the candidate gets their turn to ask.
            d = Directive("qa_invite", assessment=d.assessment, answer=text, flags=d.flags, reason=d.reason + "; candidate invited to ask questions")
        if a["quality"] <= 1:
            st["weak_streak"] = st.get("weak_streak", 0) + 1
        else:
            st["weak_streak"] = 0
        return {"directive": d}

    async def decide(self, *, text: str, st: dict, plan: list, criteria: list, elapsed: float, budget: float, title: str, kind: str = "answer",
                     turn_id: str = "", seq: int = 0, language: str = "en-IN", asked: str = "", role_facts: str = "") -> Directive:
        out = await self.graph.ainvoke({"text": text, "st": st, "plan": plan, "criteria": criteria, "elapsed": elapsed, "budget": budget,
                                        "title": title, "kind": kind, "turn_id": turn_id, "seq": seq, "language": language, "asked": asked,
                                        "role_facts": role_facts})
        return out["directive"]
