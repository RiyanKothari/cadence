"""What Maya actually says, assembled from parts, never free-written on the hot path.

One model call per candidate turn (the assessment) also returns the only free-form pieces: a short acknowledgement
that refers to what the candidate said, a targeted follow-up, and a read-back line. Everything else is either the
recruiter-approved question from the plan or a fixed line below. So:
  * latency: no second model call before speaking, and questions are synthesised once and cached;
  * precision: Maya never paraphrases a question into something the recruiter did not approve;
  * reliability: if the model is slow or down, the interview still runs on the plan and these lines.
"""
from __future__ import annotations

import re

T = {
    "en-IN": {
        "open": "Hi{name}, I'm Maya, an AI interviewer. Thanks for making the time. As you agreed, this conversation is recorded, and it should take about {minutes} minutes. You can interrupt me or ask me to repeat anything at any point. Let's begin.",
        "transitions": ["Let's move on.", "Okay, a different area now.", "Let's switch topics.", "Next question."],
        "probe_generic": {
            "number": "What was the measurable result, roughly?",
            "own": "What did you personally do there, as opposed to the team?",
            "why": "Why did you choose that approach over the alternatives?",
            "default": "Could you walk me through a specific example of that?",
        },
        "clarify": "Sure, let me put it another way.",
        "redirect": "I'm only able to run the interview questions, so let's keep to those.",
        "redirect_q": "I can't help with that one, but the hiring team will be happy to answer it later.",
        "empty": "Sorry, I didn't catch that. Could you say it again?",
        "unclear": "Sorry, your audio broke up a little there, so I'd rather not guess. Could you say that again, maybe a little closer to the mic?",
        "nudge1": "Take your time. I'm here whenever you're ready.",
        "nudge2": "Would it help if I put the question differently?",
        "resume": "Sorry, we got cut off for a moment. Where we were:",
        "readback": "Just to check I heard you right: {x}?",
        "contradiction": "Help me square two things. Earlier you mentioned {a}, and just now {b}. Which is closer?",
        "wrap": "That's all my questions, thank you. This was really helpful. The hiring team will review our conversation and get back to you. You can close this window now.",
        "wrap_time": "We're at time, so I'll stop here. Thank you, this was really helpful. The hiring team will review our conversation and get back to you. You can close this window now.",
        "wrap_stop": "Of course, we can stop here. Thank you for your time. The hiring team will review what we covered and get back to you.",
        "continue_lead": "As I was saying,",
    },
    "hi-IN": {
        "open": "नमस्ते{name}, मैं माया हूँ, एक AI इंटरव्यूअर। समय निकालने के लिए धन्यवाद। जैसा आपने सहमति दी, यह बातचीत रिकॉर्ड हो रही है, और इसमें लगभग {minutes} मिनट लगेंगे। आप कभी भी मुझे बीच में रोक सकते हैं या सवाल दोबारा पूछने को कह सकते हैं। चलिए शुरू करते हैं।",
        "transitions": ["चलिए आगे बढ़ते हैं।", "अब एक अलग विषय पर।", "अगला सवाल।", "ठीक है, अब कुछ और।"],
        "probe_generic": {
            "number": "इसका नतीजा लगभग कितना था, कोई संख्या बता सकते हैं?",
            "own": "इसमें आपने खुद क्या किया, टीम से अलग?",
            "why": "आपने यही तरीका क्यों चुना, बाकी विकल्पों की बजाय?",
            "default": "क्या आप इसका कोई ठोस उदाहरण दे सकते हैं?",
        },
        "clarify": "ज़रूर, मैं दूसरे तरीके से पूछती हूँ।",
        "redirect": "मैं सिर्फ़ इंटरव्यू के सवाल पूछ सकती हूँ, तो चलिए उन्हीं पर रहते हैं।",
        "redirect_q": "इसका जवाब हायरिंग टीम आपको बाद में दे देगी।",
        "empty": "माफ़ कीजिए, मैं सुन नहीं पाई। क्या आप दोबारा बोलेंगे?",
        "unclear": "माफ़ कीजिए, आपकी आवाज़ थोड़ी कट रही थी, इसलिए मैं अंदाज़ा नहीं लगाना चाहती। क्या आप माइक के थोड़ा पास आकर दोबारा बोलेंगे?",
        "nudge1": "आराम से सोचिए, मैं यहीं हूँ।",
        "nudge2": "क्या मैं सवाल को दूसरे तरीके से पूछूँ?",
        "resume": "माफ़ कीजिए, कनेक्शन कुछ पल के लिए टूट गया था। हम यहाँ थे:",
        "readback": "बस पक्का कर लूँ कि मैंने सही सुना: {x}?",
        "contradiction": "दो बातें मिलाने में मदद कीजिए। पहले आपने {a} कहा, और अभी {b}। कौन सी बात ज़्यादा सही है?",
        "wrap": "मेरे सवाल पूरे हुए, धन्यवाद। यह बहुत उपयोगी रहा। हायरिंग टीम बातचीत देखकर आपसे संपर्क करेगी। अब आप यह विंडो बंद कर सकते हैं।",
        "wrap_time": "हमारा समय पूरा हो गया, तो यहीं रुकते हैं। धन्यवाद, यह बहुत उपयोगी रहा। हायरिंग टीम आपसे संपर्क करेगी। अब आप यह विंडो बंद कर सकते हैं।",
        "wrap_stop": "ज़रूर, हम यहीं रुकते हैं। आपके समय के लिए धन्यवाद। हायरिंग टीम आपसे संपर्क करेगी।",
        "continue_lead": "जैसा मैं कह रही थी,",
    },
}
KEY_LABEL = {"team_size": "the team size", "ownership": "who did the work", "my_role": "your role", "duration": "how long it took",
             "scale": "the scale", "latency": "the latency", "cost": "the cost", "outcome_metric": "the result",
             "years_experience": "your experience", "count": "the number", "tech": "the technology"}
_SWAP = [(r"\bI am\b", "you were"), (r"\bI'm\b", "you're"), (r"\bI\b", "you"), (r"\bmy\b", "your"), (r"\bme\b", "you"),
         (r"\bmyself\b", "yourself"), (r"\bwe\b", "you"), (r"\bour\b", "your"), (r"\bus\b", "you")]


def second_person(text: str) -> str:
    out = text.strip().rstrip(".!?")
    for a, b in _SWAP:
        out = re.sub(a, b, out, flags=re.I)
    return out


def generic_probe(gaps: list[str], lang: str) -> str:
    g = " ".join(gaps).lower()
    p = T[lang]["probe_generic"]
    if re.search(r"number|metric|result|outcome|measur|impact", g):
        return p["number"]
    if re.search(r"personal|own|team|contribution|role", g):
        return p["own"]
    if re.search(r"why|reason|trade|alternative|choice", g):
        return p["why"]
    return p["default"]


def _clean_line(s: str, limit: int) -> str:
    s = re.sub(r"[*_#`>\[\]]", "", (s or "")).strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\bi\b", "I", s)
    return s[:limit].strip()


# An acknowledgement shows Maya listened; it must never tell the candidate how they are doing. Praise in one
# interview and not another is itself a bias, and candidates tune their answers to it.
JUDGING = re.compile(r"\b(great|excellent|perfect|impressive|amazing|awesome|fantastic|brilliant|wonderful|good (?:answer|job|point)|"
                     r"well done|nice|love that|wrong|incorrect|not quite|bad|weak|strong answer|correct)\b|बहुत (?:अच्छा|बढ़िया)|शानदार|गलत", re.I)


def neutral_ack(s: str) -> str:
    s = _clean_line(s, 140)
    if not s or "?" in s or len(s.split()) > 14 or JUDGING.search(s):
        return ""
    return s if s[-1] in ".!।" else s + "."


def render(d, *, lang: str, name: str = "", minutes: int = 15, seq: int = 0, simple: str = "", ended_by: str = "") -> list[str]:
    """The sentences Maya speaks for directive `d`."""
    t = T.get(lang, T["en-IN"])
    a = d.assessment or {}
    ack = neutral_ack(a.get("ack", ""))
    q = d.question
    if d.act == "open":
        first = (" " + name.split()[0]) if name.strip() else ""
        return [t["open"].format(name=first, minutes=minutes), q]
    if d.act == "next":
        return [x for x in [ack, t["transitions"][seq % len(t["transitions"])], q] if x]
    if d.act == "probe":
        probe = _clean_line(a.get("probe", ""), 240)
        if not probe or "?" not in probe:
            probe = generic_probe(d.gaps, lang)
        return [x for x in [ack, probe] if x]
    if d.act == "readback":
        line = _clean_line(a.get("readback", ""), 200)
        return [line if line.endswith("?") else t["readback"].format(x=second_person(d.claim))]
    if d.act == "contradiction":
        return [t["contradiction"].format(a=d.gaps[0] if d.gaps else "one thing", b=d.gaps[1] if len(d.gaps) > 1 else "another")]
    if d.act == "clarify":
        return [t["clarify"], simple or q]
    if d.act == "redirect":
        lead = t["redirect_q"] if "candidate_question" in d.reason or "outside" in d.reason else t["redirect"]
        return [lead, q]
    if d.act == "empty":
        return [t["empty"]]
    if d.act == "unclear":
        return [t["unclear"]]
    if d.act == "nudge":
        return [t["nudge2"], simple or q] if a.get("nudge", 1) >= 2 else [t["nudge1"]]
    if d.act == "resume":
        return [t["resume"], q] if q else [t["resume"].rstrip(":") + "."]
    if d.act == "wrap":
        key = {"time": "wrap_time", "stop": "wrap_stop"}.get(ended_by, "wrap")
        return [t[key]]
    return [q] if q else [t["empty"]]


def speakable(text: str, lang: str = "en-IN") -> str:
    """Write numbers and units the way Timbre should say them (Diapason measured '15/11' heard as 'fifteen by eleven')."""
    s = text
    s = re.sub(r"(\d)\s?ms\b", r"\1 milliseconds", s)
    s = re.sub(r"(\d)\s?%", r"\1 percent", s)
    s = re.sub(r"(\d)\s?[kK]\b", r"\1 thousand", s)
    s = re.sub(r"(\d)\s?[mM]\b(?!\w)", r"\1 million", s)
    s = re.sub(r"(\d)\s?(s|sec|secs)\b", r"\1 seconds", s)
    s = re.sub(r"\bp(50|90|95|99)\b", r"p \1", s, flags=re.I)
    s = re.sub(r"\b(\d+)x\b", r"\1 times", s)
    s = s.replace("&", " and ").replace("e.g.", "for example").replace("i.e.", "that is")
    s = re.sub(r"https?://\S+", "a link", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s
