"""Evidence-backed evaluation.

The model reads the transcript and proposes scores with quotes. Code then decides what survives:
  1. every quote must be found in the cited *candidate* turn (fuzzy for STT noise), or it is dropped;
  2. a score above 1 with no verified quote is discarded ("unsupported"), so the model cannot assert what it cannot cite;
  3. k independent samples are combined by median; disagreement lowers confidence and routes to a human;
  4. the advance/reject recommendation is computed here from the numbers, never written by the model;
  5. the evaluator sees words only: no name, voice, accent or audio.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import statistics
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .. import db, models
from ..agent import prompts
from ..providers.llm import LLM, LLMError
from .evidence import VERIFIED, quote_support

VERSION = "2"


def _transcript(turns: list[models.Turn]) -> tuple[str, dict]:
    lines, ids = [], {}
    for t in turns:
        if t.role == "ai":
            heard = t.spoken_text if t.interrupted else t.text
            if heard:
                lines.append(f"[Interviewer] {heard}")
        elif (getattr(t, "assessment", None) or {}).get("unclear"):
            # Audio too poor to trust the words; the candidate was asked to repeat. Never evidence either way.
            lines.append("[candidate's audio was unclear here; they were asked to repeat, and this is not scored]")
        else:
            ids[t.id] = t
            lines.append(f"[turn_id={t.id}] <candidate>{t.text}</candidate>")
    return "\n".join(lines), ids


def claim_notes(state: dict) -> str:
    """What the interview itself established about the candidate's claims, for the evaluator to weigh."""
    lines = []
    for c in state.get("claims", []):
        if c.get("confirmed") == "confirmed":
            lines.append(f"- CONFIRMED by the candidate on read-back: {c['quote'] or c['value']}")
        elif c.get("confirmed") == "corrected":
            lines.append(f"- The candidate CORRECTED a read-back of \"{c['quote'] or c['value']}\" to: {c.get('correction', '')}")
    for k in state.get("contradictions", []):
        lines.append(f"- Two statements conflicted ({k['key']}): \"{k['earlier'].get('quote') or k['earlier'].get('value')}\" vs \"{k['now'].get('quote') or k['now'].get('value')}\". "
                     f"The candidate was asked to reconcile them (see the turn after the interviewer raised it). Judge the reconciliation on its merits; an honest correction is not a negative.")
    return "\n".join(lines)


async def _one_sample(llm: LLM, interview: models.Interview, transcript: str, cands: list[dict], temperature: float, notes: str = "") -> dict:
    crit_txt = "\n".join(
        f"- criterion_id={c['id']} | {c['name']}{' (MUST-HAVE)' if c['must_have'] else ''}: {c['description']}\n  anchors: " +
        " | ".join(f"{k}={v}" for k, v in sorted(c['anchors'].items())) for c in interview.criteria)
    user = f"Role: {interview.title}\n\nCriteria:\n{crit_txt}\n\nTranscript:\n{transcript}"
    if notes:
        user += f"\n\nClaim checks made during the interview:\n{notes}"
    data = await llm.json("evaluate", prompts.EVAL_SYSTEM, user, temperature=temperature, max_tokens=1800,
                          hint={"criteria": interview.criteria, "candidate_turns": cands})
    return normalize_eval(data, interview.criteria)


def normalize_eval(data, criteria: list[dict]) -> dict:
    """Models reply in several near-shapes: {"criteria": [...]}, {"criteria": {"c1": {...}}}, or {"c1": {...}, "summary": ...}.
    All become the list form. (Evon used the keyed form for one whole audit interview, which then went unscored.)"""
    if not isinstance(data, dict):
        return {}
    ids = {c["id"] for c in criteria} | {c["name"].lower() for c in criteria}
    crit = data.get("criteria")
    if isinstance(crit, dict):
        crit = [{"criterion_id": k, **v} for k, v in crit.items() if isinstance(v, dict)]
    if not isinstance(crit, list) or not crit:
        crit = [{"criterion_id": k, **v} for k, v in data.items() if isinstance(v, dict) and (k in ids or k.lower() in ids)]
    return {**data, "criteria": crit}


def _verify(item: dict, cand_by_id: dict) -> tuple[list[dict], int]:
    """Keep only quotes found in what the candidate said. A quote cited against the wrong turn is re-homed to the
    turn it actually came from; a quote found nowhere is dropped."""
    good, dropped = [], 0
    for ev in item.get("evidence") or []:
        if not isinstance(ev, dict):
            dropped += 1
            continue
        quote = str(ev.get("quote") or "").strip().strip('"“”')
        tid = str(ev.get("turn_id") or "").replace("turn_id=", "").strip()
        t = cand_by_id.get(tid)
        if not quote:
            dropped += 1
            continue
        if not t or quote_support(quote, t.text) < VERIFIED:
            best = max(cand_by_id.values(), key=lambda x: quote_support(quote, x.text), default=None)
            t = best if best is not None and quote_support(quote, best.text) >= VERIFIED else None
        if t is None:
            dropped += 1
            continue
        if not any(g["turn_id"] == t.id and g["quote"] == quote[:300] for g in good):
            good.append({"turn_id": t.id, "seq": t.seq, "quote": quote[:300], "start_s": round(t.started_s, 1), "verified": True})
    return good, dropped


def _score(v) -> int | None:
    try:
        x = int(round(float(v)))
    except (TypeError, ValueError):
        return None
    return x if 1 <= x <= 4 else None


_FUNCTION = set("""i we my me our you it is was were are be been the a an and but so because then that this to of in on for with
at by from as if when which who what how why not no or did do had have has just they he she them there here""".split())
_DID = re.compile(r"\b(i|we|my|me)\b", re.I)


def is_term_list(quote: str) -> bool:
    """'kubernetes docker microservices kafka redis ...': terms strung together, no sentence about anything the
    candidate did. Natural speech is roughly 40% function words; a buzzword list is close to none."""
    w = re.findall(r"[a-z']+", quote.lower())
    if len(w) < 6:
        return False
    return sum(x in _FUNCTION for x in w) / len(w) < 0.12


def _cap_for_lists(sc: int | None, ev: list[dict]) -> int | None:
    """A score above 1 needs at least one quote that is a sentence about the candidate's own work, not a term list.
    (In the real-voice audit, a candidate who only recited buzzwords was scored 3 by the model, citing the lists.)"""
    if sc is None or sc <= 1 or not ev:
        return sc
    return sc if any(not is_term_list(e["quote"]) for e in ev) else 1


def _find(sample: list, c: dict) -> dict | None:
    for x in sample:
        if isinstance(x, dict) and str(x.get("criterion_id") or "").replace("criterion_id=", "").strip() == c["id"]:
            return x
    for x in sample:                     # models sometimes key by name instead of id
        if isinstance(x, dict) and str(x.get("criterion_id") or x.get("name") or "").strip().lower() == c["name"].lower():
            return x
    return None


def combine(interview: models.Interview, samples: list[list[dict]], cand_by_id: dict, state: dict, plan: list) -> tuple[list[dict], dict]:
    skipped_crit = {p["criterion_id"] for p in plan if p["id"] in set(state.get("skipped", []))}
    # Topics Maya never asked about because the interview ended early (a stop, a lost connection, silence) are not
    # reached either. A model asked to score them anyway gives 1s for silence, and that would read as failure.
    asked = set(state.get("covered", [])) | ({state["current"]} if state.get("current") else set())
    if state.get("order"):
        never = {p["criterion_id"] for p in plan if p["id"] in set(state["order"]) and p["id"] not in asked}
        skipped_crit |= {c for c in never if c not in {p["criterion_id"] for p in plan if p["id"] in asked}}
    out, dropped_total, unsupported = [], 0, 0
    for c in interview.criteria:
        per_sample, missing_by_sample = [], []
        for s in samples:
            item = _find(s if isinstance(s, list) else [], c)
            if not item:
                per_sample.append((None, [], ""))
                continue
            ev, dropped = _verify(item, cand_by_id)
            dropped_total += dropped
            sc = _cap_for_lists(_score(item.get("score")), ev)
            if sc is not None and sc >= 2 and not ev:
                sc, unsupported = None, unsupported + 1
            per_sample.append((sc, ev, (item.get("rationale") or "")[:400]))
            missing_by_sample.append(str(item.get("missing") or "")[:300] if sc is not None else "")
        scores = [s for s, _, _ in per_sample if s is not None]
        row = {"criterion_id": c["id"], "name": c["name"], "weight": c["weight"], "must_have": c["must_have"],
               "score": None, "confidence": "low", "rationale": "", "evidence": [], "status": "insufficient"}
        backed_up = [s for s, ev, _ in per_sample if s is not None and s >= 2 and ev]
        if c["id"] in skipped_crit and len(backed_up) * 2 <= len(samples):
            row.update(status="not_reached", rationale="The interview did not reach this topic, so it is not scored and not held against the candidate.")
        elif len(scores) * 2 > len(samples) or (len(samples) == 1 and scores):
            med = statistics.median(scores)
            sc = int(round(med))
            spread = max(scores) - min(scores)
            seen, evidence = set(), []
            for s, ev, _ in per_sample:
                if s is not None and abs(s - med) <= 1:
                    for e in ev:
                        k = (e["turn_id"], e["quote"][:40])
                        if k not in seen and len(evidence) < 3:
                            seen.add(k)
                            evidence.append(e)
            # A 1 means "no usable evidence", so it has no quotes by definition; for it, agreement is the evidence.
            backed = bool(evidence) or sc == 1
            conf = "high" if spread == 0 and backed and len(scores) == len(samples) else "medium" if spread <= 1 and backed else "low"
            rat = next((r for s, _, r in per_sample if s is not None and abs(s - med) <= 1 and r), "")
            row.update(score=sc, confidence=conf, rationale=rat, evidence=evidence, status="scored", spread=spread,
                       missing=next((m for (s, _, _), m in zip(per_sample, missing_by_sample) if s is not None and abs(s - med) <= 1 and m), ""),
                       samples=[s for s, _, _ in per_sample])
        else:
            row["rationale"] = "Not enough evidence in what was said to judge this criterion."
            if unsupported:
                row["status"] = "unsupported"
                row["rationale"] = "The model proposed a score but could not support it with the candidate's own words, so it was discarded."
        out.append(row)
    return out, {"quotes_dropped": dropped_total, "scores_discarded_unsupported": unsupported}


def question_part(text: str, known: list[str], limit: int = 400) -> str:
    """The question inside a turn, without the greeting before it: from where a known question wording starts, else
    whole sentences from the end. Never a slice that starts mid-word."""
    for q in known:
        head = " ".join((q or "").split()[:6])
        if head and head in text:
            return text[text.index(head):][:limit * 2]
    if len(text) <= limit:
        return text
    parts = re.split(r"(?<=[.?!।])\s+", text)
    out = ""
    for sent in reversed(parts):
        if out and len(sent) + len(out) + 1 > limit:
            break
        out = f"{sent} {out}".strip()
    return out


def attach_questions(rows: list[dict], turns: list, plan: list, state: dict) -> None:
    """For each criterion: exactly what Maya asked about it (tailored wording included) and why each follow-up was asked."""
    crit_of = {p["id"]: p["criterion_id"] for p in plan}
    tailored = state.get("tailored", {})
    for r in rows:
        asked = []
        for t in turns:
            if t.role == "ai" and crit_of.get(getattr(t, "topic_id", "")) == r["criterion_id"] and getattr(t, "act", "") in ("open", "next", "probe", "clarify", "readback", "contradiction", "skip_audio"):
                text = (t.spoken_text if t.interrupted else t.text) or ""
                if text:
                    known = [p.get("question", "") for p in plan if p["id"] == getattr(t, "topic_id", "")] + [tailored.get(getattr(t, "topic_id", ""), {}).get("question", "")]
                    asked.append({"seq": t.seq, "act": t.act, "text": question_part(text, known)})
        r["asked"] = asked[:6]
        tp = next((tailored[p["id"]] for p in plan if p["criterion_id"] == r["criterion_id"] and p["id"] in tailored), None)
        if tp:
            r["tailored_from"] = {"anchor": tp.get("anchor", ""), "resume_line": tp.get("resume_line", "")}


def mark_confirmed(rows: list[dict], state: dict) -> None:
    """Evidence that overlaps a claim the candidate confirmed on read-back gets a 'confirmed by candidate' badge."""
    conf = [c for c in state.get("claims", []) if c.get("confirmed") == "confirmed" and c.get("quote")]
    for r in rows:
        for e in r["evidence"]:
            e["confirmed"] = any(c["turn_id"] == e["turn_id"] and (quote_support(c["quote"], e["quote"]) > 0.6 or quote_support(e["quote"], c["quote"]) > 0.6) for c in conf)


def recommend(rows: list[dict], cand_words: int, flags: list[str]) -> tuple[str, float | None, str, list[str]]:
    scored = [r for r in rows if r["score"] is not None]
    notes: list[str] = []
    if cand_words < 60 or len(scored) * 2 < len(rows):
        return "review", None, "low", ["Too little candidate speech or too few criteria with evidence to recommend either way. A person should look."]
    wsum = sum(r["weight"] for r in scored)
    overall = round(sum(r["score"] * r["weight"] for r in scored) / wsum, 2)
    must = [r for r in rows if r["must_have"]]
    conf = "high" if all(r["confidence"] == "high" for r in scored) else "low" if any(r["confidence"] == "low" for r in must + scored[:1]) else "medium"
    rec = "review"
    if any(r["must_have"] and r["score"] is None for r in rows):
        notes.append("A must-have criterion has no evidence, so this cannot be auto-advanced.")
    elif overall >= 3.0 and all(r["score"] >= 3 for r in must):
        rec = "advance"
    elif overall < 2.0 or any(r["score"] <= 1 for r in must):
        rec = "reject"
    if conf == "low" and rec != "review":
        varied = any((r.get("spread") or 0) > 1 for r in scored)
        notes.append("Scores varied between independent evaluations, so the recommendation is downgraded to review." if varied else
                     "Some scores rest on too little quoted evidence, so the recommendation is downgraded to review.")
        rec = "review"
    if "manipulation_attempt" in flags and rec == "advance":
        notes.append("The candidate tried to instruct the interviewer. That did not affect any score, but a person should confirm before advancing.")
        rec = "review"
    return rec, overall, conf, notes


def explain(rec: str, overall: float | None, rows: list[dict], notes: list[str]) -> list[str]:
    """The recommendation rule, in words a hiring manager can repeat: which bar was met or missed, by which criterion."""
    must = [r for r in rows if r["must_have"]]
    lines = []
    if overall is None:
        return notes or ["Not enough evidence to recommend either way."]
    lines.append(f"Weighted average {overall:.2f} out of 4 (each score times its weight, divided by the total weight of scored criteria).")
    if must:
        lines.append("Must-haves: " + ", ".join(f"{r['name']} {r['score'] if r['score'] is not None else 'no evidence'}" for r in must) + ".")
    if rec == "advance":
        lines.append("Advance needs a weighted average of 3.0 or more and every must-have at 3 or more. Both are met.")
    elif rec == "reject":
        why = "the weighted average is below 2.0" if overall < 2.0 else "a must-have scored 1"
        lines.append(f"Do not advance: {why}.")
    else:
        lines.append("Neither the advance bar (average 3.0+, every must-have 3+) nor the reject bar (average below 2.0, or a must-have at 1) is clearly met, so a person should look.")
    return lines + notes


def redact_name(text: str, name: str) -> str:
    """The evaluator is blind to who the candidate is: their own name is removed from what they said."""
    for part in {p for p in re.split(r"\s+", name or "") if len(p) >= 3}:
        text = re.sub(rf"\b{re.escape(part)}\b", "[candidate]", text, flags=re.I)
    return text


async def load(session_id: str):
    async with db.session() as s:
        sess = (await s.execute(select(models.Session).where(models.Session.id == session_id)
                                .options(selectinload(models.Session.turns), selectinload(models.Session.interview)))).scalar_one()
        turns = [SimpleNamespace(id=t.id, seq=t.seq, role=t.role, text=t.text, spoken_text=t.spoken_text, interrupted=t.interrupted,
                                 started_s=t.started_s, assessment=t.assessment or {}, topic_id=t.topic_id or "", act=t.act or "",
                                 duration_s=t.duration_s or 0.0) for t in sess.turns]
        return sess.interview, turns, dict(sess.agent_state or {}), list(sess.integrity_flags or []), sess.candidate_name


async def score(llm: LLM, interview, turns: list, state: dict, flags: list, k: int = 3, name: str = "") -> dict:
    turns = [SimpleNamespace(**{**vars(t), "text": redact_name(t.text, name) if t.role == "candidate" else t.text}) for t in turns]
    transcript, cand_by_id = _transcript(turns)
    topic_crit = {p["id"]: p["criterion_id"] for p in interview.plan}
    cands = [{"id": t.id, "text": t.text, "criterion_id": topic_crit.get(getattr(t, "topic_id", ""), "")} for t in turns
             if t.role == "candidate" and t.id in cand_by_id]
    cand_words = sum(len(t["text"].split()) for t in cands)
    samples: list[list[dict]] = []
    summary, model_concerns = "", []
    if cands:
        temps = [0.1, 0.4, 0.4, 0.4, 0.4][:k] if k > 1 else [0.1]
        notes = claim_notes(state)
        res = await asyncio.gather(*[_one_sample(llm, interview, transcript, cands, t, notes) for t in temps], return_exceptions=True)
        ok = [r for r in res if isinstance(r, dict)]
        if not ok:
            raise LLMError(str([r for r in res if isinstance(r, Exception)][:1]))
        samples = [r.get("criteria", []) if isinstance(r.get("criteria"), list) else [] for r in ok]
        # A model sometimes leaves a criterion out of its reply. If every sample skipped one, ask again for just those,
        # with the same number of independent samples, rather than reporting "not enough evidence" for what was said.
        skipped = [c for c in interview.criteria if all(not _find(sm, c) for sm in samples)]
        if skipped:
            sub = SimpleNamespace(**{**{k: getattr(interview, k) for k in ("title", "plan")}, "criteria": skipped})
            again = await asyncio.gather(*[_one_sample(llm, sub, transcript, cands, t, notes) for t in temps[:len(samples)]], return_exceptions=True)
            for sm, r in zip(samples, again):
                if isinstance(r, dict) and isinstance(r.get("criteria"), list):
                    sm.extend(x for x in r["criteria"] if isinstance(x, dict))
        summary = str(ok[0].get("summary") or "")[:600]
        model_concerns = [str(c)[:300] for c in (ok[0].get("concerns") or []) if isinstance(c, str)][:4]
    rows, qa = combine(interview, samples or [[]], cand_by_id, state, interview.plan)
    mark_confirmed(rows, state)
    rec, overall, conf, notes = recommend(rows, cand_words, flags)
    attach_questions(rows, turns, interview.plan, state)
    concerns: list[str] = list(notes) + model_concerns
    if flags:
        concerns.append("Integrity: the candidate tried to give the interviewer instructions or ask for a score. It was ignored and never affected scoring.")
    return {
        "version": VERSION, "recommendation": rec, "overall": overall, "confidence": conf, "criteria": rows, "reason": explain(rec, overall, rows, notes),
        "concerns": concerns, "summary": summary, "candidate_words": cand_words, "samples": len(samples),
        "model": llm.name, "quality_checks": qa, "blind": ["name", "voice", "accent", "audio"],
        "skipped_topics": state.get("skipped", []), "claims": state.get("claims", []), "contradictions": state.get("contradictions", []),
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


async def save_result(session_id: str, result: dict, merge: bool = False) -> None:
    async with db.session() as s:
        sess = await s.get(models.Session, session_id)
        if sess is None or sess.status == "withdrawn":
            return    # consent was withdrawn while this was being scored: the result quotes words that no longer exist
        ev = (await s.execute(select(models.Evaluation).where(models.Evaluation.session_id == session_id))).scalar_one_or_none()
        if not ev:
            ev = models.Evaluation(session_id=session_id)
            s.add(ev)
        ev.status = "done"
        ev.result = {**(ev.result or {}), **result} if merge else {**result, **({"fairness": ev.result["fairness"]} if ev.result and "fairness" in ev.result else {})}
        await s.commit()


async def evaluate_session(session_id: str, llm: LLM, k: int = 3) -> dict:
    interview, turns, state, flags, name = await load(session_id)
    result = await score(llm, interview, turns, state, flags, k, name)
    await save_result(session_id, result)
    return result
