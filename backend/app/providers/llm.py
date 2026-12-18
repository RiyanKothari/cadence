"""LLM access through any OpenAI-compatible endpoint, with a deterministic offline stand-in.

`task` labels every call (assess, compose, plan, evaluate ...) so metrics can be sliced by it and the offline
fake can answer each kind sensibly. The real client ignores `hint`.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Protocol

import httpx

from ..config import get_settings


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    name: str

    async def json(self, task: str, system: str, user: str, *, temperature: float = 0.2, max_tokens: int = 1200, hint: dict | None = None,
                   timeout: float = 180, attempts: int = 3) -> dict: ...
    def stream(self, task: str, system: str, user: str, *, temperature: float = 0.6, max_tokens: int = 220, hint: dict | None = None) -> AsyncIterator[str]: ...


def _strip_think(text: str) -> str:
    return text.split("</think>", 1)[1].strip() if "</think>" in text else text.strip()


def parse_json(text: str, salvage: bool = False) -> dict:
    text = _strip_think(text)
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    a, b = text.find("{"), text.rfind("}")
    if a < 0:
        raise LLMError(f"no JSON object in model output: {text[:120]!r}")
    body = text[a:b + 1] if b > a else text[a:]
    try:
        return json.loads(body)
    except json.JSONDecodeError as e:
        fixed = re.sub(r",\s*([}\]])", r"\1", body)             # trailing commas
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            pass
        got = salvage_json(text[a:]) if salvage else {}      # the whole tail: a cut-off reply has no closing brace
        if got:
            got["_salvaged"] = True
            return got
        raise LLMError(f"bad JSON from model: {e}") from e


_PAIR = re.compile(r'"(\w+)"\s*:\s*("(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?|true|false|null)')


def salvage_json(text: str) -> dict:
    """A reply that is almost JSON (an unescaped quote mid-string, cut off at the token limit) still carries most fields.
    Keep the simple top-level ones that parse; the caller's coercion fills in the rest. Lists are left out on purpose."""
    out: dict = {}
    for k, v in _PAIR.findall(text):
        if k in out:
            continue
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            continue
    return out if len(out) >= 2 else {}


async def ping(llm) -> bool:
    """Is the model reachable right now? Cheap: lists models, no generation."""
    if not isinstance(llm, OpenAICompatLLM):
        return True
    try:
        r = await llm.http.get(f"{llm.base}/models", timeout=httpx.Timeout(6, connect=4))
        return r.status_code == 200
    except httpx.HTTPError:
        return False


BACKGROUND_TASKS = {"evaluate", "rewrite"}


class OpenAICompatLLM:
    def __init__(self, base_url: str, api_key: str, model: str):
        self.name = f"{model}"
        self.base = base_url.rstrip("/")
        self.model = model
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=8), headers=headers, limits=httpx.Limits(max_keepalive_connections=40))
        # One GPU serves a few requests at a time. A candidate waiting for Maya must never queue behind a finished
        # interview being scored, so work nobody is waiting on gets a fixed, small share of the model.
        self._bg = asyncio.Semaphore(max(1, get_settings().llm_background_slots))
        self.inflight = {"live": 0, "interactive": 0, "background": 0}
        self.waiting_background = 0

    @staticmethod
    def lane(task: str) -> str:
        return "live" if task == "assess" else "background" if task in BACKGROUND_TASKS else "interactive"

    def _body(self, system: str, user: str, temperature: float, max_tokens: int, stream: bool, json_mode: bool) -> dict:
        body = {
            "model": self.model, "temperature": temperature, "max_tokens": max_tokens, "stream": stream,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "chat_template_kwargs": {"enable_thinking": False},   # Evon/Qwen-style servers; ignored elsewhere
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    async def json(self, task, system, user, *, temperature=0.2, max_tokens=1200, hint=None, timeout: float = 180, attempts: int = 3) -> dict:
        lane = self.lane(task)
        if lane != "background":
            return await self._counted(lane, self._json(task, system, user, temperature, max_tokens, timeout, attempts))
        self.waiting_background += 1
        acquired = False
        try:
            await self._bg.acquire()
            acquired = True
        finally:
            self.waiting_background -= 1         # also when cancelled while queued
        try:
            return await self._counted(lane, self._json(task, system, user, temperature, max_tokens, timeout, attempts))
        finally:
            if acquired:
                self._bg.release()

    async def _counted(self, lane: str, coro):
        self.inflight[lane] += 1
        try:
            return await coro
        finally:
            self.inflight[lane] -= 1

    async def _json(self, task, system, user, temperature, max_tokens, timeout, attempts) -> dict:
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                r = await self.http.post(f"{self.base}/chat/completions", json=self._body(system, user, temperature, max_tokens, False, True),
                                         timeout=httpx.Timeout(timeout, connect=8))
                if r.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(0.5 * 2**attempt)
                    continue
                if r.status_code != 200:
                    raise LLMError(f"LLM HTTP {r.status_code}: {r.text[:200]}")
                # The per-answer read is time-boxed to one attempt, so a nearly-valid reply is salvaged instead of wasted.
                return parse_json(r.json()["choices"][0]["message"].get("content") or "", salvage=task == "assess")
            except (httpx.HTTPError, LLMError) as e:
                last = e
                await asyncio.sleep(0.3 * 2**attempt)
        raise LLMError(f"LLM json failed after retries: {last}")

    async def stream(self, task, system, user, *, temperature=0.6, max_tokens=220, hint=None) -> AsyncIterator[str]:
        async with self.http.stream("POST", f"{self.base}/chat/completions", json=self._body(system, user, temperature, max_tokens, True, False)) as r:
            if r.status_code != 200:
                raise LLMError(f"LLM HTTP {r.status_code}: {(await r.aread())[:200]!r}")
            in_think = False
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0]["delta"].get("content") or ""
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue
                if "<think>" in delta:
                    in_think = True
                if in_think:
                    if "</think>" in delta:
                        in_think = False
                        delta = delta.split("</think>", 1)[1]
                    else:
                        continue
                if delta:
                    yield delta


# ---------------------------------------------------------------------------------------------------------------
class FakeLLM:
    """Deterministic, instant, no credits. Good enough to exercise every code path and run the load simulator."""
    name = "fake-llm"

    def __init__(self, delay: float = 0.05):
        self.delay = delay

    async def json(self, task, system, user, *, temperature=0.2, max_tokens=1200, hint=None, timeout: float = 180, attempts: int = 3) -> dict:
        await asyncio.sleep(self.delay)
        h = hint or {}
        if task == "assess":
            return _fake_assess(h.get("answer", ""))
        if task == "plan":
            return _fake_plan(h.get("title", "the role"), h.get("criteria", []), h.get("duration_min", 15))
        if task == "criteria":
            return _fake_criteria(h.get("title", "the role"))
        if task == "evaluate":
            return _fake_evaluate(h)
        if task == "rewrite":
            return {"text": _fake_rewrite(h.get("style", ""), h.get("text", ""))}
        if task == "resume":
            from ..resume import heuristic_profile
            return {k: v for k, v in heuristic_profile(h.get("resume", "")).items() if k != "method"}
        if task == "tailor":
            return {}          # offline: the fixed template anchors the question on the resume line instead
        return {}

    async def stream(self, task, system, user, *, temperature=0.6, max_tokens=220, hint=None) -> AsyncIterator[str]:
        await asyncio.sleep(self.delay)
        text = _fake_compose(hint or {})
        for tok in re.findall(r"\S+\s*", text):
            await asyncio.sleep(0.004)
            yield tok


_STOP = {"the", "a", "an", "and", "to", "of", "in", "it", "is", "i", "we", "was", "that", "for", "on", "with", "my", "our", "so", "then", "but", "as"}


def _fake_assess(answer: str) -> dict:
    words = answer.split()
    has_num = bool(re.search(r"\d", answer))
    has_why = bool(re.search(r"\b(because|so that|which meant|trade-?off|instead|decided)\b", answer, re.I))
    has_own = bool(re.search(r"\bI (built|led|designed|wrote|decided|fixed|chose|owned|implemented|shipped)\b", answer, re.I))
    score = (len(words) >= 25) + has_num + has_why + has_own
    quality = 0 if len(words) < 4 else 1 if score <= 1 else 2 if score <= 3 else 3
    gaps = []
    if not has_num:
        gaps.append("a concrete number or outcome")
    if not has_own:
        gaps.append("what they personally did versus the team")
    if not has_why:
        gaps.append("why they chose that approach")
    claim = next((s for s in re.split(r"(?<=[.!?])\s+", answer) if len(s.split()) > 6), "")
    claims = []
    m = re.search(r"team of (\w+)|(\w+) (?:engineers|people) on the team", answer, re.I)
    if m:
        claims.append({"key": "team_size", "value": m.group(1) or m.group(2), "project": "", "quote": m.group(0)})
    if re.search(r"\b(alone|by myself|on my own|single-?handedly)\b", answer, re.I):
        q = re.search(r"[^.]*\b(alone|by myself|on my own|single-?handedly)\b[^.]*", answer, re.I).group(0).strip()
        claims.append({"key": "team_size", "value": "1 (alone)", "project": "", "quote": q})
    m = re.search(r"(\d+(?:\.\d+)?)\s*(ms|milliseconds|seconds|percent|%|users|requests)", answer, re.I)
    if m:
        q = re.search(r"[^.]*" + re.escape(m.group(0)) + r"[^.]*", answer).group(0).strip()
        claims.append({"key": "latency" if m.group(2).lower() in ("ms", "milliseconds", "seconds") else "outcome_metric", "value": m.group(0), "project": "", "quote": q})
    nums = re.search(r"(\d+(?:\.\d+)?)\s*(ms|milliseconds|percent|%)", answer)
    gap_probe = {"a concrete number or outcome": "What was the measurable result of that?",
                 "what they personally did versus the team": "What did you personally build there?",
                 "why they chose that approach": "Why did you pick that approach?"}
    detail = next((c["value"] for c in claims if c["key"] != "team_size"), "")
    return {"ack": f"Okay, {detail}." if detail else ("Okay, I follow." if len(words) > 8 else ""),
            "probe": gap_probe.get(gaps[0], "Could you give me a specific example?") if gaps else "What would you do differently next time?",
            "readback": f"So that was {nums.group(0)}?" if nums else "",
            "claims": claims, "quality": quality, "gaps": gaps, "claim": claim[:140], "off_topic": False, "asks_clarification": False,
            "wants_to_stop": bool(re.search(r"\b(end the interview|i want to stop|stop the interview)\b", answer, re.I))}


def _fake_criteria(title: str) -> dict:
    base = [("Technical depth", "Explains how things work and why, with specifics.", 3, True),
            ("Problem solving", "Breaks down an ambiguous problem and weighs trade-offs.", 3, True),
            ("Ownership", "Describes their own contribution and results, not just the team's.", 2, False),
            ("Communication", "Clear, structured, concise answers.", 1, False)]
    return {"criteria": [{"name": n, "description": d, "weight": w, "must_have": m} for n, d, w, m in base]}


def _fake_plan(title: str, criteria: list, duration_min: int) -> dict:
    qs = {
        "technical": "Tell me about a system you built recently for {t}. What did it do and which parts did you design yourself?",
        "problem": "Describe a hard problem you had to debug or untangle. How did you narrow it down?",
        "owner": "Tell me about a decision you made that others disagreed with. What happened?",
        "comm": "Explain a technical concept you know well to someone new to it, as if I were that person.",
    }
    items = []
    for i, c in enumerate(criteria):
        key = ["technical", "problem", "owner", "comm"][i % 4]
        items.append({"criterion_id": c["id"], "question": qs[key].format(t=title), "simple": "In simple words: " + qs[key].format(t=title),
                      "probe_hints": ["specific numbers", "trade-offs considered", "own contribution"]})
    return {"questions": items}


def _fake_compose(h: dict) -> str:
    act = h.get("act", "next")
    q = h.get("question", "")
    claim = (h.get("claim") or "").strip()
    ack = f"Thanks, that helps. " if not claim else "Okay, I follow. "
    if act == "open":
        return f"Hi, I'm Maya, an AI interviewer. This is a short conversation about the {h.get('title', 'role')} role, and I'll keep it to about {h.get('minutes', 15)} minutes. {q}"
    if act == "probe":
        gap = (h.get("gaps") or ["a bit more detail"])[0]
        return f"{ack}Could you go a little deeper on {gap}?"
    if act == "next":
        return f"{ack}Let's move on. {q}"
    if act == "clarify":
        return f"Of course. Let me put it another way. {q}"
    if act == "redirect":
        return f"I can only ask the interview questions, so let's stay on those. {q}"
    if act == "nudge":
        return "Take your time. I'm still here, whenever you're ready."
    if act == "readback":
        return f"Just to check I heard that right: {claim.rstrip('.')}?"
    if act == "contradiction":
        return f"Help me square two things. {claim} Which is closer?"
    if act == "wrap":
        return "That's all the time I have, and thank you, this was really helpful. The hiring team will review our conversation and be in touch. You can close this window now."
    return q or "Could you say a little more?"


def _fake_evaluate(h: dict) -> dict:
    turns = h.get("candidate_turns", [])
    nxt = {"a concrete number or outcome": "a measurable result", "what they personally did versus the team": "their own contribution, separate from the team's",
           "why they chose that approach": "the reasoning or trade-off behind the choice"}
    out = []
    for c in h.get("criteria", []):
        mine = [t for t in turns if t.get("criterion_id") == c["id"]] or turns
        best = max(mine, key=lambda t: len(t["text"]), default=None)
        if not best or len(best["text"].split()) < 12:
            out.append({"criterion_id": c["id"], "score": None, "rationale": "Not enough substantive answer to judge.", "evidence": []})
            continue
        a = _fake_assess(" ".join(t["text"] for t in mine))
        sent = sorted(re.split(r"(?<=[.!?])\s+", best["text"]), key=len, reverse=True)[0]
        score = 1 + a["quality"]
        anchor = (c.get("anchors") or {}).get(str(score), "")
        out.append({"criterion_id": c["id"], "score": score, "rationale": f"Meets level {score}: {anchor}".strip(),
                    "missing": ("To reach the next level: " + "; ".join(nxt.get(g, g) for g in a["gaps"]) + ".") if a["gaps"] and score < 4 else "",
                    "evidence": [{"turn_id": best["id"], "quote": sent[:200]}]})
    return {"criteria": out, "summary": "Offline evaluation by rules (the language model was not available for this run).", "concerns": []}


def _fake_rewrite(style: str, text: str) -> str:
    if style == "hollow":
        keep = [s for s in re.split(r"(?<=[.!?])\s+", text) if not re.search(r"\d|\bI\b|because", s)]
        return " ".join(keep) or "It was a good project and it went well overall."
    if style == "hesitant":
        parts = re.split(r"(?<=[.!?])\s+", text)
        hedge = ["Um, I think ", "Uh, so, ", "And, maybe, ", "I mean, "]
        out = []
        for i, p in enumerate(parts):
            w = p.split()
            if len(w) > 3:
                w[0] = (w[0] + ", " + w[0].lower())       # a false start: "We, we moved"
            out.append(hedge[i % len(hedge)] + " ".join(w)[:1].lower() + " ".join(w)[1:])
        return " ".join(out).replace(", ", ", uh, ", 2)
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", text) if x]
    if style == "polish":
        return "Absolutely. To put it simply: " + " ".join(reversed(sentences)) + " That is the whole story."
    if style == "register":
        return "Dekho, maine jo kiya tha woh yeh hai. " + " ".join(reversed(sentences)) + " Basically wahi kiya tha, aur result bhi aaya."
    return text


def make_llm() -> LLM:
    s = get_settings()
    base, key, model = s.llm_base_url, s.llm_api_key, s.llm_model
    if not (base and model) and s.evon_base_url:
        base, key, model = s.evon_base_url, s.evon_api_key, s.evon_model
    if s.llm_provider == "fake" or (s.llm_provider == "auto" and not (base and model)):
        return FakeLLM()
    return OpenAICompatLLM(base, key, model)
