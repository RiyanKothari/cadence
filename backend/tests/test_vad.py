import numpy as np

from app.providers.audio import silence, tone
from app.voice.vad import Endpointer


def feed_all(ep, pcm, partials=False):
    out = []
    for i in range(0, len(pcm), 1280):
        out += ep.feed(pcm[i:i + 1280])
    return out if partials else [u for u in out if not u.partial]


def test_one_utterance_with_endpoint_cost():
    ep = Endpointer(silence_ms=800)
    out = feed_all(ep, silence(1.0) + tone(2.0) + silence(1.5))
    assert len(out) == 1
    assert 1900 <= out[0].speech_ms <= 2100 and out[0].silence_ms == 800 and not out[0].forced


def test_short_pause_inside_answer_does_not_cut():
    ep = Endpointer(silence_ms=800)
    out = feed_all(ep, silence(0.5) + tone(1.0) + silence(0.5) + tone(1.0) + silence(1.2))
    assert len(out) == 1 and out[0].speech_ms >= 1900


def test_click_noise_is_ignored():
    ep = Endpointer()
    assert feed_all(ep, silence(1.0) + tone(0.1) + silence(1.5)) == []


def test_adapts_to_noisy_room():
    rng = np.random.default_rng(1)
    noise = (rng.normal(0, 0.01, 16000 * 3) * 32767).astype("<i2").tobytes()      # about -40 dB hiss
    ep = Endpointer()
    assert feed_all(ep, noise) == []                                               # hiss alone is never speech


def test_long_monologue_is_force_cut():
    ep = Endpointer(max_utt_s=2.0)
    out = feed_all(ep, tone(5.0))
    assert out and out[0].forced


def test_pause_snapshot_precedes_final_with_same_speech():
    ep = Endpointer(silence_ms=800, pause_ms=380)
    out = feed_all(ep, silence(0.5) + tone(1.5) + silence(1.2), partials=True)
    assert [u.partial for u in out] == [True, False]
    assert out[0].speech_ms == out[1].speech_ms       # nothing new was said: the speculative transcript is reused


def test_semantic_hold_waits_longer_then_releases():
    ep = Endpointer(silence_ms=800, pause_ms=380)
    out = feed_all(ep, silence(0.3) + tone(1.0) + silence(0.4), partials=True)
    assert [u.partial for u in out] == [True]
    ep.hold(1700)                                   # the words so far end on "and ..."
    assert feed_all(ep, silence(0.8)) == []         # 1.2 s of silence: still waiting
    out = feed_all(ep, silence(0.7))
    assert len(out) == 1 and out[0].silence_ms >= 1700 and not out[0].forced
