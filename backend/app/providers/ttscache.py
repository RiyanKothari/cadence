"""A shared TTS cache: identical lines (questions, fixed phrases, fillers) are synthesised once per process.

Concurrent requests for the same text share one in-flight call, so twenty candidates reaching the same question at
once cost one Timbre request, not twenty.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict

from ..agent.script import speakable


class CachedTTS:
    def __init__(self, inner, max_items: int = 3000):
        self.inner = inner
        self.max = max_items
        self.cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self.inflight: dict[tuple[str, str], asyncio.Future] = {}
        self.stats = {"hits": 0, "misses": 0}

    def __getattr__(self, k):                 # stats of the wrapped provider, fake delays etc.
        return getattr(self.inner, k)

    async def synthesize(self, text: str, lang: str) -> bytes:
        say = speakable(text, lang)
        key = (lang, say)
        if key in self.cache:
            self.cache.move_to_end(key)
            self.stats["hits"] += 1
            return self.cache[key]
        if key in self.inflight:
            self.stats["hits"] += 1
            return await asyncio.shield(self.inflight[key])
        fut = asyncio.get_running_loop().create_future()
        self.inflight[key] = fut
        self.stats["misses"] += 1
        try:
            pcm = await self.inner.synthesize(say, lang)
            fut.set_result(pcm)
            if pcm:
                self.cache[key] = pcm
                if len(self.cache) > self.max:
                    self.cache.popitem(last=False)
            return pcm
        except BaseException as e:
            if not fut.done():
                fut.set_exception(e)
                fut.exception()               # mark retrieved
            raise
        finally:
            self.inflight.pop(key, None)

    async def prewarm(self, texts: list[str], lang: str) -> None:
        sem = asyncio.Semaphore(3)

        async def one(t: str) -> None:
            async with sem:
                try:
                    await self.synthesize(t, lang)
                except Exception:
                    pass
        await asyncio.gather(*(one(t) for t in dict.fromkeys(x for x in texts if x)))
