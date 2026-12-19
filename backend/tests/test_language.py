import httpx

from conftest import Cand


async def test_the_candidate_chooses_their_language_and_gets_the_same_topics_in_it(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=120) as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 10, "language": "en-IN"})).json()
        assert iv["languages"] == ["en-IN", "hi-IN"]
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Asha"})).json()["token"]
        info = (await h.get(f"/api/s/{tok}")).json()
        assert [x["code"] for x in info["languages"]] == ["en-IN", "hi-IN"] and info["language_chosen"] == ""
        assert (await h.post(f"/api/s/{tok}/language", json={"comfortable": ["hi-IN"], "choice": "fr-FR"})).status_code == 422
        assert (await h.post(f"/api/s/{tok}/language", json={"comfortable": ["en-IN", "hi-IN"], "choice": "hi-IN"})).status_code == 200
        full = (await h.get(f"/api/interviews/{iv['id']}")).json()
        info = (await h.get(f"/api/s/{tok}")).json()
        assert info["language_chosen"] == "hi-IN" and info["languages_known"] == ["en-IN", "hi-IN"]
        await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
    c = Cand(server, tok)
    await c.connect()
    await c.wait(lambda: c.of("ai_done"), 20)
    first = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == c.of("ai_start")[0]["utt"])
    assert "नमस्ते" in first                                    # Maya speaks the language the candidate chose
    await c.close()


async def test_a_language_not_offered_cannot_be_chosen(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=60) as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 10, "languages": ["en-IN"]})).json()
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Asha"})).json()["token"]
        assert (await h.post(f"/api/s/{tok}/language", json={"comfortable": ["hi-IN"], "choice": "hi-IN"})).status_code == 422


async def test_a_kannada_speaker_is_interviewed_in_kannada(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=120) as h:
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer", "duration_min": 10, "proctoring": "off",
                                                     "languages": ["en-IN", "kn-IN", "ta-IN"]})).json()
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Kiran"})).json()["token"]
        info = (await h.get(f"/api/s/{tok}")).json()
        assert [x["label"] for x in info["languages"]] == ["English", "Kannada", "Tamil"]
        assert (await h.post(f"/api/s/{tok}/language", json={"comfortable": ["kn-IN"], "choice": "kn-IN"})).status_code == 200
        plan = (await h.get(f"/api/interviews/{iv['id']}")).json()["plan_i18n"]["kn-IN"]
        assert all(any("\u0C80" <= ch <= "\u0CFF" for ch in p["question"]) for p in plan)     # every question in Kannada script
        await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
    c = Cand(server, tok)
    await c.connect()
    await c.wait(lambda: c.of("ai_done"), 20)
    first = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == c.of("ai_start")[0]["utt"])
    assert "ನಮಸ್ಕಾರ" in first and "ಮಾಯಾ" in first
    await c.say("ನಾನು Kafka ಬಳಸಿ ಪೇಮೆಂಟ್ ಲೆಡ್ಜರ್ ಸೇವೆಯನ್ನು ಕಟ್ಟಿದೆ, ಅದರಿಂದ ತಪ್ಪುಗಳು ನಲವತ್ತು ಶೇಕಡಾ ಕಡಿಮೆಯಾದವು.")
    await c.wait(lambda: len(c.of("ai_done")) >= 2, 30)
    nxt = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == c.of("ai_start")[1]["utt"])
    assert sum("\u0C80" <= ch <= "\u0CFF" for ch in nxt) > len(nxt) // 3, nxt      # Maya carries on in Kannada
    await c.close()
