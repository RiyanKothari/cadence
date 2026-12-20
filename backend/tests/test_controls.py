"""Buttons the candidate can press instead of saying it, and their view of the experience afterwards."""
import asyncio

import httpx

from conftest import Cand, make_interview


async def test_repeat_and_moment_buttons(server):
    iv, tok = await make_interview(server)
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    question = c.of("ai_text")[-1]["text"]
    await c.ws.send('{"t":"control","action":"repeat"}')
    await c.wait(lambda: len(c.of("ai_start")) >= 2)
    assert c.of("ai_start")[1]["act"] == "repeat"
    await c.wait_ai_done(2)
    said = [m["text"] for m in c.of("ai_text")]
    assert said[-2] == "Of course. Here's the question again:" and said[-1] == question   # the same words, not a rewording
    await c.ws.send('{"t":"control","action":"moment"}')
    await c.wait(lambda: len(c.of("ai_start")) >= 3)
    assert c.of("ai_start")[2]["act"] == "moment"
    await c.wait_ai_done(3)
    await c.close()
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        rev = (await h.get(f"/api/sessions/{sid}/review")).json()
        assert rev["session"]["controls"] == {"repeat": 1, "moment": 1}


async def test_feedback_only_after_the_interview(server):
    iv, tok = await make_interview(server)
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        r = await h.post(f"/api/s/{tok}/feedback", json={"rating": 5})
        assert r.status_code == 409
        c = Cand(server, tok)
        await c.connect()
        await c.wait_ai_done(1)
        await c.ws.send('{"t":"end"}')
        await c.wait(lambda: bool(c.of("ended")))
        await c.close()
        for _ in range(40):
            if (await h.get(f"/api/s/{tok}")).json()["status"] in ("completed", "abandoned"):
                break
            await asyncio.sleep(0.1)
        r = await h.post(f"/api/s/{tok}/feedback", json={"rating": 4, "tags": ["clear_questions", "made_up"], "comment": "Good pace."})
        assert r.status_code == 200
        assert (await h.get(f"/api/s/{tok}")).json()["feedback_given"] is True
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        fb = (await h.get(f"/api/sessions/{sid}/review")).json()["session"]["feedback"]
        assert fb["rating"] == 4 and fb["tags"] == ["clear_questions"] and fb["comment"] == "Good pace."
        ops = (await h.get("/api/ops/summary")).json()["candidate_feedback"]
        assert ops["n"] == 1 and ops["avg"] == 4
        # The finished interview lands in the recruiter's queue, undecided, and leaves "to decide" once a person decides.
        row = next(x for x in (await h.get("/api/inbox")).json() if x["id"] == sid)
        assert row["role"] == iv["title"] and row["decision"] == ""
