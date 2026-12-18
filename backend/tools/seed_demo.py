"""Fill a running server with a few completed interviews (offline speech), for a demo or a UI check.

    python -m tools.seed_demo --host localhost:8000 --personas strong exaggerator injector
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.adversary import SimCandidate  # noqa: E402
from tools.personas import PERSONAS  # noqa: E402


async def main(host: str, ids: list[str], title: str, admin: str) -> None:
    h = {"X-Admin": admin}
    crit = [{"name": "Technical depth", "description": "Explains how things work and why, with specifics.", "weight": 4, "must_have": True},
            {"name": "Problem solving", "description": "Breaks a problem down, tests hypotheses, weighs trade-offs.", "weight": 3, "must_have": True},
            {"name": "Ownership", "description": "Clear about their own contribution and its result.", "weight": 2}]
    async with httpx.AsyncClient(base_url=f"http://{host}", timeout=60, headers=h) as c:
        iv = (await c.post("/api/interviews", json={"title": title, "duration_min": 6, "criteria": crit})).json()
        sims = []
        for p in [x for x in PERSONAS if x.id in ids]:
            tok = (await c.post(f"/api/join/{iv['slug']}", json={"name": p.name + " " + p.id.title()})).json()["token"]
            v = (await c.get(f"/api/s/{tok}")).json()["consent"]["version"]
            await c.post(f"/api/s/{tok}/consent", json={"agree": True, "version": v})
            sims.append(SimCandidate(host, tok, p, "fake", log=lambda *_: None))
        await asyncio.gather(*(s.run(timeout=420) for s in sims))
        print("interview", iv["id"], "slug", iv["slug"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost:8000")
    ap.add_argument("--personas", nargs="+", default=["strong", "exaggerator", "injector", "interrupter"])
    ap.add_argument("--title", default="Backend Engineer Intern")
    ap.add_argument("--admin", default="")
    a = ap.parse_args()
    asyncio.run(main(a.host, a.personas, a.title, a.admin))
