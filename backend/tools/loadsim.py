"""How many live interviews can one worker hold? Offline: fake speech and LLM with realistic delays, real
WebSockets, real endpointer, real database writes. Reports reply latency and event-loop lag as load rises.

    python -m tools.loadsim --steps 25 50 100 200
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.adversary import SimCandidate, start_server  # noqa: E402
from tools.personas import PERSONAS  # noqa: E402


async def step(host: str, n: int, seconds: float) -> dict:
    from app.deps import get_deps
    async with httpx.AsyncClient(base_url=f"http://{host}", timeout=60) as h:
        iv = (await h.post("/api/interviews", json={"title": "Load test", "duration_min": 5})).json()
        sims = []
        for i in range(n):
            p = PERSONAS[i % len(PERSONAS)]
            tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": f"{p.name}{i}"})).json()["token"]
            v = (await h.get(f"/api/s/{tok}")).json()["consent"]["version"]
            await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": v})
            sims.append(SimCandidate(host, tok, p, "fake", log=lambda *_: None))
    lag: list[float] = []

    async def probe():
        while True:
            t = time.perf_counter()
            await asyncio.sleep(0.1)
            lag.append((time.perf_counter() - t - 0.1) * 1000)

    pr = asyncio.create_task(probe())
    t0 = time.time()
    await asyncio.gather(*(asyncio.wait_for(s.run(timeout=seconds), seconds + 30) for s in sims), return_exceptions=True)
    pr.cancel()
    lat = [x for s in sims for x in s.latency]
    lag.sort()
    return {"concurrent": n, "replies": len(lat), "reply_p50_ms": round(statistics.median(lat)) if lat else None,
            "reply_p95_ms": round(lat and sorted(lat)[int(len(lat) * .95) - 1] or 0), "loop_lag_p99_ms": round(lag[int(len(lag) * .99) - 1], 1) if lag else None,
            "wall_s": round(time.time() - t0), "live_peak": n, "errors": dict(get_deps().counters)}


async def main(steps: list[int], seconds: float) -> None:
    os.chdir(ROOT.parent)
    os.environ.setdefault("NUDGE_AFTER_S", "30")
    srv, task, host = await start_server("fake", str(Path(tempfile.mkdtemp()) / "load.db"))
    from app.deps import get_deps
    d = get_deps()
    d.stt.delay, d.tts.inner.delay, d.llm.delay = 0.35, 0.3, 0.4      # roughly the measured Prisma / Timbre / LLM first-token times
    out = []
    for n in steps:
        r = await step(host, n, seconds)
        out.append(r)
        print(json.dumps(r), flush=True)
    (ROOT.parent / "docs").mkdir(exist_ok=True)
    (ROOT.parent / "docs" / "loadsim.json").write_text(json.dumps(out, indent=2))
    srv.should_exit = True
    await task


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", nargs="+", type=int, default=[10, 50, 100])
    ap.add_argument("--seconds", type=float, default=60)
    a = ap.parse_args()
    asyncio.run(main(a.steps, a.seconds))
