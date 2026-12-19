"""What Maya says aloud, checked against mistakes found by running simulated interviews on Evon."""
from app.agent import roleqa
from app.agent.brain import Directive
from app.agent.plan import _usable_question
from app.agent.script import _overlap, fit_language, neutral_ack, render

FACTS = "The role is hybrid: three days a week in the Bengaluru office.\nShortlisted candidates have one live technical round within a week."


def test_acknowledgement_never_parrots_lists_or_the_first_person():
    assert neutral_ack("We used best practices and agile, got it.") == ""
    assert neutral_ack("Microservices, Kubernetes, Kafka, Redis, got it.") == ""
    assert neutral_ack("Heap snapshots an hour apart, got it.") == "Heap snapshots an hour apart, got it."
    assert fit_language(neutral_ack("सबसे बड़ी लागत ठीक करती हूँ।, समझ गई"), "hi-IN") == ""
    assert fit_language(neutral_ack("डैशबोर्ड एक साथी ने बनाए।, समझ गई"), "hi-IN") == "डैशबोर्ड एक साथी ने बनाए, समझ गई।"


def test_no_acknowledgement_of_a_non_answer_or_one_the_follow_up_repeats():
    weak = Directive("probe", "Q?", "t1", answer="We used best practices and agile in the project.",
                     assessment={"quality": 1, "ack": "Best practices and agile, got it.", "probe": "What did you build yourself?"})
    assert render(weak, lang="en-IN") == ["What did you build yourself?"]
    echo = Directive("probe", "Q?", "t1", answer="I split the reconciliation job into fetch, match and write.",
                     assessment={"quality": 2, "ack": "Split the reconciliation job, got it.",
                                 "probe": "What did you do to split the reconciliation job into fetch, match and write?"})
    assert len(render(echo, lang="en-IN")) == 1


def test_reworded_follow_up_counts_as_a_repeat():
    assert _overlap("Which microservice or component did you target?", "what specific microservice or component did you target") >= 0.6
    assert _overlap("What did you do after finding the cache with no eviction?", "what part of the toy pipeline did you build") < 0.6


def test_translated_question_must_be_a_question():
    assert not _usable_question("एक बार आपको किसी नए उपकरण को जल्दी सीखना पड़ा था.", "hi-IN")
    assert _usable_question("आपने हाल में कोई नई तकनीक जल्दी कैसे सीखी?", "hi-IN")
    assert _usable_question("अपने किसी प्रोजेक्ट के बारे में बताइए।", "hi-IN")


def test_hindi_role_question_is_answered_from_the_recruiters_facts():
    r = roleqa.answer("क्या यह रोल हाइब्रिड है?", FACTS)
    assert r["matched"] and "hybrid" in r["answer"]
    line = render(Directive("qa_answer", assessment={"fact": r["answer"], "last": False}), lang="hi-IN")
    assert line[0].startswith("रोल की जानकारी में लिखा है:") and "hybrid" in line[0]
