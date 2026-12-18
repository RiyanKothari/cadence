"""Process-wide singletons. Nothing in here is authoritative for any interview: all interview state is in the database."""
from __future__ import annotations

from collections import Counter

from .agent.brain import Brain
from .providers.llm import make_llm
from .providers.speech import make_stt, make_tts
from .providers.ttscache import CachedTTS

_d: "Deps | None" = None


class Deps:
    def __init__(self, llm=None, stt=None, tts=None):
        self.llm = llm or make_llm()
        self.stt = stt or make_stt()
        self.tts = CachedTTS(tts or make_tts())
        self.brain = Brain(self.llm)
        self.live: dict[str, object] = {}          # token -> LiveSession currently attached to this worker
        self.counters: Counter = Counter()
        self.fillers: dict[str, list[bytes]] = {}


def get_deps() -> Deps:
    global _d
    if _d is None:
        _d = Deps()
    return _d


def set_deps(d: "Deps | None") -> None:
    global _d
    _d = d
