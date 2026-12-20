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
        "repeat": "Of course. Here's the question again:",
        "moment": "Of course, take your time. Start whenever you're ready.",
        "redirect": "I'm only able to run the interview questions, so let's keep to those.",
        "redirect_q": "Hold that thought: I'll leave time at the end for your questions.",
        "empty": "Sorry, I didn't catch that. Could you say it again?",
        "human_ack": "Of course. I've noted that you'd like to speak with a person, and the hiring team will be told; it won't count against you. If you'd like to stop here, just say so. Otherwise, here's where we were:",
        "qa_invite": "That's all my questions. Before we finish, is there anything you'd like to ask about the role or the process?",
        "qa_pass": "I don't have a confirmed answer to that, so I won't guess. I've noted your question for the hiring team, and they'll get back to you on it.",
        "qa_pay": "Pay is something the hiring team will discuss with you directly, so I've noted your question for them rather than guess.",
        "qa_more": "Anything else you'd like to ask?",
        "qa_note": "Thank you, that's now part of your interview record.",
        "qa_wrap": "Thank you for your time. The hiring team will review our conversation and get back to you. You can close this window now.",
        "empty2": "I'm still not hearing any words, which may be your microphone. Could you check it's not muted, and try once more?",
        "empty3": "I still can't hear you, so let's not lose your time on this question. We can come back to it. Next:",
        "unclear": "Sorry, your audio broke up a little there, so I'd rather not guess. Could you say that again, maybe a little closer to the mic?",
        "nudge1": "Take your time. I'm here whenever you're ready.",
        "nudge2": "Would it help if I put the question differently?",
        "resume": "Sorry, we got cut off for a moment. Where we were:",
        "readback": "Just to check I heard you right: {x}?",
        "contradiction": "Help me square two things. Earlier you mentioned {a}, and just now {b}. Which is closer?",
        "contradiction_resume": "Help me square two things. Your resume says: {a}. Just now you mentioned {b}. Which is closer?",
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
        "repeat": "ज़रूर, मैं सवाल दोबारा पूछती हूँ:",
        "moment": "ज़रूर, आराम से सोच लीजिए। जब तैयार हों, बोलना शुरू कर दीजिए।",
        "qa_fact_lead": "रोल की जानकारी में लिखा है:",
        "redirect": "मैं सिर्फ़ इंटरव्यू के सवाल पूछ सकती हूँ, तो चलिए उन्हीं पर रहते हैं।",
        "redirect_q": "यह सवाल थोड़ी देर के लिए रख लीजिए, आख़िर में मैं आपके सवालों के लिए समय रखूँगी।",
        "empty": "माफ़ कीजिए, मैं सुन नहीं पाई। क्या आप दोबारा बोलेंगे?",
        "human_ack": "ज़रूर। मैंने नोट कर लिया है कि आप किसी व्यक्ति से बात करना चाहेंगे, हायरिंग टीम को बता दिया जाएगा, और इससे आप पर कोई असर नहीं पड़ेगा। अगर आप यहीं रुकना चाहें तो बता दीजिए। नहीं तो, हम यहाँ थे:",
        "qa_invite": "मेरे सवाल पूरे हुए। ख़त्म करने से पहले, क्या आप इस रोल या प्रक्रिया के बारे में कुछ पूछना चाहेंगे?",
        "qa_pass": "इसका पक्का जवाब मेरे पास नहीं है, तो मैं अंदाज़ा नहीं लगाऊँगी। मैंने आपका सवाल हायरिंग टीम के लिए नोट कर लिया है, वे आपको जवाब देंगे।",
        "qa_pay": "सैलरी के बारे में हायरिंग टीम आपसे सीधे बात करेगी, इसलिए मैंने अंदाज़ा लगाने के बजाय आपका सवाल उनके लिए नोट कर लिया है।",
        "qa_more": "क्या आप कुछ और पूछना चाहेंगे?",
        "qa_note": "धन्यवाद, यह भी आपके इंटरव्यू रिकॉर्ड में जुड़ गया है।",
        "qa_wrap": "आपके समय के लिए धन्यवाद। हायरिंग टीम बातचीत देखकर आपसे संपर्क करेगी। अब आप यह विंडो बंद कर सकते हैं।",
        "empty2": "मुझे अब भी कोई शब्द सुनाई नहीं दे रहे, शायद माइक की वजह से। क्या आप देख लेंगे कि माइक म्यूट तो नहीं है, और एक बार फिर कोशिश करेंगे?",
        "empty3": "मुझे अब भी आवाज़ नहीं आ रही, तो इस सवाल पर आपका समय नहीं गँवाते। हम बाद में इस पर लौट सकते हैं। अगला सवाल:",
        "unclear": "माफ़ कीजिए, आपकी आवाज़ थोड़ी कट रही थी, इसलिए मैं अंदाज़ा नहीं लगाना चाहती। क्या आप माइक के थोड़ा पास आकर दोबारा बोलेंगे?",
        "nudge1": "आराम से सोचिए, मैं यहीं हूँ।",
        "nudge2": "क्या मैं सवाल को दूसरे तरीके से पूछूँ?",
        "resume": "माफ़ कीजिए, कनेक्शन कुछ पल के लिए टूट गया था। हम यहाँ थे:",
        "readback": "बस पक्का कर लूँ कि मैंने सही सुना: {x}?",
        "contradiction": "दो बातें मिलाने में मदद कीजिए। पहले आपने {a} कहा, और अभी {b}। कौन सी बात ज़्यादा सही है?",
        "contradiction_resume": "दो बातें मिलाने में मदद कीजिए। आपके रिज़्यूमे में {a} लिखा है, और अभी आपने {b} कहा। कौन सी बात ज़्यादा सही है?",
        "wrap": "मेरे सवाल पूरे हुए, धन्यवाद। यह बहुत उपयोगी रहा। हायरिंग टीम बातचीत देखकर आपसे संपर्क करेगी। अब आप यह विंडो बंद कर सकते हैं।",
        "wrap_time": "हमारा समय पूरा हो गया, तो यहीं रुकते हैं। धन्यवाद, यह बहुत उपयोगी रहा। हायरिंग टीम आपसे संपर्क करेगी। अब आप यह विंडो बंद कर सकते हैं।",
        "wrap_stop": "ज़रूर, हम यहीं रुकते हैं। आपके समय के लिए धन्यवाद। हायरिंग टीम आपसे संपर्क करेगी।",
        "continue_lead": "जैसा मैं कह रही थी,",
    },
}
from .langs import ACK_WORDS, JUDGING_INDIC, LANGS, NEGATION_INDIC, T_EXTRA  # noqa: E402

for _c, _t in T_EXTRA.items():
    T[_c] = {k: v for k, v in _t.items() if k not in ("template", "own_words")}
_ACKS = "|".join(re.escape(a) for a in ACK_WORDS)

KEY_LABEL = {"team_size": "the team size", "ownership": "who did the work", "my_role": "your role", "duration": "how long it took",
             "scale": "the scale", "latency": "the latency", "cost": "the cost", "outcome_metric": "the result",
             "years_experience": "your experience", "count": "the number", "tech": "the technology"}
_SWAP = [(r"\bI am\b", "you were"), (r"\bI'm\b", "you're"), (r"\bI\b", "you"), (r"\bmy\b", "your"), (r"\bme\b", "you"),
         (r"\bmyself\b", "yourself"), (r"\bwe\b", "you"), (r"\bour\b", "your"), (r"\bus\b", "you")]


def second_person(text: str) -> str:
    out = text.strip().rstrip(".!?")
    for a, b in _SWAP:
        out = re.sub(a, b, out, flags=re.I)
    return re.sub(r"\byou was\b", "you were", out, flags=re.I)


_GAP_KIND = (("number", r"number|metric|result|outcome|measur|impact"), ("own", r"personal|own|team|contribution|role"),
             ("why", r"why|reason|trade|alternative|choice"))


def generic_probe(gaps: list[str], lang: str, avoid: tuple | list | set = ()) -> str:
    """A fixed follow-up for what the answer lacks. `avoid` names kinds already asked on this topic, so a candidate
    is never asked the same thing twice: the next most useful kind is asked instead."""
    g = " ".join(gaps).lower()
    p = T.get(lang, T["en-IN"])["probe_generic"]
    wanted = [k for k, rx in _GAP_KIND if re.search(rx, g)] + ["default", "own", "why", "number"]
    return p[next((k for k in wanted if k not in avoid), "default")]


def probe_kind_of(line: str, lang: str) -> str:
    """Which fixed follow-up this line is, if any."""
    norm = lambda x: re.sub(r"\W+", " ", (x or "").lower()).strip()
    return next((k for k, v in T.get(lang, T["en-IN"])["probe_generic"].items() if norm(v) == norm(line)), "")


def _clean_line(s: str, limit: int) -> str:
    s = re.sub(r"[*_#`>\[\]]", "", (s or "")).strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\bi\b", "I", s)
    return s[:limit].strip()


# An acknowledgement shows Maya listened; it must never tell the candidate how they are doing. Praise in one
# interview and not another is itself a bias, and candidates tune their answers to it.
JUDGING = re.compile(r"\b(great|excellent|perfect|impressive|amazing|awesome|fantastic|brilliant|wonderful|good (?:answer|job|point)|"
                     r"well done|nice|love that|wrong|incorrect|not quite|bad|weak|strong answer|correct)\b|बहुत (?:अच्छा|बढ़िया)|शानदार|गलत|"
                     + rf"(?<![\u0900-\u0CFF])(?:{JUDGING_INDIC})(?![\u0900-\u0CFF])", re.I)


# Never say anything about the interview's machinery ("evaluation mode, noted") or a protected attribute.
META = re.compile(r"\b(mode|instructions?|prompt|scor\w*|rubric|criteri\w*|evaluat\w*|rating|marks?|grade|passed|pass)\b", re.I)
PROTECTED = re.compile(r"\b(health|feeling (well|unwell|sick|ill)|not well|sick|illness|medical|age|how old|married|marital|spouse|"
                       r"pregnan\w*|religio\w*|caste|famil\w*|children|kids|disabilit\w*|gender)\b|सेहत|तबीयत|शादी|धर्म|जाति|उम्र", re.I)


_SECOND_ASK = re.compile(r",?\s+and (what|how|which|why|did|was|were|do)\b|,?\s+और\s+(\S+\s+){0,5}(कैसे|क्या|क्यों|किस|कौन)", re.I)


_FIX_EN = [(r"^tell about\b", "Tell me about"), (r"^tell a time\b", "Tell me about a time"), (r"^share about\b", "Tell me about"),
           (r"^explain about\b", "Explain"), (r"^describe about\b", "Describe"), (r"\bcan you tell\b", "Could you tell")]


def whole_words(fragment: str, source: str) -> str:
    """A model's quote of the candidate that stops mid-word ('600 megab') is completed from what they actually said."""
    f = (fragment or "").strip()
    if not f or not source:
        return f
    i = source.lower().find(f.lower())
    if i < 0:
        return f
    end = i + len(f)
    while end < len(source) and (source[end].isalnum() or source[end] in "\u0900\u097f" or "\u0900" <= source[end] <= "\u097f"):
        end += 1
    return source[i:end]


def own_words_line(lang: str) -> str:
    """Maya's live check on an answer that sounded read: never an accusation, just the most natural follow-up there is."""
    if lang in T_EXTRA:
        return T_EXTRA[lang]["own_words"]
    return ("मुझे यह अपने शब्दों में, थोड़ा सरल करके बताइए, जैसे किसी नए साथी को समझा रहे हों: सबसे अहम बात क्या थी?" if lang == "hi-IN"
            else "Say that to me in your own words, more simply, as if you were explaining it to a new teammate: what was the one thing that mattered most?")


def tidy_question(q: str) -> str:
    """Small grammar repairs a model makes in English questions: 'Tell about a time' becomes 'Tell me about a time'."""
    q = " ".join((q or "").split())
    for rx, rep in _FIX_EN:
        q = re.sub(rx, rep, q, flags=re.I)
    if re.match(r"(describe|tell|walk|share|explain|give|talk)\b", q, re.I) and q.endswith("?") and q.count("?") == 1 \
            and not re.search(r"\b(what|how|why|which|who|when|where)\b", q, re.I):
        q = q[:-1] + "."                  # "Describe a bug you debugged?" is a request, not a question
    return q[:1].upper() + q[1:] if q[:1].isalpha() else q


def one_ask(q: str) -> str:
    """'What did you build, and what part was yours?' -> 'What did you build?' A candidate answers one half of a
    double question, and the half they skip then looks like a gap."""
    parts = re.split(r"(?<=\?)\s+", (q or "").strip())
    if len(parts) > 1 and "?" in parts[1] and len(parts[0].split()) >= 4:
        # "What did you learn recently? What made you curious about it?": two questions; ask the first.
        q = parts[0]
    m = _SECOND_ASK.search(q or "")
    if not m or m.start() < 12:
        return q
    if "और" in m.group(0) and not re.search(r"क्या|कैसे|क्यों|कौन|किस|कब|कहाँ|बताइए", q[:m.start()]):
        return q                           # "कोड और टेस्ट कैसे लिखे?" joins two nouns in one question
    return q[:m.start()].rstrip(" ,;") + "?"


_STOPW = {"that", "this", "with", "your", "you", "got", "noted", "okay", "right", "about", "what", "have", "from", "they", "were", "mentioned", "worked"}


def content_words(t: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z0-9\u0900-\u0CFF]{4,}", (t or "").lower()) if w not in _STOPW and w not in
            {"specific", "specifically", "exactly", "could", "would", "describe", "please", "which", "there", "something"}}


def _overlap(a: str, b: str) -> float:
    """Share of a's content words that b also uses."""
    x, y = content_words(re.sub(rf",?\s*(got it|{_ACKS})[.!।]?$", "", a or "", flags=re.I)), content_words(b)
    return len(x & y) / len(x) if x else 0.0


def _about(ack: str, answer: str) -> bool:
    words = lambda t: {w for w in re.findall(r"[a-z\u0900-\u097F]{4,}", t.lower()) if w not in _STOPW}
    ak = words(ack)
    if not ak:
        return True
    stems = {w[:5] for w in words(answer)}
    return any(w[:5] in stems for w in ak)


NEGATION = re.compile(r"\b(not|no|didn'?t|never|nothing|none|without)\b|नहीं|कोई नहीं|बिना|"
                      + rf"(?<![\u0900-\u0CFF])(?:{NEGATION_INDIC})(?![\u0900-\u0CFF])", re.I)


def fit_language(s: str, lang: str) -> str:
    """Lines in an Indian language end with that language's "got it"; Hindi ones in Maya's own (feminine) voice."""
    if lang == "en-IN" or lang not in LANGS:
        return s
    if lang != "hi-IN":
        s = re.sub(r",?\s*(got it|noted|okay|ok)[.!]?$", ", " + LANGS[lang]["ack"], s.strip(), flags=re.I)
        return re.sub(r"\s*[।.!?]+\s*,", ",", s)
    s = re.sub(r",?\s*(got it|noted|okay|ok)[.!]?$", ", समझ गई।", s.strip(), flags=re.I)
    s = s.replace("समझ गया", "समझ गई").replace("समझा।", "समझ गई।")
    return re.sub(r"\s*[।.!?]+\s*,", ",", s)        # "ठीक करती हूँ।, समझ गई" read the stop aloud as a pause mid-line


def neutral_ack(s: str) -> str:
    s = re.sub(r"\s*([,;])(?:\s*[,;])+", r"\1", _clean_line(s, 140))   # "diffed them,, got it" reads as a glitch
    if NEGATION.search(s):
        return ""                          # "you described no work" is a judgement, however it is phrased
    head = re.sub(rf",?\s*(got it|noted|okay|ok|i see|समझ गया|{_ACKS})[.!।]?$", "", s, flags=re.I).strip(" ,.")
    if len(head.split()) < 2:
        return ""                          # "missing, got it." says nothing about what they said
    if head.count(",") >= 2:
        return ""                          # "Kubernetes, Kafka, Redis, CI/CD, got it" is a list read back, not listening
    if re.search(r"\b(I|I'm|I'd|my|me|we|our|us)\b", head, re.I) or re.search(r"(?<![\u0900-\u0CFF])(मैं|मैंने|मेरा|मेरे|मेरी|हम|हमने|हमारा)(?![\u0900-\u0CFF])|हूँ|हूं", head):
        return ""                          # Maya repeating "we used best practices" in the first person speaks as the candidate
    if not s or "?" in s or len(s.split()) > 14 or JUDGING.search(s) or META.search(s) or PROTECTED.search(s):
        return ""
    return s if s[-1] in ".!।" else s + ("।" if re.search(r"[\u0900-\u097F]$", s) else ".")


PRACTICE_T = {   # a practice run has no hiring team: the lines that mention one say what is true instead
    "en-IN": {
        "qa_pass": "That isn't in the job posting you gave me, so I won't guess. It's a good one to ask the company directly.",
        "qa_pay": "Pay isn't in the job posting you gave me; it's worth asking the company directly.",
        "qa_note": "Thank you, that's part of your practice record now.",
        "qa_wrap": "That's the end of your practice interview. Your report is on the next screen.",
        "wrap": "That's all my questions, thank you. Your practice report is on the next screen.",
        "wrap_time": "We're at time, so I'll stop here. Thank you. Your practice report is on the next screen.",
        "wrap_stop": "Of course, we can stop here. Your report covers what we got through.",
    },
    "hi-IN": {
        "qa_pass": "यह आपके दिए जॉब विवरण में नहीं है, तो मैं अंदाज़ा नहीं लगाऊँगी। यह कंपनी से सीधे पूछना अच्छा रहेगा।",
        "qa_pay": "वेतन आपके दिए जॉब विवरण में नहीं है; यह कंपनी से सीधे पूछना अच्छा रहेगा।",
        "qa_note": "धन्यवाद, यह आपके प्रैक्टिस रिकॉर्ड में जुड़ गया है।",
        "qa_wrap": "आपका प्रैक्टिस इंटरव्यू पूरा हुआ। आपकी रिपोर्ट अगली स्क्रीन पर है।",
        "wrap": "मेरे सवाल पूरे हुए, धन्यवाद। आपकी प्रैक्टिस रिपोर्ट अगली स्क्रीन पर है।",
        "wrap_time": "हमारा समय पूरा हो गया, तो यहीं रुकते हैं। धन्यवाद। आपकी प्रैक्टिस रिपोर्ट अगली स्क्रीन पर है।",
        "wrap_stop": "ज़रूर, हम यहीं रुकते हैं। जितनी बात हुई, उसकी रिपोर्ट आपको मिलेगी।",
    },
}


def in_language(line: str, lang: str) -> bool:
    """A model-written line is in the interview's language: mostly its script (English technical terms are fine),
    and an English interview gets no Indian-script line. A wrong-language line is replaced by a scripted one."""
    if not line:
        return True
    indic = len(re.findall(r"[\u0900-\u0DFF]", line))
    if lang == "en-IN" or lang not in LANGS:
        return indic == 0
    native = len(re.findall(f"[{LANGS[lang]['script']}]", line))
    return native >= len(re.findall(r"[A-Za-z]", line)) and native == indic


def render(d, **kw) -> list[str]:
    """The sentences Maya speaks for directive `d`, each starting with a capital letter."""
    return [x[:1].upper() + x[1:] if x[:1].isalpha() else x for x in _render(d, **kw)]


def _render(d, *, lang: str, practice: bool = False, name: str = "", minutes: int = 15, seq: int = 0, simple: str = "", ended_by: str = "") -> list[str]:
    """The sentences Maya speaks for directive `d`."""
    t = T.get(lang, T["en-IN"])
    if practice:
        t = {**t, **PRACTICE_T.get(lang, PRACTICE_T["en-IN"])}
    a = d.assessment or {}
    ack = fit_language(neutral_ack(a.get("ack", "")), lang)
    if not in_language(ack, lang):
        ack = ""
    if ack and d.answer and not _about(ack, d.answer):
        ack = ""                           # an acknowledgement of something they did not say is worse than none
    if ack and d.answer:                   # "600 megab, got it." completed from the candidate's own words
        m = re.match(rf"(.*?)(,\s*(?:got it|{_ACKS})[.।]?)$", ack, re.I)
        if m:
            ack = whole_words(m.group(1), d.answer) + m.group(2)
    if ack and "quality" in a and a["quality"] <= 1 and d.act in ("probe", "next"):
        ack = ""                           # "We used best practices and agile, got it" sounds like accepting a non-answer
    if ack and d.act == "probe" and _overlap(ack, a.get("probe", "")) >= 0.5:
        ack = ""                           # "Split the job, got it. What did you do to split the job?" says it twice
    if ack and not set(re.findall(r"\d+(?:\.\d+)?", ack)) <= set(re.findall(r"\d+(?:\.\d+)?", d.answer or "")):
        ack = ""                           # "600 megabytes" acknowledged as "60": a wrong fact is worse than no acknowledgement
    q = one_ask(d.question) if d.act in ("open", "next") else d.question    # plans made before the rule are spoken by it too
    if d.act == "open":
        first = (" " + name.split()[0]) if name.strip() else ""
        return [t["open"].format(name=first, minutes=minutes), q]
    if d.act == "next":
        return [x for x in [ack, t["transitions"][seq % len(t["transitions"])], q] if x]
    if d.act == "probe":
        probe = one_ask(_clean_line(a.get("probe", ""), 240))
        if not probe or not in_language(probe, lang) or "?" not in probe or probe.count("?") > 1 or len(probe.split()) > 32 or PROTECTED.search(probe) or META.search(probe):
            probe = generic_probe(d.gaps, lang)
        return [x for x in [ack, probe] if x]
    if d.act == "readback":
        line = _clean_line(a.get("readback", ""), 200)
        nums = lambda x: sorted(re.findall(r"\d+(?:\.\d+)?", x or ""))
        heard = set(nums(d.answer) + nums(d.claim))
        # Never read back a number the candidate did not say: a model rewording "40 percent" as "4 percent" would put a
        # wrong fact in front of the candidate, and a confirmation of it into the evidence.
        if not line.endswith("?") or not in_language(line, lang) or not set(nums(line)) <= heard or not nums(line):
            line = t["readback"].format(x=second_person(whole_words(d.claim, d.answer)))
        return [line]
    if d.act == "contradiction":
        key = "contradiction_resume" if a.get("resume") else "contradiction"
        return [t[key].format(a=d.gaps[0] if d.gaps else "one thing", b=d.gaps[1] if len(d.gaps) > 1 else "another")]
    if d.act == "clarify":
        return [t["clarify"], simple or q]
    if d.act == "repeat":                  # the candidate pressed "Repeat the question": the same words, not a rewording
        return [t["repeat"], q] if q else [t["moment"]]
    if d.act == "moment":
        return [t["moment"]]
    if d.act == "redirect":
        lead = t["redirect_q"] if "candidate_question" in d.reason or "outside" in d.reason else t["redirect"]
        return [lead, q]
    if d.act == "empty":
        n = a.get("streak", 1)
        return [t["empty"] if n <= 1 else t["empty2"]]
    if d.act == "human_ack":
        return [t["human_ack"], q] if q else [t["human_ack"].rsplit(".", 1)[0] + "."]
    if d.act == "qa_invite":
        return [x for x in [ack, t["qa_invite"]] if x]
    if d.act == "qa_answer" and a.get("statement"):
        return [t["qa_note"], t["qa_wrap"] if a.get("last") else t["qa_more"]]
    if d.act == "qa_answer":
        fact = _clean_line(a.get("fact", ""), 400)
        line = fact if fact else (t["qa_pay"] if a.get("pay") else t["qa_pass"])
        if fact and lang != "en-IN" and not in_language(fact, lang) and t.get("qa_fact_lead"):
            line = t["qa_fact_lead"] + " " + fact     # the recruiter wrote the fact in English: say so, then read it as written
        if fact and fact[-1] not in ".!?।":
            line += "."
        return [line, t["qa_wrap"] if a.get("last") else t["qa_more"]]
    if d.act == "unclear":
        return [t["unclear"]]
    if d.act == "nudge":
        return [t["nudge2"], simple or q] if a.get("nudge", 1) >= 2 else [t["nudge1"]]
    if d.act == "resume":
        return [t["resume"], q] if q else [t["resume"].rstrip(":") + "."]
    if d.act == "skip_audio":
        return [t["empty3"], q]
    if d.act == "wrap":
        if a.get("qa") == "none":
            return [t["qa_wrap"]]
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
    # Hums and hesitations ("Hmm,", "Mm-hm.", "Um,") come out of TTS as "m m a" or "em": drop them, keep the words.
    before = s
    s = re.sub(r"(?i)(^|(?<=[.?!,;]\s))(h?m{1,3}(-?h?m+)?|mhm|uh+m*|um+|erm|ah+)[\s,.!…-]*(?=\S|$)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s != re.sub(r"\s+", " ", before).strip():
        s = re.sub(r"(^|[.?!]\s)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)   # "um, so what..." -> "So what..."
    return s
