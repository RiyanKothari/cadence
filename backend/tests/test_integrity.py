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


def test_proctoring_events_become_notes_with_thresholds():
    from app.integrity import proctor_notes, timeline
    st = {"integrity_events": [{"kind": "looking_down", "ms": 3000, "at_s": 30}, {"kind": "looking_down", "ms": 9000, "at_s": 95},
                               {"kind": "phone_seen", "at_s": 96}, {"kind": "looking_away", "ms": 3600, "at_s": 120},
                               {"kind": "virtual_camera", "detail": "OBS Virtual Camera", "at_s": 0}],
          "camera_stats": {"face_pct": 66, "attention_pct": 80}}
    notes = {n["kind"]: n for n in proctor_notes(st)}
    assert notes["looking_down"]["level"] == "notice" and "12 s in all" in notes["looking_down"]["text"]
    assert notes["looking_away"]["level"] == "info"                     # one short look away is not a pattern
    assert notes["phone_seen"]["level"] == "notice" and "OBS" in notes["virtual_camera"]["text"]
    assert notes["attention"]["level"] == "notice"
    assert [e["kind"] for e in timeline(st)["events"]][:2] == ["virtual_camera", "looking_down"]


async def test_camera_proctoring_is_disclosed_and_events_reach_the_review(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=30) as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 10, "languages": ["en-IN"]})).json()
        assert iv["proctoring"] == "camera"
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Asha"})).json()["token"]
        info = (await h.get(f"/api/s/{tok}")).json()
        assert info["proctoring"] == "camera" and any("camera" in x for x in info["consent"]["text"])
        assert (await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"].replace("-camera", "")})).status_code == 400
        await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    for m in ('{"t":"integrity","kind":"phone_seen"}', '{"t":"integrity","kind":"looking_down","ms":7000}',
              '{"t":"integrity","kind":"camera_stats","pct":91,"count":88}', '{"t":"integrity","kind":"looking_down","ms":"x"}'):
        await c.ws.send(m)
    await asyncio.sleep(6)
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=30) as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        rev = (await h.get(f"/api/sessions/{sid}/review")).json()["session"]
    assert rev["proctoring"]["camera"]["face_pct"] == 91
    assert {e["kind"] for e in rev["proctoring"]["events"]} == {"phone_seen", "looking_down"}
    assert {"phone_seen", "looking_down"} <= {x["kind"] for x in rev["integrity"]}
    await c.close()


async def test_a_candidate_can_opt_out_of_gaze_checks(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=30) as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 10, "languages": ["en-IN"]})).json()
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Asha"})).json()["token"]
        await h.post(f"/api/s/{tok}/prefs", json={"gaze_exempt": True})
        info = (await h.get(f"/api/s/{tok}")).json()
        assert info["gaze_exempt"] is True
        await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    await c.ws.send('{"t":"integrity","kind":"looking_down","ms":9000}')
    await c.ws.send('{"t":"integrity","kind":"phone_seen"}')
    await asyncio.sleep(6)
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=30) as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        p = (await h.get(f"/api/sessions/{sid}/review")).json()["session"]["proctoring"]
    assert p["gaze_exempt"] and [e["kind"] for e in p["events"]] == ["phone_seen"]   # who is in view is still checked
    await c.close()
