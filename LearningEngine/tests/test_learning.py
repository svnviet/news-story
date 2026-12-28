import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from learning.app import create_app
from learning.service import LearningService
from learning.store import Store


def _url() -> str:
    url = os.environ.get("LEARNING_DATABASE_URL", "")
    env = Path(__file__).resolve().parents[1] / ".env"
    if not url and env.exists():
        url = dict(x.split("=", 1) for x in env.read_text().splitlines() if "=" in x).get("LEARNING_DATABASE_URL", "")
    if not url:
        pytest.skip("LEARNING_DATABASE_URL is not set")
    return url.rsplit("/", 1)[0] + "/learning_test"


class Kie:
    def __init__(self):
        self.rejected_next = 4

    def label(self, body):
        return {"text": body["key"], "status": "rejected"}

    def grade_story_api(self):
        self.rejected_next -= 2
        return {"clusters": 1, "reference_recall": {"LOCATION": {"recall": 0.5}},
                "entities": {"PERSON": {"confirmed": 6, "rejected": self.rejected_next, "truncated": 0,
                                        "unverified": 4 - self.rejected_next}},
                "facts": {"total": 10, "no_entity": 5, "boilerplate": 1, "fragment": 0, "duplicate": 0},
                "top_errors": []}


@pytest.fixture
def client():
    store = Store(_url())
    with store.pool.connection() as connection:
        connection.execute("TRUNCATE labels, comparisons")
    return TestClient(create_app(LearningService(Kie(), store), key="k"))


KEY = {"X-Learning-Key": "k"}


def test_the_latest_label_becomes_the_feedback(client):
    body = {"kind": "entity", "key": "VOV.VN", "type": "PERSON", "reviewer": "v"}
    for judgment in ("TRUE", "FALSE"):
        assert client.post("/api/labels", headers=KEY, json={**body, "judgment": judgment}).status_code == 200
    assert client.get("/api/feedback", headers=KEY).json() == [
        {"name": "VOV.VN", "type": "PERSON", "status": "rejected", "canonical": ""}]
    assert len(client.get("/api/labels", headers=KEY).json()) == 2


def test_comparisons_show_the_change_since_last_time(client):
    client.post("/api/comparison", headers=KEY)
    data = client.post("/api/comparison", headers=KEY).json()
    figure = next(f for f in data["figures"] if f["name"] == "PERSON rejected %")
    assert (figure["before"], figure["now"]) == (20.0, 0.0)


def test_data_needs_the_key_and_the_page_holds_none(client):
    assert client.get("/api/queue").status_code == 401
    assert "Learning Engine" in client.get("/").text
