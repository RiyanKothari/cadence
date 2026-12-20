"""Speech providers. Gnani Prisma (STT) and Timbre (TTS) are the defaults; Fake* run the whole product offline."""
from __future__ import annotations

import asyncio
import time
from typing import Protocol

import httpx

from ..config import get_settings
from .audio import SR, pcm_to_wav, silence, tone, wav_to_pcm

BASE = "https://api.vachana.ai"
RETRY = {429, 500, 502, 503, 504, 530}

VOICES = {"en-IN": "Kalpana", "hi-IN": "Shivani"}   # Maya's voice
TTS_LANG = {"en-IN": "en-IN", "hi-IN": "hi-IN"}


FILLERS_TEXT = {"en-IN": ["Okay.", "Right.", "I see."], "hi-IN": ["अच्छा।", "ठीक है।"]}   # whole words: a hum like "Mm-hm" comes out of TTS as "m m a"

from ..agent.langs import LANGS as _L  # noqa: E402
for _c, _v in _L.items():           # every Timbre v3 voice speaks all ten of Gnani's languages
    VOICES.setdefault(_c, _v["voice"])
    TTS_LANG.setdefault(_c, _c)
    if "fillers" in _v:
        FILLERS_TEXT[_c] = _v["fillers"]


class SpeechError(RuntimeError):
    pass


class STT(Protocol):
    async def transcribe(self, pcm: bytes, lang: str) -> str: ...


class TTS(Protocol):
    async def synthesize(self, text: str, lang: str) -> bytes: ...   # PCM16 mono 16 kHz


class _GnaniBase:
    def __init__(self, key: str):
        if not key:
            raise SpeechError("GNANI_API_KEY is not set")
        self.key = key
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8), limits=httpx.Limits(max_keepalive_connections=20))
        self.stats = {"calls": 0, "retries": 0, "queue_wait_s": 0.0}

    async def _post(self, path: str, attempts: int = 4, **kw) -> httpx.Response:
        i, queued = 0, 0.0
        while True:
            try:
                resp = await self.http.post(BASE + path, headers={"X-API-Key-ID": self.key, **kw.pop("headers", {})}, **kw)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if i == attempts - 1:
                    raise
                await asyncio.sleep(min(4, 0.4 * 2**i))
                i += 1
                continue
            # Prisma allows one active request per key: that is a queue, not an overload. Poll briefly.
            if resp.status_code == 429 and "1 active request" in resp.text and queued < 20:
                await asyncio.sleep(0.12)
                queued += 0.12
                self.stats["queue_wait_s"] += 0.12
                continue
            self.stats["calls"] += 1
            if resp.status_code in RETRY and i < attempts - 1:
                self.stats["retries"] += 1
                await asyncio.sleep(min(4, 0.4 * 2**i))
                i += 1
                continue
            return resp


class GnaniSTT(_GnaniBase):
    async def transcribe(self, pcm: bytes, lang: str) -> str:
        if len(pcm) / 2 / SR > 59:
            raise SpeechError("utterance longer than the 60 s REST limit")
        resp = await self._post(
            "/stt/v3", files={"audio_file": ("a.wav", pcm_to_wav(pcm), "audio/wav")},
            data={"language_code": lang, "format": "verbatim"},
        )
        if resp.status_code != 200:
            raise SpeechError(f"STT HTTP {resp.status_code}: {resp.text[:160]}")
        return (resp.json().get("transcript") or "").strip()


class GnaniTTS(_GnaniBase):
    async def synthesize(self, text: str, lang: str) -> bytes:
        body = {
            "text": text, "voice": VOICES.get(lang, "Shivani"), "model": "timbre-v3.0",
            "language": TTS_LANG.get(lang, "en-IN"), "speed": 1.0,
            "audio_config": {"container": "wav", "encoding": "linear_pcm", "sample_rate": SR, "num_channels": 1, "sample_width": 2},
        }
        resp = await self._post("/api/v1/tts/inference", json=body, headers={"Content-Type": "application/json"})
        if resp.status_code != 200:
            raise SpeechError(f"TTS HTTP {resp.status_code}: {resp.text[:160]}")
        pcm, sr = wav_to_pcm(resp.content)
        if sr != SR:
            import numpy as np
            a = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
            n = int(len(a) * SR / sr)
            pcm = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype("<i2").tobytes()
        return pcm


class FakeSTT:
    """Offline: the audio carries its own transcript in a header ("TXT:" + length + utf-8), followed by a tone.
    The header bytes are loud as int16 samples, so the endpointer sees them as speech like any other."""
    MAGIC = b"TXT:"

    def __init__(self, delay: float = 0.15):
        self.delay = delay

    @classmethod
    def pack(cls, text: str, seconds: float | None = None) -> bytes:
        body = text.encode("utf-8")
        head = cls.MAGIC + len(body).to_bytes(2, "big") + body
        if len(head) % 2:
            head += b" "
        want = seconds if seconds is not None else max(1.2, len(text.split()) * 0.38)
        pad = max(0.0, want - len(head) / 2 / SR)
        return head + tone(pad, 200, 0.3)

    async def transcribe(self, pcm: bytes, lang: str) -> str:
        await asyncio.sleep(self.delay)
        out, i = [], 0
        while True:
            i = pcm.find(self.MAGIC, i)
            if i < 0 or i + 6 > len(pcm):
                break
            n = int.from_bytes(pcm[i + 4:i + 6], "big")
            out.append(pcm[i + 6:i + 6 + n].decode("utf-8", "ignore"))
            i += 6 + n
        return " ".join(out).strip()


class FakeTTS:
    def __init__(self, delay: float = 0.12):
        self.delay = delay

    async def synthesize(self, text: str, lang: str) -> bytes:
        await asyncio.sleep(self.delay)
        return tone(min(8.0, max(0.6, len(text.split()) * 0.33)), 180 + (len(text) % 60))


def make_stt() -> STT:
    s = get_settings()
    return FakeSTT() if s.stt_provider == "fake" or not s.gnani_api_key else GnaniSTT(s.gnani_api_key)


def make_tts() -> TTS:
    s = get_settings()
    return FakeTTS() if s.tts_provider == "fake" or not s.gnani_api_key else GnaniTTS(s.gnani_api_key)


__all__ = ["STT", "TTS", "GnaniSTT", "GnaniTTS", "FakeSTT", "FakeTTS", "make_stt", "make_tts", "SpeechError", "silence", "time"]
