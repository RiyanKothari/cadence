from __future__ import annotations

import io
import struct
import wave

import numpy as np

SR = 16000


def pcm_to_wav(pcm: bytes, sr: int = SR) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)
    return buf.getvalue()


def wav_to_pcm(data: bytes) -> tuple[bytes, int]:
    with wave.open(io.BytesIO(data), "rb") as w:
        pcm = w.readframes(w.getnframes())
        sr, ch = w.getframerate(), w.getnchannels()
    if ch > 1:
        a = np.frombuffer(pcm, dtype="<i2").reshape(-1, ch).mean(axis=1).astype("<i2")
        pcm = a.tobytes()
    return pcm, sr


def rms_db(pcm: bytes) -> float:
    if len(pcm) < 2:
        return -90.0
    a = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    r = float(np.sqrt(np.mean(a * a)) + 1e-9)
    return 20 * float(np.log10(r))


def tone(seconds: float, freq: float = 220.0, amp: float = 0.3, sr: int = SR) -> bytes:
    t = np.arange(int(seconds * sr)) / sr
    return (np.sin(2 * np.pi * freq * t) * amp * 32767).astype("<i2").tobytes()


def silence(seconds: float, sr: int = SR) -> bytes:
    return b"\x00\x00" * int(seconds * sr)


__all__ = ["SR", "pcm_to_wav", "wav_to_pcm", "rms_db", "tone", "silence", "struct"]
