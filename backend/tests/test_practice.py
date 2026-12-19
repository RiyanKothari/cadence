import asyncio

import httpx

from conftest import Cand
from test_e2e import run_to_end
from tools.seed_demo import SAMPLE_RESUME


async def test_a_candidate_sets_up_and_takes_a_practice_interview(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=120) as h:
        r = await h.post("/api/practice", data={
            "name": "Priya Sharma", "role": "Backend Engineer Intern", "language": "en-IN", "minutes": "10", "focus": "technical",
            "job_text": "We need a backend intern comfortable with Python, PostgreSQL and Kafka.\nYou will build payment services.",
            "degree": "B.Tech Computer Science", "institution": "IIT Delhi", "year": "2027", "score": "8.9 CGPA",
            "resume_text": SAMPLE_RESUME})
        assert r.status_code == 200, r.text
        tok = r.json()["token"]
        for _ in range(120):
            info = (await h.get(f"/api/s/{tok}")).json()
            if info["resume_status"] in ("ready", "failed"):
                break
            await asyncio.sleep(0.25)
        assert info["practice"] is True and info["resume_status"] == "ready"
        assert (await h.get("/api/interviews")).json() == [] or all(i["kind"] != "practice" for i in (await h.get("/api/interviews")).json())
        await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
    c = Cand(server, tok)
    await c.connect()
    await c.wait(lambda: c.of("ai_done"), 20)
    opening = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == c.of("ai_start")[0]["utt"])
    assert "introduce yourself" in opening and "IIT Delhi" in opening          # the introduction comes first, from their academics
    await c.ws.send('{"t":"playback_done","utt":"%s"}' % c.of("ai_done")[0]["utt"])
    await run_to_end(c)
    await c.close()
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=60) as h:
        for _ in range(120):
            rep = (await h.get(f"/api/s/{tok}/receipt")).json()["practice"]
            if rep["status"] == "ready":
                break
            await asyncio.sleep(0.25)
        assert rep["status"] == "ready" and rep["criteria"] and rep["criteria"][0]["score"] is not None or rep["criteria"]
        assert rep["talking_points"] and any(p["kind"] == "project" for p in rep["talking_points"])
        assert rep["delivery"]["answers"] > 0 and "words_per_min" in rep["delivery"]


async def test_practice_setup_is_validated(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=60) as h:
        base = {"name": "Priya", "role": "Data Analyst", "resume_text": SAMPLE_RESUME}
        assert (await h.post("/api/practice", data={**base, "resume_text": ""})).status_code == 422
        assert (await h.post("/api/practice", data={**base, "name": "123"})).status_code == 422
        assert (await h.post("/api/practice", data={**base, "language": "fr-FR"})).status_code == 422


def test_talking_points_and_delivery_are_measured():
    from types import SimpleNamespace as NS
    from app.practice import delivery, talking_points, tips
    profile = {"projects": [{"name": "CampusRide", "tech": ["React"], "metrics": ["1200 students"], "quote": "Designed CampusRide"},
                            {"name": "Ledger migration", "tech": ["Kafka"], "metrics": [], "quote": "migrate the ledger"}],
               "skills": ["Python", "Kafka"]}
    answers = ["Um, so I built CampusRide, a carpool app, basically for students.", "We used Python, and um we, like, shipped it."]
    pts = talking_points(profile, {}, "Python and Kafka", answers)
    ride = next(p for p in pts if p["label"] == "CampusRide")
    assert ride["mentioned"] and not ride["with_specifics"]
    assert not next(p for p in pts if p["label"] == "Ledger migration")["mentioned"]
    d = delivery([NS(role="candidate", text=a, duration_s=6.0, assessment={}) for a in answers], "en-IN")
    assert d["fillers_per_100_words"] > 4 and d["answers_with_a_result"] == 0
    t = " ".join(tips(d, pts, "en-IN"))
    assert "filler" in t and "Ledger migration" in t


async def test_practice_consent_says_practice_not_hiring(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=60) as h:
        tok = (await h.post("/api/practice", data={"name": "Priya", "role": "Data Analyst", "resume_text": SAMPLE_RESUME})).json()["token"]
        c = (await h.get(f"/api/s/{tok}")).json()["consent"]
        assert c["version"].endswith("-practice") and not any("hiring team reviews" in x for x in c["text"])
        assert (await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": c["version"].replace("-practice", "")})).status_code == 400


def test_fixes_from_simulated_practice_runs():
    from types import SimpleNamespace as NS
    from app.agent import roleqa
    from app.agent.script import render
    from app.resume import valid_tailored, template_question
    assert roleqa.is_done("नहीं, धन्यवाद।") and roleqa.is_done("जी नहीं") and roleqa.is_done("No, that's all.")
    proj = {"name": "payment reconciliation service", "tech": ["PostgreSQL"]}
    eng = "Thinking of your payment reconciliation service, how did you design the PostgreSQL schema?"
    assert valid_tailored(eng, proj, "en-IN") and not valid_tailored(eng, proj, "hi-IN")
    q = template_question({"question": "बताइए आपने कोई ऐसा टेस्ट लिखा जिससे बग पकड़ा गया?"}, {"name": "CampusRide"}, "hi-IN")
    assert q.count("बताइए") == 1
    ack = NS(act="probe", answer="The crashes stopped, and memory stayed flat at about 600 megabytes.", question="", claim="", gaps=[], reason="",
             assessment={"ack": "Memory stayed flat at about 600 megab, got it.", "probe": "What did you change first?"})
    assert render(ack, lang="en-IN")[0] == "Memory stayed flat at about 600 megabytes, got it."
    wrap = NS(act="wrap", answer="", question="", claim="", gaps=[], reason="", assessment={})
    assert "hiring team" in render(wrap, lang="en-IN")[0] and "hiring team" not in render(wrap, lang="en-IN", practice=True)[0]
    assert "हायरिंग" not in render(wrap, lang="hi-IN", practice=True)[0]
