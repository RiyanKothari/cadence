"""When the model cannot be reached, Maya still reads answers for substance and cross-questions from the candidate's own words."""
from app.agent import fallback
from app.agent.brain import Brain, apply_directive
from app.agent.plan import initial_state
from app.agent.script import T, generic_probe, probe_kind_of, render
from app.providers.llm import LLMError


class Down:
    name = "down"

    async def json(self, *a, **k):
        raise LLMError("unreachable")

    async def stream(self, *a, **k):
        raise LLMError("unreachable")
        yield ""


CRIT = [{"id": "c1", "name": "System design", "must_have": True, "weight": 3},
        {"id": "c2", "name": "Communication", "must_have": False, "weight": 1}]
PLAN = [{"id": "t0", "criterion_id": "c2", "intro": True, "question": "Tell me a little about yourself.", "min_s": 60, "budget_s": 120, "max_probes": 1},
        {"id": "t1", "criterion_id": "c1", "question": "Tell me about a backend system you designed that had to handle real load.",
         "min_s": 90, "budget_s": 300, "max_probes": 2}]


def test_short_specific_answer_is_not_called_vague():
    a = fallback.assess("We used Kafka and Postgres, it handled about 2000 requests per second and I cut p95 latency from 900 to 120 milliseconds by adding a cache.")
    assert a["quality"] >= 2 and a["degraded"]
    assert a["claims"][0]["quote"] == "it handled about 2000 requests per second"
    assert a["probe"] == "You mentioned 2000 requests per second. How did you measure that?"
    assert fallback.assess("We built a payments API.")["quality"] <= 1


def test_follow_ups_rotate_and_never_repeat_a_kind():
    a = fallback.assess("We built it with Redis, it was 40 percent faster.", asked=["measure"])
    assert a["probe"] == "You said we. What was your own part in that, specifically?"
    a = fallback.assess("I built it with Redis and it worked.", asked=["measure", "own"])
    assert a["probe"] == "Why Redis, rather than the alternatives?"
    first = generic_probe([], "en-IN")
    second = generic_probe([], "en-IN", avoid={probe_kind_of(first, "en-IN")})
    assert first != second and probe_kind_of(second, "en-IN")
    for lang in T:
        lines = set()
        used: set = set()
        for _ in range(4):
            line = generic_probe(["a concrete number or outcome"], lang, avoid=used)
            used.add(probe_kind_of(line, lang))
            lines.add(line)
        assert len(lines) == 4, lang


def test_introduction_is_not_chased_for_numbers():
    a = fallback.assess("I'm a backend engineer at a fintech startup and I mostly work on the payments service.", intro=True)
    assert a["quality"] == 2 and not a["gaps"] and not a["probe"]


async def test_interview_runs_on_with_the_model_down():
    b, st, t = Brain(Down()), initial_state(PLAN, CRIT), 0.0
    kw = dict(st=st, plan=PLAN, criteria=CRIT, budget=900, title="Backend Engineer")
    d = await b.decide(text="", kind="first", elapsed=t, **kw)
    apply_directive(st, d, t, PLAN)
    d = await b.decide(text="I'm a backend engineer at a fintech startup and I mostly work on the payments service.", elapsed=60, **kw)
    assert d.act == "next", d.reason                 # the introduction is enough; no "what was the measurable result?"
    apply_directive(st, d, 60, PLAN)
    d = await b.decide(text="We built a payments API with a team.", elapsed=120, turn_id="u2", seq=2, **kw)
    assert d.act == "probe"
    line = render(d, lang="en-IN")[-1]
    assert line == "You said we. What was your own part in that, specifically?"
    apply_directive(st, d, 120, PLAN)
    d = await b.decide(text="We mostly built it together, it went fine.", elapsed=180, turn_id="u3", seq=3, **kw)
    if d.act == "probe":
        assert render(d, lang="en-IN")[-1] != line    # a second "what was your own part" is never asked on one topic
