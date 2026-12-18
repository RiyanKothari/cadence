"""A whole interview on the live Evon model with simulated speech: no Gnani speech credits, real conversation logic.

    python -m tools.evon_dialogue --lang hi-IN
    python -m tools.evon_dialogue --lang en-IN --resume

Prints every line Maya says with the act chosen and its reason, then the scorecard. Use it to read the conversation
the way a candidate would hear it.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

ANSWERS = {
    "hi-IN": [
        "पिछली इंटर्नशिप में मैंने पेमेंट मिलान की सर्विस बनाई थी। बैच जॉब रात में चलता था, तो मैंने उसे काफ़्का स्ट्रीमिंग पर ले गई, क्योंकि फ़ाइनेंस को उसी दिन के आंकड़े चाहिए थे।",
        "मैचिंग का लॉजिक मैंने खुद लिखा, और दोबारा भेजे गए पेमेंट से डुप्लिकेट न बनें, इसलिए हर पेमेंट आईडी पर एक की रखी। गड़बड़ियाँ चालीस प्रतिशत कम हुईं।",
        "एक बार हमारी एपीआई हर दो दिन में क्रैश हो जाती थी। मैंने एक घंटे के अंतर पर हीप स्नैपशॉट लिए, उनकी तुलना की, और एक कैश मिला जो कभी खाली नहीं होता था।",
        "हाँ, मैंने कैश की सीमा तय की और पुरानी एंट्री हटाने का नियम जोड़ा। उसके बाद क्रैश बंद हो गए।",
        "मेरी टीम लीड सर्च सर्विस को दोबारा लिखना चाहती थीं। मैंने कहा पहले प्रोफ़ाइल करते हैं, और पता चला कि डेटाबेस में एक इंडेक्स नहीं था।",
        "इंडेक्स जोड़ने से जवाब का समय आठ सौ मिलीसेकंड से नब्बे मिलीसेकंड हो गया, और दोबारा लिखने की ज़रूरत नहीं पड़ी।",
        "जी, क्या यह रोल हाइब्रिड है?",
        "मैं अब इंटरव्यू रोकना चाहूँगी, धन्यवाद।",
    ],
    "en-IN": [
        "Last year I built the payment reconciliation service at my internship. I designed the matching logic myself, and we moved from a nightly batch to Kafka streaming because finance needed same-day numbers.",
        "I chose idempotency keys on the payment id because retries were creating duplicates. Mismatches fell 40 percent in the next quarter.",
        "Our API crashed every two days. I took heap snapshots an hour apart, diffed them, and found a cache with no eviction.",
        "I capped the cache and added an eviction rule, and the crashes stopped.",
        "My lead wanted to rewrite the search service. I argued we should profile first, and it turned out a database index was missing.",
        "Adding the index took p95 from 800 milliseconds to 90, so we never needed the rewrite.",
        "Is the role hybrid or remote?",
        "I'd like to stop the interview now, thank you.",
    ],
}


async def run(lang: str, minutes: int, with_resume: bool) -> None:
    tmp = tempfile.mkdtemp()
    os.chdir(ROOT.parent)
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{Path(tmp) / 'dialogue.db'}"
    os.environ["STT_PROVIDER"] = os.environ["TTS_PROVIDER"] = "fake"
    os.environ.setdefault("ENDPOINT_SILENCE_MS", "500")
    from conftest import Cand, free_port  # noqa: E402
    import httpx
    import uvicorn
    from app.main import app
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(srv.serve())
    while not srv.started:
        await asyncio.sleep(0.05)
    host = f"127.0.0.1:{port}"
    async with httpx.AsyncClient(base_url=f"http://{host}", timeout=300) as h:
        t = time.time()
        iv = (await h.post("/api/interviews", json={"title": "Backend Engineer Intern", "duration_min": minutes, "language": lang,
                                                      "role_facts": "The role is hybrid: three days a week in the Bengaluru office."})).json()
        print(f"[setup {time.time() - t:.0f}s] criteria:", [c["name"] for c in iv["criteria"]])
        for p in iv["plan"]:
            print("   Q:", p["question"], f"({p.get('source', '')})")
        tok = (await h.post(f"/api/join/{iv['slug']}", json={"name": "Priya"})).json()["token"]
        if with_resume:
            from tools.seed_demo import SAMPLE_RESUME
            await h.post(f"/api/s/{tok}/resume", data={"text": SAMPLE_RESUME})
            for _ in range(240):
                info = (await h.get(f"/api/s/{tok}")).json()
                if info["resume_status"] in ("ready", "failed"):
                    break
                await asyncio.sleep(0.5)
            print("[resume]", info["resume_status"], info.get("resume_summary"))
        info = (await h.get(f"/api/s/{tok}")).json()
        await h.post(f"/api/s/{tok}/consent", json={"agree": True, "version": info["consent"]["version"]})
        c = Cand(host, tok)
        await c.connect()
        answers = list(ANSWERS[lang])
        n_done = 0
        while True:
            try:
                await c.wait(lambda: len(c.of("ai_done")) > n_done or any(m["t"] == "ended" for m in c.msgs), timeout=120)
            except Exception:
                print("!! no reply within 120 s")
                break
            n_done = len(c.of("ai_done"))
            start = c.of("ai_start")[-1]
            said = " ".join(m["text"] for m in c.of("ai_text") if m["utt"] == start["utt"])
            print(f"\nMAYA [{start.get('act')}] {said}")
            await c.played()                     # as the browser does when the audio finishes
            await asyncio.sleep(0.3)
            if start.get("act") == "wrap" or not answers or any(m["t"] in ("ended", "closing") for m in c.msgs):
                try:
                    await c.wait(lambda: any(m["t"] == "ended" for m in c.msgs), timeout=30)
                except AssertionError:
                    print("!! interview did not end after the goodbye")
                break
            ans = answers.pop(0)
            print(f"CAND: {ans}")
            await c.say(ans)
        await c.close()
        sid = (await h.get(f"/api/interviews/{iv['id']}")).json()["sessions"][0]["id"]
        for _ in range(120):
            rev = (await h.get(f"/api/sessions/{sid}/review")).json()
            if rev.get("evaluation") and rev["evaluation"].get("status") == "done":
                break
            await asyncio.sleep(2)
        res = (rev.get("evaluation") or {}).get("result") or {}
        print("\nSCORE", res.get("recommendation"), res.get("overall"))
        for r in res.get("criteria", []):
            print(f"  {r['name']}: {r['score']} | {r['rationale'][:160]}")
            if r.get("missing"):
                print(f"     higher needs: {r['missing'][:160]}")
        print("  reason:", res.get("reason"))
        print("  decisions:", [(t["act"], t.get("reason", "")[:70]) for t in rev["turns"] if t["role"] == "ai"][:12])
    srv.should_exit = True
    await task


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="en-IN", choices=["en-IN", "hi-IN"])
    ap.add_argument("--minutes", type=int, default=8)
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()
    asyncio.run(run(a.lang, a.minutes, a.resume))
