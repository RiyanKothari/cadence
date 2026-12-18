"""Energy endpointing with an adaptive noise floor. Pure numpy, no native dependency, ~0.02 ms per 20 ms frame."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

SR = 16000
FRAME = 320                       # 20 ms of PCM16 mono
FRAME_BYTES = FRAME * 2


@dataclass
class Utterance:
    pcm: bytes
    speech_ms: int
    silence_ms: int               # trailing silence that was waited out: the endpointing cost, reported in metrics
    forced: bool = False
    partial: bool = False         # a pause snapshot, for speculative transcription; the turn may continue
    snr_db: float = 0.0           # mean voiced level over the room's noise floor
    clip_pct: float = 0.0         # share of samples at full scale: a mic gain set too high distorts words


class Endpointer:
    def __init__(self, silence_ms: int = 800, max_utt_s: float = 50.0, min_speech_ms: int = 280, start_ms: int = 100, pause_ms: int = 380):
        self.silence_frames = max(1, silence_ms // 20)
        self.pause_frames = max(1, pause_ms // 20)
        self.hold_frames = 0             # set while the words so far say the sentence is not finished
        self.max_frames = int(max_utt_s * 1000 / 20)
        self.min_speech_frames = min_speech_ms // 20
        self.start_frames = start_ms // 20
        self.noise_db = -55.0
        self.preroll: deque[bytes] = deque(maxlen=16)     # 320 ms
        self._buf = b""
        self.reset()

    def reset(self) -> None:
        self.speaking = False
        self._voiced_run = 0
        self._frames: list[bytes] = []
        self._voiced = 0
        self._silent_run = 0
        self.hold_frames = 0
        self._voiced_db = 0.0
        self._clipped = 0

    def quality(self) -> tuple[float, float]:
        n = max(self._voiced, 1)
        return round(self._voiced_db / n - self.noise_db, 1), round(100.0 * self._clipped / (n * FRAME), 2)

    def hold(self, ms: int) -> None:
        """Semantic endpointing: the transcript so far ends mid-thought ('and', 'because', 'um'), so wait longer."""
        if self.speaking:
            self.hold_frames = max(self.hold_frames, ms // 20)

    @property
    def speech_ms(self) -> int:
        """Milliseconds of voiced audio in the current utterance (0 when idle). Barge-in waits for this to be sustained."""
        return self._voiced * 20 if self.speaking else self._voiced_run * 20

    def _threshold(self) -> float:
        return max(-46.0, self.noise_db + 12.0)

    @staticmethod
    def _db(frame: bytes) -> float:
        a = np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768.0
        return 20.0 * float(np.log10(float(np.sqrt(np.mean(a * a))) + 1e-9))

    def feed(self, pcm: bytes) -> list[Utterance]:
        """Feed arbitrary-length PCM16; returns completed utterances."""
        out: list[Utterance] = []
        self._buf += pcm
        while len(self._buf) >= FRAME_BYTES:
            frame, self._buf = self._buf[:FRAME_BYTES], self._buf[FRAME_BYTES:]
            u = self._frame(frame)
            if u:
                out.append(u)
        return out

    def _frame(self, frame: bytes) -> Utterance | None:
        db = self._db(frame)
        voiced = db > self._threshold()
        if not voiced and not self.speaking:
            self.noise_db = 0.98 * self.noise_db + 0.02 * max(db, -70.0)      # learn the room only while idle
        if not self.speaking:
            self.preroll.append(frame)
            self._voiced_run = self._voiced_run + 1 if voiced else 0
            if self._voiced_run >= self.start_frames:
                self.speaking = True
                self._frames = list(self.preroll)
                self._voiced = self._voiced_run
                self._voiced_db = db * self._voiced_run
                self._silent_run = 0
            return None
        self._frames.append(frame)
        if voiced:
            self._voiced += 1
            self._silent_run = 0
            self.hold_frames = 0
            self._voiced_db += db
            self._clipped += int(np.count_nonzero(np.abs(np.frombuffer(frame, dtype="<i2").astype(np.int32)) >= 32600))
        else:
            self._silent_run += 1
            if self._silent_run == self.pause_frames and self._voiced >= self.min_speech_frames:
                frames = self._frames[: len(self._frames) - max(0, self._silent_run - 8)]
                return Utterance(b"".join(frames), self._voiced * 20, self._silent_run * 20, partial=True, snr_db=self.quality()[0], clip_pct=self.quality()[1])
        need = max(self.silence_frames, self.hold_frames)
        if self._silent_run >= need or len(self._frames) >= self.max_frames:
            forced = self._silent_run < need
            frames = self._frames[: len(self._frames) - max(0, self._silent_run - 8)]   # keep a short tail
            snr, clip = self.quality()
            utt = Utterance(b"".join(frames), self._voiced * 20, self._silent_run * 20, forced and len(self._frames) >= self.max_frames,
                            snr_db=snr, clip_pct=clip)
            keep = self._voiced >= self.min_speech_frames
            self.preroll.clear()
            self.reset()
            return utt if keep else None
        return None
