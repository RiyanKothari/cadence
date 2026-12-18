"""Chaos: the server process goes away mid-interview and a new one (new memory, same database) takes over."""
import asyncio

import httpx
import uvicorn

from conftest import Cand, free_port, make_interview


async def boot(port):
    from app import db, deps
    from app.config import get_settings
    get_settings.cache_clear()
    deps.set_deps(None)                 # a new process has empty memory
    await db.reset_engine()
    from app.main import app
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(srv.serve())
    while not srv.started:
        await asyncio.sleep(0.05)
    return srv, task


async def test_redeploy_mid_answer_resumes_and_answers(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'r.db'}")
    for k in ("LLM_PROVIDER", "STT_PROVIDER", "TTS_PROVIDER"):
        monkeypatch.setenv(k, "fake")
    monkeypatch.setenv("ENDPOINT_SILENCE_MS", "500")
    port = free_port()
    host = f"127.0.0.1:{port}"
    srv, task = await boot(port)
    iv, tok = await make_interview(host)
    c = Cand(host, tok)
    await c.connect()
    await c.wait_ai_done(1)
    await c.say("I built the billing service and cut p95 latency because we cached invoices, and I led it end to end myself.")
    await c.wait(lambda: len(c.of("ai_done")) >= 2)
    elapsed_before = c.of("clock")[-1]["elapsed_s"] if c.of("clock") else 0
    srv.should_exit = True              # redeploy: the process goes away
    await task
    await c.close()
    srv2, task2 = await boot(port)      # the new process: nothing in memory
    c2 = Cand(host, tok)
    await c2.connect()
    await c2.wait(lambda: c2.of("ready"))
    r = c2.of("ready")[0]
    assert r["resume"] and len(r["history"]) >= 3 and r["elapsed_s"] >= elapsed_before
    await c2.wait_ai_done(1)
    assert c2.of("ai_start")[0]["act"] == "resume"
    await c2.say("Yes. And the hardest bug was a race in checkout that I fixed with a unique constraint because retries doubled orders.")
    await c2.wait(lambda: len(c2.of("ai_done")) >= 2)
    await c2.close()
    async with httpx.AsyncClient(base_url=f"http://{host}") as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        rev = (await h.get(f"/api/sessions/{sid}/review")).json()
    seqs = [t["seq"] for t in rev["turns"]]
    assert seqs == sorted(set(seqs)) and rev["quality"]["reconnects"] == 1
    srv2.should_exit = True
    await task2
