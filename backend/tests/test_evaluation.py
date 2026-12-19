from types import SimpleNamespace as NS

from app.agent.plan import normalize_criteria
from app.evaluation.evaluator import combine, recommend
from app.evaluation.evidence import quote_support

CR = normalize_criteria([{"name": "Depth", "weight": 4, "must_have": True}, {"name": "Owner", "weight": 2}])
INTERVIEW = NS(criteria=CR)
T1 = NS(id="t1", seq=1, text="I built the billing service and cut p95 latency from 900 to 120 milliseconds by caching invoices", started_s=30.0)
CANDS = {"t1": T1}


def sample(score, quote="cut p95 latency from 900 to 120 milliseconds", cid=None):
    return [{"criterion_id": cid or CR[0]["id"], "score": score, "rationale": "r", "evidence": [{"turn_id": "t1", "quote": quote}]}]


def test_quote_checks():
    assert quote_support("cut p95 latency from 900 to 120 milliseconds", T1.text) == 1.0
    assert quote_support("cut p95 latency from 900 to 120 millisecond", T1.text) > 0.85    # STT-style slip
    assert quote_support("I led a team of forty engineers across three countries", T1.text) < 0.5


def test_invented_quote_is_dropped_and_high_score_discarded():
    rows, qa = combine(INTERVIEW, [sample(4, "I led a team of forty engineers across three countries")], CANDS, {}, [])
    assert rows[0]["score"] is None and rows[0]["status"] == "unsupported"
    assert qa["quotes_dropped"] == 1 and qa["scores_discarded_unsupported"] == 1


def test_supported_score_keeps_verified_evidence_and_time_offset():
    rows, _ = combine(INTERVIEW, [sample(3)] * 3, CANDS, {}, [])
    assert rows[0]["score"] == 3 and rows[0]["confidence"] == "high"
    assert rows[0]["evidence"][0]["start_s"] == 30.0 and rows[0]["evidence"][0]["verified"]


def test_disagreement_lowers_confidence():
    rows, _ = combine(INTERVIEW, [sample(2), sample(3), sample(4)], CANDS, {}, [])
    assert rows[0]["score"] == 3 and rows[0]["confidence"] == "low"


def test_skipped_topic_is_not_a_penalty():
    plan = [{"id": "p2", "criterion_id": CR[1]["id"]}]
    rows, _ = combine(INTERVIEW, [sample(3)], CANDS, {"skipped": ["p2"]}, plan)
    assert rows[1]["status"] == "not_reached" and rows[1]["score"] is None


def _rows(*scores, conf="high"):
    return [{"score": s, "weight": 3, "must_have": i == 0, "confidence": conf} for i, s in enumerate(scores)]


def test_recommendation_is_computed_in_code():
    assert recommend(_rows(4, 3), 300, [])[0] == "advance"
    assert recommend(_rows(1, 3), 300, [])[0] == "reject"
    assert recommend(_rows(3, 2), 300, [])[0] == "review"
    assert recommend(_rows(4, 4), 20, [])[0] == "review"                           # too little speech
    assert recommend(_rows(4, 4, conf="low"), 300, [])[0] == "review"              # unstable scores
    rec, _, _, notes = recommend(_rows(4, 4), 300, ["manipulation_attempt"])
    assert rec == "review" and any("instruct" in n for n in notes)                 # cheating never helps, never auto-harms


def test_model_output_quirks_are_absorbed():
    T2 = NS(id="t2", seq=3, text="I wrote the retry logic myself because payments were duplicating", started_s=80.0)
    cands = {"t1": T1, "t2": T2}
    sample = [{"criterion_id": CR[0]["name"], "score": "3", "evidence": [
        {"turn_id": "t1", "quote": "I wrote the retry logic myself"},              # right words, wrong turn
        {"turn_id": "turn_id=t1", "quote": "“cut p95 latency from 900 to 120 milliseconds”"},
        "not a dict", {"turn_id": "t9", "quote": "invented words entirely here"}]}]
    rows, qa = combine(INTERVIEW, [sample], cands, {}, [])
    ev = rows[0]["evidence"]
    assert rows[0]["score"] == 3 and {e["turn_id"] for e in ev} == {"t1", "t2"}
    assert next(e for e in ev if e["turn_id"] == "t2")["start_s"] == 80.0
    assert qa["quotes_dropped"] == 2


async def test_a_criterion_every_sample_left_out_is_asked_again():
    from types import SimpleNamespace
    from app.agent.plan import DEFAULT_ANCHORS
    from app.evaluation import evaluator
    calls = []

    class Forgetful:
        name = "forgetful"
        async def json(self, task, system, user, **k):
            calls.append(user)
            only_c2 = "criterion_id=c1" not in user
            items = [{"criterion_id": "c2", "score": 3, "rationale": "owned it", "missing": "", "evidence": [{"turn_id": "u1", "quote": "the replay tool was mine"}]}]
            if not only_c2:
                items = [{"criterion_id": "c1", "score": 3, "rationale": "specific", "missing": "", "evidence": [{"turn_id": "u1", "quote": "I chose idempotent consumers"}]}]
            return {"criteria": items, "summary": "s", "concerns": []}
    crit = [{"id": c, "name": n, "description": "", "weight": 2, "must_have": False, "anchors": DEFAULT_ANCHORS} for c, n in (("c1", "Depth"), ("c2", "Ownership"))]
    iv = SimpleNamespace(title="x", criteria=crit, plan=[])
    turns = [SimpleNamespace(id="u0", seq=0, role="ai", text="q?", spoken_text="q?", interrupted=False, assessment={}, topic_id="", act="open", duration_s=1, started_s=0.0),
             SimpleNamespace(id="u1", seq=1, role="candidate", text="I chose idempotent consumers and the replay tool was mine, end to end.",
                             spoken_text="", interrupted=False, assessment={}, topic_id="", act="", duration_s=5, started_s=3.0)]
    res = await evaluator.score(Forgetful(), iv, turns, {}, [], k=3)
    assert {r["name"]: r["score"] for r in res["criteria"]} == {"Depth": 3, "Ownership": 3} and len(calls) == 6


def test_a_unanimous_one_is_confident_and_rejects():
    from app.evaluation.evaluator import combine, recommend
    from types import SimpleNamespace
    crit = [{"id": "c1", "name": "Depth", "weight": 3, "must_have": True}, {"id": "c2", "name": "Ownership", "weight": 2, "must_have": False}]
    iv = SimpleNamespace(criteria=crit)
    samples = [[{"criterion_id": "c1", "score": 1, "evidence": []}, {"criterion_id": "c2", "score": 1, "evidence": []}]] * 3
    rows, _ = combine(iv, samples, {}, {}, [])
    assert all(r["confidence"] == "high" for r in rows)
    assert recommend(rows, 300, [])[0] == "reject"


def test_a_topic_never_asked_is_not_scored_as_a_failure():
    # The candidate stopped after the first topic. The model, asked about every criterion, gives the others a 1.
    plan = [{"id": f"p{i}", "criterion_id": c["id"]} for i, c in enumerate(CR)]
    state = {"order": [p["id"] for p in plan], "covered": [], "current": "p0"}
    samples = [[{"criterion_id": c["id"], "score": 3 if i == 0 else 1, "rationale": "r",
                 "evidence": [{"turn_id": "t1", "quote": "cut p95 latency from 900 to 120 milliseconds"}] if i == 0 else []}
                for i, c in enumerate(CR)]] * 3
    rows, _ = combine(INTERVIEW, samples, CANDS, state, plan)
    assert rows[0]["score"] == 3
    assert all(r["score"] is None and r["status"] == "not_reached" for r in rows[1:])
    rec, *_ = recommend(rows, 200, [])
    assert rec != "reject"
