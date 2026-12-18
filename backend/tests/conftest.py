import asyncio
import json
import socket
import time

import httpx
import pytest
import uvicorn
import websockets

from app.providers.speech import FakeSTT
from app.providers.audio import silence


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
async def server(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 't.db'}")
    for k in ("LLM_PROVIDER", "STT_PROVIDER", "TTS_PROVIDER"):
        monkeypatch.setenv(k, "fake")
    monkeypatch.setenv("GNANI_API_KEY", "")
    monkeypatch.setenv("ENDPOINT_SILENCE_MS", "500")
    monkeypatch.setenv("NUDGE_AFTER_S", "5")
    from app import db, deps
    from app.config import get_settings
    get_settings.cache_clear()
    deps.set_deps(None)
    await db.reset_engine()
    from app.main import app
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(srv.serve())
    for _ in range(100):
        if srv.started:
            break
        await asyncio.sleep(0.05)
    yield f"127.0.0.1:{port}"
    srv.should_exit = True
    await task
    await db.reset_engine()


class Cand:
    """A scripted candidate: a websocket plus a log of everything the server sent."""

    def __init__(self, host, token):
        self.host, self.token = host, token
        self.msgs: list[dict] = []
        self.audio: list[tuple[dict, int]] = []
        self.ws = None
        self._last_meta = None
        self._rx = None

    async def connect(self):
        self.ws = await websockets.connect(f"ws://{self.host}/ws/{self.token}", max_size=None)
        self._rx = asyncio.create_task(self._reader())

    async def _reader(self):
        try:
            async for m in self.ws:
                if isinstance(m, bytes):
                    self.audio.append((self._last_meta, len(m)))
                else:
                    d = json.loads(m)
                    if d["t"] == "audio":
                        self._last_meta = d
                    self.msgs.append(d)
        except Exception:
            pass

    def of(self, t):
        return [m for m in self.msgs if m["t"] == t]

    async def wait(self, pred, timeout=15):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if pred():
                return True
            await asyncio.sleep(0.05)
        raise AssertionError(f"timeout; got {[m['t'] for m in self.msgs][-12:]}")

    async def wait_ai_done(self, n, timeout=15):
        await self.wait(lambda: len(self.of("ai_done")) >= n, timeout)
        await self.ws.send('{"t":"playback_done","utt":"%s"}' % self.of("ai_done")[n - 1]["utt"])   # the browser finished playing it
        await asyncio.sleep(0.1)

    async def stream(self, pcm: bytes, pace=0.012):
        for i in range(0, len(pcm), 3200):             # 100 ms per message, about 8x real time
            await self.ws.send(pcm[i:i + 3200])
            await asyncio.sleep(pace)

    async def played(self):
        """Tell the server the last utterance finished playing, as a browser does."""
        d = self.of("ai_done")[-1]
        await self.ws.send('{"t":"playback_done","utt":"%s"}' % d["utt"])

    async def say(self, text, seconds=None):
        await self.stream(FakeSTT.pack(text, seconds) + silence(1.0))

    async def close(self):
        if self._rx:
            self._rx.cancel()
        if self.ws:
            await self.ws.close()


async def make_interview(host, **kw):
    async with httpx.AsyncClient(base_url=f"http://{host}", timeout=20) as c:
        iv = (await c.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 15, **kw})).json()
        tok = (await c.post(f"/api/join/{iv['slug']}", json={"name": "Asha"})).json()["token"]
        info = (await c.get(f"/api/s/{tok}")).json()
        await c.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
    return iv, tok
