import asyncio
from types import SimpleNamespace as NS

import httpx

from conftest import Cand, make_interview

READ = ("I designed the reconciliation service end to end, choosing Kafka for ordered events and PostgreSQL for the ledger, "
        "then I added idempotency keys on every payment id so retries could never double count, built contract tests "
        "between the ledger and the payment service, and set alerts on the mismatch rate, which fell by forty percent "
        "in the first quarter while settlement time dropped from six hours to twelve minutes across every merchant region.")


def test_integrity_notes_are_evidence_with_an_innocent_reading():
    from app.integrity import analyze, looks_read
    assert looks_read(READ, 0.4) and not looks_read(READ, 3.0) and not looks_read("Um, " + READ, 0.4)
    turns = [NS(id="a", role="candidate", text=READ, started_s=40.0, topic_id="t1", assessment={"quality": 4}),
             NS(id="b", role="candidate", text="It was good, we used best practices.", started_s=80.0, topic_id="t1", assessment={"quality": 1}),
             NS(id="c", role="candidate", text="Furthermore, I leverage a holistic, seamless approach. Firstly I plan, secondly I build.",
                started_s=120.0, topic_id="t2", assessment={"quality": 2})]
    state = {"answer_meta": {"a": {"lead_s": 0.4}}, "integrity_events": [{"kind": "tab_away", "ms": 12000, "at_s": 70.0}],
             "own_words": {"at_s": 41.0, "result": "weak"}, "contradictions": [{}]}
    kinds = {x["kind"] for x in analyze(turns, state, ["manipulation_attempt"])}
    assert kinds == {"tab_away", "read_aloud", "scripted_style", "depth_drop", "own_words", "inconsistency", "instruction"}
    assert all(x["innocent"] for x in analyze(turns, state, []))
    assert analyze([NS(id="z", role="candidate", text="I built it and it worked.", started_s=5.0, topic_id="t1", assessment={})], {}, []) == []


async def test_leaving_the_tab_is_noted_for_the_reviewer(server):
    iv, tok = await make_interview(server)
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    await c.ws.send('{"t":"integrity","kind":"tab_away","ms":9000}')
    await c.ws.send('{"t":"integrity","kind":"keylogger","ms":5}')          # unknown kinds are ignored
    await asyncio.sleep(6)                                                    # the state is saved every few seconds
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=30) as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        notes = (await h.get(f"/api/sessions/{sid}/review")).json()["session"]["integrity"]
    assert [x["kind"] for x in notes] == ["tab_away"] and "9 s" in notes[0]["text"]
    await c.close()


async def test_an_answer_that_sounds_read_gets_an_own_words_follow_up(server):
    iv, tok = await make_interview(server)
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    await c.say(READ)                                    # starts the instant Maya finishes, long, no hesitation
    await c.wait(lambda: len(c.of("ai_done")) >= 2, 30)
    start = c.of("ai_start")[1]
    said = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == start["utt"])
    if start["act"] in ("probe", "readback"):
        assert "in your own words" in said
    await asyncio.sleep(6)
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=30) as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        kinds = [x["kind"] for x in (await h.get(f"/api/sessions/{sid}/review")).json()["session"]["integrity"]]
    assert "read_aloud" in kinds, (start["act"], said, kinds)
    await c.close()
