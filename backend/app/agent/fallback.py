"""How Maya reads an answer when the model cannot be reached.

The interview must not get worse in a way the candidate can hear just because the model is slow or down. A length
rule ("35 words or more is adequate") called a tight, specific answer vague and asked the same generic follow-up
again and again. This reads what makes an answer specific instead (a number with a unit, something the candidate
says they did themselves, a reason, a named tool) and builds the follow-up from the candidate's own words:
"You mentioned 120 milliseconds. How did you measure that?"

Everything here is a heuristic and is marked `degraded`, so the review page says the turn was read without the model.
"""
from __future__ import annotations

import re

_NUM_UNIT = re.compile(
    r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*(%|percent|per ?cent|ms|milliseconds?|seconds?|secs?|minutes?|mins?|hours?|days?|weeks?|months?|"
    r"years?|x|times|users?|customers?|requests?(?: per second)?|rps|qps|tps|transactions?|orders?|calls?|records?|rows?|"
    r"gb|mb|tb|k|lakhs?|crores?|rupees|dollars|engineers?|people|servers?|nodes?|pods?|services?)\b", re.I)
_OWN_EN = re.compile(
    r"\bI (?:personally |myself |then |also |first )?(built|led|designed|wrote|decided|fixed|chose|owned|implemented|shipped|"
    r"cut|reduced|added|migrated|rewrote|found|debugged|traced|rolled|profiled|measured|automated|proposed|refactored|"
    r"set up|introduced|replaced|tuned|optimi[sz]ed|created|launched|negotiated|convinced|mentored|ran|handled|resolved|"
    r"wrote|deployed|tested|analy[sz]ed|identified|investigated)\b", re.I)
_OWN_HI = re.compile(r"मैंने|मैने|मैं खुद|खुद")
_WHY_EN = re.compile(r"\b(because|so that|which meant|trade-?offs?|instead of|rather than|decided|the reason|since|to avoid|by (?:\w+ing))\b", re.I)
_WHY_HI = re.compile(r"क्योंकि|इसलिए|ताकि|बजाय|वजह")
_WE = re.compile(r"\b(we|our team|the team)\b", re.I)
_TECH = re.compile(
    r"\b(Kafka|Postgres(?:QL)?|MySQL|Mongo(?:DB)?|Redis|Elasticsearch|Cassandra|DynamoDB|S3|Kubernetes|Docker|Terraform|"
    r"React|Next\.?js|Node(?:\.js)?|Django|FastAPI|Flask|Spring|Go|Golang|Rust|Java|Python|TypeScript|GraphQL|gRPC|REST|"
    r"RabbitMQ|SQS|Lambda|Airflow|Spark|Snowflake|BigQuery|Tableau|Power BI|Excel|SQL|Grafana|Prometheus|Datadog|"
    r"PyTorch|TensorFlow|LangGraph|Salesforce|SAP|Jira|Figma)\b")


def _around(m: re.Match, text: str) -> str:
    """The clause the match sits in ("it handled about 2000 requests per second"), short enough to read back and
    checkable against what was said."""
    start = max([text.rfind(x, 0, m.start()) for x in (".", "?", "!", ",", ";")] + [-1]) + 1
    ends = [i for i in (text.find(x, m.end()) for x in (".", "?", "!", ",", ";")) if i != -1]
    clause = text[start:min(ends) if ends else len(text)]
    clause = re.split(r"\b(?:and|but|so|then)\b", clause[:m.start() - start], flags=re.I)[-1] + clause[m.start() - start:]
    head, tail = clause[:clause.find(m.group(0)) + len(m.group(0))], clause[clause.find(m.group(0)) + len(m.group(0)):]
    tail = re.split(r"\b(?:and|but|so|then|which|by)\b", tail, flags=re.I)[0]
    return " ".join((head + tail).split()[:14]).strip(" ,")


def assess(answer: str, lang: str = "en-IN", asked: list[str] | None = None, intro: bool = False) -> dict:
    """A model-free reading of one answer: quality 0-3, what is missing, claims worth keeping, and one follow-up."""
    asked = asked or []
    words = answer.split()
    n = len(words)
    en = lang == "en-IN"
    num = _NUM_UNIT.search(answer)
    digits = bool(re.search(r"\d", answer))
    own = bool((_OWN_EN if en else _OWN_HI).search(answer)) or (not en and bool(_OWN_EN.search(answer)))
    why = bool((_WHY_EN if en else _WHY_HI).search(answer)) or (not en and bool(_WHY_EN.search(answer)))
    tech = _TECH.search(answer) if en else None
    we_only = en and bool(_WE.search(answer)) and not own
    score = (n >= 25) + (n >= 60) + digits + own + why + bool(tech)
    quality = 0 if n < 4 else 1 if score <= 1 else 2 if score <= 3 else 3
    if intro:
        # "Tell me about yourself" has no measurable result to chase: a real answer of a sentence or two is enough.
        return {"quality": 0 if n < 4 else 1 if n < 12 else 2, "gaps": [], "claims": [], "claim": "", "probe": "", "probe_kind": "",
                "ack": "", "readback": "", "degraded": True}
    gaps = []
    if not digits:
        gaps.append("a concrete number or outcome")
    if not own:
        gaps.append("what they personally did versus the team")
    if not why:
        gaps.append("why they chose that approach")

    claims = []
    if num:
        unit = num.group(2).lower()
        key = "latency" if re.match(r"ms|milli|sec", unit) else "scale" if re.match(r"user|customer|request|rps|qps|tps|transaction|order|call|record|row", unit) else "outcome_metric"
        claims.append({"key": key, "value": num.group(0), "project": "", "quote": _around(num, answer)})

    # The follow-up: grounded in the candidate's own words where we can be sure of them (English, where the
    # pattern knows the grammar), and never the same kind of question twice on one topic.
    probe, kind = "", ""
    if en:
        if num and "measure" not in asked:
            probe, kind = f"You mentioned {num.group(0)}. How did you measure that?", "measure"
        elif we_only and "own" not in asked:
            probe, kind = "You said we. What was your own part in that, specifically?", "own"
        elif tech and not why and "why" not in asked:
            probe, kind = f"Why {tech.group(0)}, rather than the alternatives?", "why"
    return {"quality": quality, "gaps": gaps[:2], "claims": claims, "claim": claims[0]["quote"] if claims else "",
            "probe": probe, "probe_kind": kind, "ack": "", "readback": "", "degraded": True}
