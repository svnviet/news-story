import time

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from services import signed_links

from api import auth


def test_link_round_trip_expiry_and_tampering():
    q = signed_links.sign("k", "recap-video:g1", 60, now=1000)
    assert signed_links.verify("k", "recap-video:g1", q["exp"], q["sig"], now=1010)
    assert not signed_links.verify("k", "recap-video:g1", q["exp"], q["sig"], now=1100)  # expired
    assert not signed_links.verify("k", "recap-video:g2", q["exp"], q["sig"], now=1010)  # other resource
    assert not signed_links.verify("other", "recap-video:g1", q["exp"], q["sig"], now=1010)
    assert not signed_links.verify("k", "recap-video:g1", "x", q["sig"])
    assert not signed_links.verify("", "recap-video:g1", q["exp"], q["sig"], now=1010)


def test_verify_token_accepts_a_signed_recap_video_link_only(monkeypatch):
    monkeypatch.setattr(auth.config, "STORY_API_TOKEN", "tok")
    app = FastAPI()

    @app.get("/story-intelligence/recap-groups/{gid}/video", dependencies=[Depends(auth.verify_token)])
    def video(gid: str):
        return {"ok": gid}

    @app.get("/story-intelligence/recap-groups/{gid}", dependencies=[Depends(auth.verify_token)])
    def group(gid: str):
        return {"ok": gid}

    client = TestClient(app)
    q = signed_links.sign("tok", "recap-video:g1", 60)
    path = "/story-intelligence/recap-groups/g1"
    assert client.get(f"{path}/video?exp={q['exp']}&sig={q['sig']}").status_code == 200
    assert client.get(f"{path}/video").status_code == 401
    assert client.get(f"{path}/video?exp={q['exp']}&sig=bad").status_code == 401
    assert client.get(f"/story-intelligence/recap-groups/g2/video?exp={q['exp']}&sig={q['sig']}").status_code == 401
    assert client.get(f"{path}?exp={q['exp']}&sig={q['sig']}").status_code == 401  # only the video route
    assert client.get(path, headers={"X-Story-Api-Token": "tok"}).status_code == 200
