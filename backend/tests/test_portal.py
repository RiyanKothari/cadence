import asyncio

import httpx

from tools.seed_demo import SAMPLE_RESUME


async def _account(h, email="asha@example.com"):
    r = await h.post("/api/auth/register", json={"name": "Asha Rao", "email": email, "password": "correct horse 9"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def test_register_sign_in_and_profile(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=60) as h:
        auth = await _account(h)
        assert (await h.post("/api/auth/register", json={"name": "Asha", "email": "ASHA@example.com", "password": "another one 1"})).status_code == 409
        assert (await h.post("/api/auth/register", json={"name": "Bo", "email": "bo@example.com", "password": "short"})).status_code == 422
        assert (await h.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong password"})).status_code == 401
        assert (await h.post("/api/auth/login", json={"email": " Asha@Example.com ", "password": "correct horse 9"})).status_code == 200
        assert (await h.get("/api/me")).status_code == 401
        me = (await h.put("/api/me", headers=auth, json={"academics": {"degree": "B.Tech CSE", "institution": "IIT Delhi", "ignored": "x"},
                                                           "languages": ["hi-IN", "en-IN", "xx"]})).json()
        assert me["academics"] == {"degree": "B.Tech CSE", "institution": "IIT Delhi"} and me["languages"] == ["hi-IN", "en-IN"]
        me = (await h.post("/api/me/resume", headers=auth, files={"file": ("resume.txt", SAMPLE_RESUME.encode(), "text/plain")})).json()
        assert me["resume_name"] == "resume.txt" and me["resume_words"] > 30
        await h.post("/api/auth/logout", headers=auth)
        assert (await h.get("/api/me", headers=auth)).status_code == 401


async def test_job_board_apply_and_track(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=60) as h:
        posted = (await h.post("/api/interviews", json={"title": "Backend Engineer Intern", "company": "Northwind Pay", "posted": True,
                                                         "job_description": "Python, PostgreSQL and Kafka. Build payment services.",
                                                         "duration_min": 10})).json()
        hidden = (await h.post("/api/interviews", json={"title": "Secret role", "duration_min": 10})).json()
        board = (await h.get("/api/jobs")).json()
        assert [j["slug"] for j in board] == [posted["slug"]] and board[0]["company"] == "Northwind Pay"
        assert (await h.get(f"/api/jobs/{hidden['slug']}")).status_code == 404
        assert (await h.get("/api/jobs", params={"q": "kafka"})).json() and not (await h.get("/api/jobs", params={"q": "nursing"})).json()
        auth = await _account(h, "ravi@example.com")
        assert (await h.post(f"/api/jobs/{posted['slug']}/apply")).status_code == 401
        await h.put("/api/me", headers=auth, json={"languages": ["hi-IN"], "academics": {"degree": "B.Tech", "institution": "NIT Trichy"}})
        await h.post("/api/me/resume", headers=auth, files={"file": ("cv.txt", SAMPLE_RESUME.encode(), "text/plain")})
        a1 = (await h.post(f"/api/jobs/{posted['slug']}/apply", headers=auth)).json()
        a2 = (await h.post(f"/api/jobs/{posted['slug']}/apply", headers=auth)).json()
        assert a1["token"] == a2["token"] and a2["existing"]                          # one application per posting
        for _ in range(80):
            info = (await h.get(f"/api/s/{a1['token']}")).json()
            if info["resume_status"] in ("ready", "failed"):
                break
            await asyncio.sleep(0.25)
        assert info["name"] == "Ravi" or info["name"].startswith("Asha") or info["resume_status"] == "ready"
        assert info["languages_known"] == ["hi-IN"]                                  # pre-ticked from the profile
        apps = (await h.get("/api/me/applications", headers=auth)).json()
        assert apps[0]["company"] == "Northwind Pay" and apps[0]["step"] == "interview not started"
        await h.patch(f"/api/interviews/{posted['id']}", json={"is_open": False})
        assert (await h.get("/api/jobs")).json() == []
