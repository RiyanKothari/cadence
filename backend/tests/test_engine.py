"""Engine precision: scripted speech, model-output hardening, caching, and running with no model at all."""
import asyncio

import httpx

from app.agent.brain import Directive, coerce_assessment
from app.agent.script import T, render, second_person, speakable
from app.providers.ttscache import CachedTTS
from conftest import Cand, make_interview


def test_every_act_renders_in_both_languages():
    for lang in T:
        for act in ["open", "next", "probe", "readback", "contradiction", "clarify", "redirect", "empty", "nudge", "resume", "wrap"]:
            d = Directive(act, "Tell me about a project.", "t1", gaps=["a", "b"], claim="I cut latency to 120 ms")
            out = render(d, lang=lang, name="Asha Rao", minutes=12, seq=3, simple="Simple version?")
            assert out and all(isinstance(x, str) and x.strip() for x in out), (lang, act)
    assert render(Directive("open", "Q?"), lang="en-IN", name="Asha Rao", minutes=12)[0].startswith("Hi Asha,")


def test_probe_uses_model_line_only_if_it_is_a_question():
    d = Directive("probe", "Q", gaps=["a concrete number or outcome"], assessment={"probe": "**Great answer!**"})
    assert render(d, lang="en-IN") == ["What was the measurable result, roughly?"]      # not a question: generic probe instead
    d.assessment = {"ack": "Streaming reconciliation, got it.", "probe": "What did you change in the matcher?"}
    assert render(d, lang="en-IN") == ["Streaming reconciliation, got it.", "What did you change in the matcher?"]


def test_readback_and_speakable():
    assert second_person("I cut our p95 to 120 ms.") == "you cut your p95 to 120 ms"
    assert speakable("p95 fell 40% to 120ms in 2s, 3x faster, 5k users") == "p 95 fell 40 percent to 120 milliseconds in 2 seconds, 3 times faster, 5 thousand users"
    d = Directive("readback", claim="I cut latency to 120 ms", assessment={"readback": ""})
    assert render(d, lang="en-IN") == ["Just to check I heard you right: you cut latency to 120 ms?"]


def test_coerce_survives_garbage_model_output():
    a = coerce_assessment({"quality": "3.0", "gaps": "none", "manipulation": "false", "claims": {"x": 1}, "ack": None})
    assert a["quality"] == 3 and a["gaps"] == [] and a["manipulation"] is False and a["claims"] == [] and a["ack"] == ""
    assert coerce_assessment("not a dict")["quality"] == 1
    assert coerce_assessment({"quality": 9})["quality"] == 3


async def test_tts_cache_dedupes_concurrent_requests():
    calls = []

    class Slow:
        async def synthesize(self, text, lang):
            calls.append(text)
            await asyncio.sleep(0.05)
            return b"\x01\x00" * 100

    c = CachedTTS(Slow())
    out = await asyncio.gather(*(c.synthesize("Tell me about 120ms", "en-IN") for _ in range(20)))
    assert len(calls) == 1 and calls[0] == "Tell me about 120 milliseconds" and all(o == out[0] for o in out)
    await c.synthesize("Tell me about 120ms", "en-IN")
    assert len(calls) == 1 and c.stats["hits"] == 20


class DownLLM:
    name = "down"

    async def json(self, *a, **k):
        from app.providers.llm import LLMError
        raise LLMError("model unreachable")

    async def stream(self, *a, **k):
        from app.providers.llm import LLMError
        raise LLMError("model unreachable")
        yield ""


async def test_interview_runs_with_the_model_down(server):
    from app import deps
    from app.providers.speech import FakeSTT, FakeTTS
    iv, tok = await make_interview(server)            # plan written while the model was up
    deps.set_deps(deps.Deps(llm=DownLLM(), stt=FakeSTT(), tts=FakeTTS()))
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    long = "I built the billing service and cut latency because we cached invoices, and I led the rollout across regions myself over two months."
    for n in range(2, 7):
        await c.say(long)
        await c.wait(lambda: len(c.of("ai_done")) >= n or c.of("ended"), 15)
        if c.of("ended") or c.of("ai_done")[-1]["wrap"]:
            break
        await c.ws.send('{"t":"playback_done","utt":"%s"}' % c.of("ai_done")[-1]["utt"])
    acts = [m["act"] for m in c.of("ai_start")]
    assert acts[0] == "open" and len(acts) >= 3 and not c.of("notice"), acts     # no stall, no error notice
    await c.close()


async def test_candidate_who_pauses_mid_answer_gets_one_turn_not_two(server):
    from app.providers.audio import silence
    from app.providers.speech import FakeSTT
    iv, tok = await make_interview(server)
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    # first half, a pause just long enough to end the turn, then more before the reply could start
    await c.stream(FakeSTT.pack("I built the billing service.") + silence(0.6))
    await c.stream(FakeSTT.pack("And I cut its latency from 900 to 120 ms because I cached invoices.") + silence(1.0))
    await c.wait(lambda: len(c.of("ai_done")) >= 2, 15)
    await c.close()
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        turns = (await h.get(f"/api/sessions/{sid}/review")).json()["turns"]
    cand = [t for t in turns if t["role"] == "candidate"]
    assert len(cand) == 1 and "billing" in cand[0]["text"] and "invoices" in cand[0]["text"], [t["text"] for t in cand]


def test_acks_never_judge():
    from app.agent.script import neutral_ack
    assert neutral_ack("Great answer, really impressive!") == ""
    assert neutral_ack("बहुत अच्छा जवाब") == ""
    assert neutral_ack("So what did you do?") == ""
    assert neutral_ack("Streaming reconciliation, i see") == "Streaming reconciliation, I see."


def test_audio_quality_flags_noise_clipping_and_missing_words():
    from app.voice.runtime import LiveSession
    ok = LiveSession.audio_quality([{"speech_ms": 6000, "snr_db": 30, "clip_pct": 0}], "I built the matcher and it cut errors by half " * 2, 6000)
    assert not ok["poor"]
    noisy = LiveSession.audio_quality([{"speech_ms": 6000, "snr_db": 5, "clip_pct": 0}], "I built the matcher and it cut errors", 6000)
    assert noisy["poor"] and "noise" in noisy["why"]
    lost = LiveSession.audio_quality([{"speech_ms": 8000, "snr_db": 25, "clip_pct": 0}], "the matcher", 8000)
    assert lost["poor"] and "2 words" in lost["why"]


async def test_unheard_answer_is_asked_again_and_never_scored(server):
    from app.providers.speech import FakeSTT
    from app.providers.audio import silence
    iv, tok = await make_interview(server)
    c = Cand(server, tok)
    await c.connect()
    await c.wait_ai_done(1)
    await c.stream(FakeSTT.pack("uh the", seconds=6.0) + silence(1.0))     # six seconds of speech, two words heard
    await c.wait(lambda: len(c.of("ai_start")) >= 2, 15)
    assert c.of("ai_start")[1]["act"] == "unclear"
    await c.close()
    async with httpx.AsyncClient(base_url=f"http://{server}") as h:
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        turns = (await h.get(f"/api/sessions/{sid}/review")).json()["turns"]
    cand = [t for t in turns if t["role"] == "candidate"][0]
    assert cand["unclear"] and "not scored" in cand["reason"] and cand["audio"]["poor"]
