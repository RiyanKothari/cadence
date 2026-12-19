"""What candidates say AI interviews get wrong: no way to ask about the role, no human option, no idea what is
measured, no outcome, no allowance for speech differences. Each is a test."""
import httpx

from app.agent import roleqa
from conftest import Cand, make_interview
from test_e2e import LONG

FACTS = """The team is 6 engineers and reports to the head of platform.
The role is hybrid, three days a week in the Bengaluru office.
After this interview, shortlisted candidates have one live technical round within a week.
We use Python, FastAPI and PostgreSQL."""


def test_role_answers_come_only_from_the_recruiters_facts():
    assert "Bengaluru" in roleqa.answer("Is this remote or in an office?", FACTS)["answer"]
    assert "one live technical round" in roleqa.answer("What are the next steps after this?", FACTS)["answer"]
    assert "Python" in roleqa.answer("What tech stack do you use?", FACTS)["answer"]
    r = roleqa.answer("What's the salary for this?", FACTS)
    assert r["pay"] and not r["matched"]                       # pay is never guessed from an unrelated line
    assert not roleqa.answer("Do you sponsor visas?", FACTS)["matched"]
    assert roleqa.is_done("No, that's all, thanks") and not roleqa.is_done("Yes, what about the team?")


async def answer_until_questions(c):
    n = 1
    for _ in range(14):
        last = c.of("ai_start")[-1]["act"]
        if last == "qa_invite" or c.of("ended"):
            return
        await c.say(LONG)
        n += 1
        await c.wait(lambda: len(c.of("ai_done")) >= n or c.of("ended"))
        await c.ws.send('{"t":"playback_done","utt":"%s"}' % c.of("ai_done")[-1]["utt"])


async def test_candidate_asks_about_the_role_and_gets_grounded_answers(server):
    iv, tok = await make_interview(server, duration_min=8, role_facts=FACTS)
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    await answer_until_questions(c)
    assert c.of("ai_start")[-1]["act"] == "qa_invite"
    n = len(c.of("ai_done"))
    await c.say("Is the role remote or in an office?")
    await c.wait(lambda: len(c.of("ai_done")) > n)
    said = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == c.of("ai_done")[-1]["utt"])
    assert "Bengaluru" in said and "Anything else" in said
    await c.ws.send('{"t":"playback_done","utt":"%s"}' % c.of("ai_done")[-1]["utt"])
    n = len(c.of("ai_done"))
    await c.say("And what is the salary range for this role?")
    await c.wait(lambda: len(c.of("ai_done")) > n)
    said = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == c.of("ai_done")[-1]["utt"])
    assert "hiring team" in said and c.of("ai_done")[-1]["wrap"]
    await c.close()
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        qs = (await h.get(f"/api/sessions/{sid}/review")).json()["session"]["candidate_questions"]
    assert [q["answered"] for q in qs] == [True, False]       # the recruiter sees which ones still need an answer


async def test_asking_for_a_human_is_honoured_and_recorded(server):
    iv, tok = await make_interview(server)
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    await c.say("Actually I would rather speak to a human interviewer if that's possible.")
    await c.wait(lambda: len(c.of("ai_start")) >= 2)
    assert c.of("ai_start")[1]["act"] == "human_ack"
    await c.wait(lambda: len(c.of("ai_done")) >= 2)
    await c.close()
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        rev = (await h.get(f"/api/sessions/{sid}/review")).json()
    assert rev["session"]["human_requested_at"] and "human_requested" not in rev["session"]["flags"]   # a preference, not an integrity flag


async def test_consent_page_says_what_is_measured_and_accepts_accommodation(server):
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        iv = (await h.post("/api/interviews", json={"title": "Data Analyst", "duration_min": 10})).json()
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Ravi"})).json()["token"]
        info = (await h.get(f"/api/s/{tok}")).json()
        assert info["assessed_on"] and all(set(c) == {"name", "description"} for c in info["assessed_on"])
        await h.post(f"/api/s/{tok}/prefs", json={"accommodation": True})
        await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
        assert (await h.get(f"/api/s/{tok}")).json()["remaining_s"] == 10 * 60 * 1.25   # the page shows the time the candidate really has
    c = Cand(server, tok)
    await c.connect()
    await c.wait(lambda: c.of("ready"))
    assert c.of("ready")[0]["budget_s"] == 10 * 60 * 1.25      # extra time, as asked
    await c.close()


async def test_candidate_hears_the_outcome_and_sees_their_evidence(server):
    from test_e2e import run_to_end
    iv, tok = await make_interview(server, duration_min=6)
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    await run_to_end(c)
    await c.close()
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        for _ in range(60):
            ev = (await h.get(f"/api/sessions/{sid}/review")).json()["evaluation"]
            if ev and ev["status"] == "done":
                break
            import asyncio
            await asyncio.sleep(0.5)
        r = (await h.get(f"/api/s/{tok}/receipt")).json()
        assert r["outcome"] is None and not r["feedback"]          # nothing until a person decides
        await h.post(f"/api/sessions/{sid}/decision", json={"decision": "advance", "candidate_message": "We'd like to meet you for a live round.", "share_feedback": True})
        r = (await h.get(f"/api/s/{tok}/receipt")).json()
    assert r["outcome"] == "moving forward" and "live round" in r["message"]
    assert r["feedback"] and all("score" not in x for x in r["feedback"]) and any(x["your_words"] for x in r["feedback"])
    import re
    assert not any(re.search(r"\blevel \d|\bscored?\b|/4", x["note"] + x["stronger"], re.I) for x in r["feedback"])   # explains, never grades


async def test_a_statement_at_question_time_is_not_logged_as_a_question():
    from app.agent.brain import Brain
    st = {"qa": True, "qa_n": 0, "order": [], "probes": 0}
    d = Brain._qa(st, "Adding the index took p95 from 800 milliseconds to 90, so we never needed the rewrite.", "")
    assert d.assessment.get("statement") and not st.get("candidate_questions")
    d = Brain._qa(st, "Is the role hybrid or remote?", "The role is hybrid.")
    assert not d.assessment.get("statement") and st["candidate_questions"][0]["answered"]


async def test_a_name_must_be_a_name(server):
    import httpx
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 10})).json()
        for bad in ["   ", "1234", "<>"]:
            assert (await h.post(f"/api/join/{iv['slug']}", json={"name": bad})).status_code == 422
        for good, kept in [("  Asha   Rao ", "Asha Rao"), ("आशा राव", "आशा राव"), ("D'Souza-Pinto", "D'Souza-Pinto"), ("<b>Asha</b>", "Asha")]:
            tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": good})).json()["token"]
            assert (await h.get(f"/api/s/{tok}")).json()["name"].startswith(kept.split()[0])


async def test_practice_shows_what_maya_hears_and_keeps_nothing(server):
    from app.providers.speech import FakeSTT
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 10})).json()
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Asha"})).json()["token"]
        pcm = FakeSTT.pack("hello I am Asha", 2.0)
        assert (await h.post(f"/api/s/{tok}/hear", content=pcm)).status_code == 409          # not before consent
        v = (await h.get(f"/api/s/{tok}")).json()["consent"]["version"]
        await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": v})
        r = (await h.post(f"/api/s/{tok}/hear", content=pcm)).json()
        assert "hello I am Asha" in r["text"] and r["tries_left"] == 2
        await h.post(f"/api/s/{tok}/hear", content=pcm)
        await h.post(f"/api/s/{tok}/hear", content=pcm)
        assert (await h.post(f"/api/s/{tok}/hear", content=pcm)).status_code == 429           # three tries, to spare credits
        assert (await h.post(f"/api/s/{tok}/hear", content=b"x" * 400000)).status_code in (400, 429)
        rec = (await h.get(f"/api/s/{tok}/receipt")).json()
        assert rec["answers"] == 0 and not rec["transcript"]                                  # nothing was kept
