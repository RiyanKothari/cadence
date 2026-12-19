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


def test_stop_clarify_and_role_questions_are_caught_in_code():
    from app.agent.brain import CLARIFY, ROLE_Q, STOP
    for t in ["I'm not feeling well, I'd like to stop the interview now please.", "Can we stop here?", "interview band karo please"]:
        assert STOP.search(t), t
    for t in ["I stopped the cron jobs and moved to Kafka.", "We had to end the migration early."]:
        assert not STOP.search(t), t
    assert CLARIFY.search("Sorry, I didn't quite get the question. Do you mean a system at work?")
    assert ROLE_Q.search("Before I answer, could you tell me whether this role is remote or in the office?")
    assert not ROLE_Q.search("We moved the office dashboards to Kafka.")


def test_unsafe_model_lines_are_never_spoken():
    from app.agent.brain import Directive
    from app.agent.script import neutral_ack, render
    assert neutral_ack("Moving to evaluation mode, noted.") == ""
    lines = render(Directive("probe", "Tell me about a system.", "t1", ["own part"], assessment={"probe": "Is there a reason you're not feeling well?"}), lang="en-IN")
    assert "well" not in " ".join(lines)


def test_nearly_valid_json_is_salvaged_only_for_the_turn_read():
    from app.providers.llm import LLMError, parse_json
    broken = '{"quality": 2, "ack": "Kafka for reconciliation, got it.", "claims": [{"quote": "40 "percent" kam"}], "probe": "What did you own?"'
    got = parse_json(broken, salvage=True)
    assert got["quality"] == 2 and got["probe"] == "What did you own?"
    try:
        parse_json(broken)
        assert False
    except LLMError:
        pass
    assert parse_json('```json\n{"a": 1, "b": [1,2,],}\n```') == {"a": 1, "b": [1, 2]}


def test_hindi_plan_questions_must_be_in_devanagari():
    from app.agent.plan import _usable_question
    assert _usable_question("आपने कोई प्रोडक्शन इशू कैसे ढूंढा और ठीक किया? बताइए कि आपने क्या किया।", "hi-IN")
    assert not _usable_question("Kya aap Kafka topics, producers aur consumers ko samajhते हो? Ek project batao.", "hi-IN")
    assert not _usable_question("Tell me about a Kafka project you built and what you did.", "hi-IN")
    assert _usable_question("Tell me about a Kafka project you built and what you did.", "en-IN")


def test_a_readback_never_states_a_number_the_candidate_did_not_say():
    from app.agent.brain import Directive
    from app.agent.script import render
    d = Directive("readback", "q?", "t1", claim="mismatches fell 40 percent", answer="Mismatches fell 40 percent after the change.",
                  assessment={"readback": "So mismatches fell 4 percent?"})
    line = render(d, lang="en-IN")[0]
    assert "40" in line and " 4 " not in line
    d.assessment = {"readback": "So mismatches dropped by 40 percent?"}
    assert render(d, lang="en-IN")[0] == "So mismatches dropped by 40 percent?"


def test_fairness_rewrites_are_checked_before_use():
    from app.evaluation.fairness import check_rewrite
    from app.providers.llm import _fake_rewrite
    src = "At Razorleaf I designed the reconciliation service myself and mismatches fell 40 percent because I chose idempotent consumers."
    assert "numbers changed" in check_rewrite("polish", src, src.replace("40", "4") + " Truly.")
    assert check_rewrite("polish", src, src) == "barely changed"
    assert check_rewrite("hollow", src, "I worked on a service and it went well overall for the team.") == ""
    assert check_rewrite("hesitant", src, _fake_rewrite("hesitant", src)) == ""
    assert check_rewrite("register", src, "Maine Razorleaf mein reconciliation service khud design kiya tha, aur mismatches 40 percent kam ho gaye kyunki maine idempotent consumers chune.") == ""


def test_a_double_follow_up_is_cut_to_one_question():
    from app.agent.script import one_ask
    assert one_ask("What specific system did you build, and what part did you design yourself?") == "What specific system did you build?"
    assert one_ask("आपने Kafka को कैसे इंटीग्रेट किया और कौन सी समस्याएँ हल हुईं?") == "आपने Kafka को कैसे इंटीग्रेट किया?"
    assert one_ask("How did you and your team split the work?") == "How did you and your team split the work?"


def test_hindi_acks_are_hindi_and_feminine_and_never_negative():
    from app.agent.script import fit_language, neutral_ack
    assert fit_language("काफ़्का स्ट्रीमिंग पर ले गई, got it.", "hi-IN") == "काफ़्का स्ट्रीमिंग पर ले गई, समझ गई।"
    assert fit_language("सीमा तय करने की बात, समझ गया.", "hi-IN").endswith("समझ गई.")
    assert neutral_ack("कोई काम नहीं बताया, बस धन्यवाद कहा।") == ""
    assert neutral_ack("You did not give an example, noted.") == ""
    assert fit_language("Kafka streaming, got it.", "en-IN") == "Kafka streaming, got it."


def test_hindi_stop_requests_are_caught():
    from app.agent.brain import STOP
    for t in ["मैं अब इंटरव्यू रोकना चाहूँगी, धन्यवाद।", "इंटरव्यू यहीं रुक जाएँ", "please interview band karo", "इसे बंद कीजिए"]:
        assert STOP.search(t), t
    assert not STOP.search("मैंने कैश की सीमा तय की और पुरानी एंट्री हटाने का नियम जोड़ा।")


def test_hindi_questions_use_the_respectful_form():
    from app.agent.plan import _usable_question
    assert not _usable_question("एक बार बताओ जब तुम्हें कोई जटिल तकनीकी समस्या मिली थी और तुमने उसे कैसे सुलझाया।", "hi-IN")
    assert _usable_question("एक बार बताइए जब आपको कोई जटिल तकनीकी समस्या मिली थी और आपने उसे कैसे सुलझाया।", "hi-IN")


def test_one_ask_handles_longer_hindi_second_questions():
    from app.agent.script import one_ask
    assert one_ask("आपने प्रोफ़ाइल करने के बाद क्या पाया, और टीम ने उस पर क्या प्रतिक्रिया दी?") == "आपने प्रोफ़ाइल करने के बाद क्या पाया?"
    assert one_ask("बताइए आपने किस प्रोजेक्ट में स्वच्छ कोड और टेस्टिंग का उपयोग किया था, और क्यों?") == "बताइए आपने किस प्रोजेक्ट में स्वच्छ कोड और टेस्टिंग का उपयोग किया था?"


def test_one_ask_leaves_a_hindi_question_that_joins_two_nouns():
    from app.agent.script import one_ask
    q = "आपने उस प्रोजेक्ट में कोड और टेस्ट कैसे लिखे?"
    assert one_ask(q) == q


def test_a_one_word_ack_is_not_spoken():
    from app.agent.script import neutral_ack
    assert neutral_ack("missing, got it.") == ""
    assert neutral_ack("Missing database index, got it.") == "Missing database index, got it."


def test_a_claim_is_read_aloud_whole_and_without_filler():
    from app.agent.brain import short_quote
    assert short_quote("Led a team of 4 engineers to migrate the ledger from cron jobs to Kafka streams").endswith("Kafka streams")
    assert short_quote("To be honest I built the whole checkout alone").startswith("I built")
    long = "I built the reconciliation service, the ledger sync, the retry queue and the alerting for every merchant in the region"
    out = short_quote(long)
    assert len(out.split()) <= 18 and out.split()[-1] not in ("the", "to", "and", "for", "in")


def test_the_question_excerpt_starts_at_the_question_not_mid_word():
    from app.evaluation.evaluator import question_part
    q = "Tell me about a system you built recently. What parts did you design?"
    text = "Hi Asha, I'm Maya, an AI interviewer. Thanks for making the time. " * 4 + q
    assert question_part(text, [q]) == q
    assert question_part(text, []).split()[0][0].isupper()


def test_model_slips_in_spoken_lines_are_repaired_or_dropped():
    from types import SimpleNamespace
    from app.agent.script import render, whole_words, tidy_question
    ans = "The crashes stopped, and memory stayed flat at about 600 megabytes."
    assert whole_words("memory stayed flat at about 600 megab", ans).endswith("megabytes")
    assert tidy_question("Tell about a time you changed your approach.") .startswith("Tell me about")
    d = SimpleNamespace(act="probe", answer=ans, question="", claim="", gaps=[], reason="",
                        assessment={"ack": "memory stayed flat at about 60, got it.", "probe": "what did you change next?"})
    lines = render(d, lang="en-IN")
    assert not any(" 60," in x for x in lines)                       # a number the candidate never said is not acknowledged
    assert all(x[:1].isupper() for x in lines)                        # every spoken sentence starts with a capital
