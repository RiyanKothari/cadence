"""Resume in, personal interview out: extraction only keeps what the resume says, tailoring keeps the competency,
and the live interview asks the tailored questions and checks answers against the resume."""
import asyncio

import httpx

from app import resume as rz
from app.providers.llm import FakeLLM
from conftest import Cand, make_interview

RESUME = """Priya Sharma
Backend Engineer Intern, Razorleaf Payments (Jun 2026 - Nov 2026)
- Built a payment reconciliation service in Python and PostgreSQL that cut settlement mismatches by 40%
- Led a team of 4 engineers to migrate the ledger from cron jobs to Kafka streams
- Reduced invoice API p95 latency from 900 ms to 120 ms by caching hot accounts in Redis
Projects
- Designed CampusRide, a carpooling app in React and FastAPI used by 1200 students
Skills: Python, FastAPI, PostgreSQL, Kafka, Redis, React, Docker
"""


def test_extract_rejects_bad_files_and_keeps_text():
    assert "reconciliation" in rz.extract_text("cv.txt", RESUME.encode())
    for name, data in [("cv.exe", b"MZ" * 100), ("cv.txt", b"too short")]:
        try:
            rz.extract_text(name, data)
            assert False, name
        except rz.ResumeError:
            pass


def test_profile_keeps_only_what_the_resume_says():
    prof = rz.verify_profile({"projects": [{"name": "Recon", "quote": "Built a payment reconciliation service in Python and PostgreSQL"},
                                           {"name": "Invented", "quote": "Won the national hackathon with a quantum compiler"}],
                              "claims": [{"key": "team_size", "value": "4", "quote": "Led a team of 4 engineers"},
                                         {"key": "team_size", "value": "40", "quote": "Managed 40 people at Google"}],
                              "skills": ["Python", "Rust"]}, RESUME)
    assert [p["name"] for p in prof["projects"]] == ["Recon"] and len(prof["claims"]) == 1 and prof["skills"] == ["Python"]
    assert prof["unsupported_dropped"] == 2


async def test_tailoring_anchors_each_question_and_keeps_the_original():
    prof = await rz.build_profile(FakeLLM(), RESUME)
    assert len(prof["projects"]) >= 3 and any(c["key"] == "team_size" for c in prof["claims"])
    plan = [{"id": "t1", "criterion_id": "c1", "question": "Tell me about a system you designed. Which parts were yours?", "probe_hints": ["architecture"]},
            {"id": "t2", "criterion_id": "c2", "question": "Describe a hard bug or performance problem you solved. How did you narrow it down?", "probe_hints": ["latency"]}]
    crit = [{"id": "c1", "name": "Technical depth", "description": "design and architecture"}, {"id": "c2", "name": "Problem solving", "description": "debugging, performance, latency"}]
    t = await rz.tailor(FakeLLM(), plan, crit, prof, "en-IN")
    assert set(t) == {"t1", "t2"} and t["t1"]["anchor"] != t["t2"]["anchor"]           # spread across projects
    assert all(x["question"].endswith("?") and x["original"] and x["resume_line"] in RESUME for x in t.values())
    assert "latency" in t["t2"]["resume_line"].lower() or "900" in t["t2"]["resume_line"]   # the performance question gets the latency project
    assert not rz.valid_tailored("Great work on Recon! What did you do?", prof["projects"][0])   # praise is refused, template used instead


async def test_candidate_resume_shapes_the_live_interview(server):
    iv, tok = await make_interview(server, duration_min=10)
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        r = await h.post(f"/api/s/{tok}/resume", files={"file": ("priya.txt", RESUME.encode(), "text/plain")})
        assert r.status_code == 200, r.text
        for _ in range(40):
            info = (await h.get(f"/api/s/{tok}")).json()
            if info["resume_status"] == "ready":
                break
            await asyncio.sleep(0.2)
        assert info["resume_status"] == "ready" and info["resume_summary"]["tailored_topics"] >= 1
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    opening = " ".join(m["text"] for m in c.of("ai_text"))
    assert any(w in opening for w in ("reconciliation", "Kafka", "CampusRide", "latency", "invoice", "ledger")), opening
    # contradict the resume ("a team of 4") with "alone"
    await c.say("I built the ledger migration completely alone, nobody else worked on it, and I chose Kafka because cron jobs kept missing late payments.")
    await c.wait(lambda: len(c.of("ai_done")) >= 2)
    acts = [m["act"] for m in c.of("ai_start")]
    said = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == c.of("ai_start")[1]["utt"])
    assert acts[1] == "contradiction" and "resume" in said.lower(), (acts, said)
    await c.close()
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        rev = (await h.get(f"/api/sessions/{sid}/review")).json()
    assert rev["session"]["resume_profile"]["projects"] and rev["session"]["tailored"]


def test_resume_metrics_never_trigger_a_conflict():
    prof = rz.heuristic_profile(RESUME)
    keys = {c["key"] for c in rz.resume_claims(prof)}
    assert keys == {"team_size"}          # "from 900 ms to 120 ms" stays out of the conflict check


def test_resume_fact_is_only_compared_with_answers_about_the_same_work():
    from app.agent import claims as cg
    r = rz.resume_claims(rz.heuristic_profile(RESUME))[0]                       # team of 4, ledger migration
    other = {"key": "team_size", "value": "eight", "project": "", "quote": "I was managing a team of eight engineers on the checkout redesign", "turn_id": "t1"}
    same = {"key": "team_size", "value": "1 (alone)", "project": "", "quote": "I built the ledger migration completely alone", "turn_id": "t2"}
    assert not cg.conflicts(r, other) and cg.conflicts(r, same)


async def test_withdrawal_deletes_the_resume(server):
    iv, tok = await make_interview(server, duration_min=10)
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        await h.post(f"/api/s/{tok}/resume", data={"text": RESUME})
        for _ in range(40):
            if (await h.get(f"/api/s/{tok}")).json()["resume_status"] == "ready":
                break
            await asyncio.sleep(0.2)
        assert (await h.post(f"/api/s/{tok}/withdraw")).json()["ok"]
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        rev = (await h.get(f"/api/sessions/{sid}/review")).json()
    assert rev["session"]["resume_profile"] is None and not rev["session"]["tailored"]


def test_skill_fragments_are_refused():
    prof = rz.verify_profile({"skills": ["Docker", "D", "Go", "Rust"]}, RESUME)
    assert prof["skills"] == ["Docker"]


async def test_a_short_model_profile_is_topped_up_from_the_resume():
    class OneProject(FakeLLM):
        async def json(self, task, *a, **k):
            return {"projects": [{"name": "Payment Reconciliation Service", "quote": "Built a payment reconciliation service in Python and PostgreSQL"}]}
    prof = await rz.build_profile(OneProject(), RESUME)
    assert prof["projects"][0]["name"] == "Payment Reconciliation Service" and len(prof["projects"]) == 4


def test_a_rewrite_must_name_the_project_not_just_share_a_generic_word():
    proj = {"name": "migrate the ledger", "summary": "Led a team of 4 engineers to migrate the ledger to Kafka", "tech": ["kafka"]}
    assert not rz.valid_tailored("Tell me about a time you led others through a change. What was hard?", proj)
    assert rz.valid_tailored("When you moved the ledger onto Kafka, what was hardest about bringing the team along?", proj)


def test_a_tailored_question_asks_one_thing():
    proj = {"name": "invoice API p95 latency", "tech": ["redis"]}
    assert not rz.valid_tailored("Describe how you narrowed down the invoice API latency, and what specific Redis caching strategy you implemented?", proj)
    assert rz.valid_tailored("How did you narrow down the cause of the high p95 latency in the invoice API?", proj)


def test_hindi_tailored_questions_ask_one_thing_in_hindi():
    proj = {"name": "Payment Reconciliation Service", "tech": ["python"]}
    assert not rz.valid_tailored("Payment Reconciliation Service में आपने कौन-से हिस्से बनाए, और कैसे गलतियाँ 40% कम कीं?", proj)
    assert rz.valid_tailored("Payment Reconciliation Service में आपने खुद कौन-से हिस्से डिज़ाइन किए थे?", proj)


def test_hindi_double_ask_with_words_between_is_refused():
    proj = {"name": "invoice API p95 latency", "tech": ["redis"]}
    assert not rz.valid_tailored("invoice API की latency कम करने में आपने कौन सी समस्या सुलझाई थी और उसका कारण कैसे ढूंढा?", proj)


async def test_a_resume_read_that_finishes_after_withdrawal_is_discarded(server):
    from app import main as m
    iv, tok = await make_interview(server, duration_min=10)
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        gate = asyncio.Event()
        real = m.rz.build_profile

        async def slow(llm, text):
            await gate.wait()
            return await real(llm, text)
        m.rz.build_profile = slow
        try:
            await h.post(f"/api/s/{tok}/resume", data={"text": RESUME})
            assert (await h.post(f"/api/s/{tok}/withdraw")).json()["ok"]
            gate.set()
            await asyncio.sleep(0.5)
        finally:
            m.rz.build_profile = real
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        rev = (await h.get(f"/api/sessions/{sid}/review")).json()
    assert rev["session"]["resume_profile"] is None and not rev["session"]["tailored"]


def test_a_cut_short_quote_is_replaced_by_the_full_resume_line():
    prof = rz.verify_profile({"projects": [{"name": "CampusRide", "quote": "Designed CampusRide, a carpooling app in React and Fast"}]}, RESUME)
    assert prof["projects"][0]["quote"].endswith("used by 1200 students")


def test_a_question_no_project_fits_is_left_standard():
    projects = [{"name": "CampusRide", "summary": "carpooling app", "tech": ["react"], "metrics": []}]
    plan = [{"id": "t1", "criterion_id": "c1", "question": "Tell me about a disagreement with your manager.", "probe_hints": []}]
    assert rz.choose_anchors(plan, [{"id": "c1", "name": "Conflict", "description": "handling disagreement"}], projects) == {}


def test_second_person_grammar():
    from app.agent.script import second_person
    assert second_person("i was managing a team of eight engineers") == "you were managing a team of eight engineers"


def test_words_ignore_trailing_full_stops():
    assert rz._words("a system you designed. Built with next.js.") >= {"designed", "next.js", "system"}


async def test_a_required_resume_is_enforced_by_the_server(server):
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 10, "resume_mode": "required"})).json()
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Asha"})).json()["token"]
        v = (await h.get(f"/api/s/{tok}")).json()["consent"]["version"]
        assert (await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": v})).status_code == 409
        await h.post(f"/api/s/{tok}/resume", data={"text": RESUME})
        assert (await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": v})).status_code == 200
