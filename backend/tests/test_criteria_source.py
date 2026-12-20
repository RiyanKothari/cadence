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
