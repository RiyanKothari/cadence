"""Suggested criteria say whether the model wrote them for this role or the generic set stood in."""
import asyncio

from app.agent.plan import suggest_criteria_with_source
from app.providers.llm import LLMError


class Down:
    async def json(self, *a, **k):
        raise LLMError("unreachable")


class Up:
    async def json(self, *a, **k):
        return {"criteria": [{"name": "De-escalation", "description": "Calms an upset caller", "weight": 5, "must_have": True},
                             {"name": "Ticket accuracy", "description": "Logs the right details", "weight": 3, "must_have": False}]}


def test_model_criteria_are_marked_as_written_for_the_role():
    crit, src = asyncio.run(suggest_criteria_with_source(Up(), "Support Associate", "Handle failed UPI payment calls"))
    assert src == "model" and [c["name"] for c in crit] == ["De-escalation", "Ticket accuracy"]


def test_model_down_falls_back_and_says_so():
    crit, src = asyncio.run(suggest_criteria_with_source(Down(), "Support Associate", ""))
    assert src == "default" and len(crit) >= 3


async def test_replan_rewrites_and_editing_drops_stale_translations(server):
    import httpx
    from tests.conftest import make_interview
    iv, _ = await make_interview(server, languages=["en-IN", "hi-IN"])
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=30) as h:
        r = await h.post(f"/api/interviews/{iv['id']}/replan")
        assert r.status_code == 200 and any(p["source"] == "model" for p in r.json()["plan"])
        # Pretend a Hindi translation was cached, then edit a question: the cache must go.
        from app import db, models
        async with db.session() as s:
            row = await s.get(models.Interview, iv["id"])
            row.plan_i18n = {"hi-IN": [{"id": "x", "question": "पुराना सवाल?"}]}
            await s.commit()
        pid = r.json()["plan"][0]["id"]
        r = await h.patch(f"/api/interviews/{iv['id']}", json={"questions": {pid: "Walk me through a system you designed end to end. What would you change now?"}})
        assert r.status_code == 200 and r.json()["plan_i18n"] == {}
        assert (await h.post("/api/interviews/nope/replan")).status_code == 404


async def test_delete_role_removes_it_and_its_sessions(server):
    import httpx
    from tests.conftest import make_interview
    iv, tok = await make_interview(server)
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=20) as c:
        r = await c.delete(f"/api/interviews/{iv['id']}")
        assert r.status_code == 200 and r.json()["sessions"] == 1
        assert (await c.get(f"/api/interviews/{iv['id']}")).status_code == 404
        assert (await c.delete(f"/api/interviews/{iv['id']}")).status_code == 404
