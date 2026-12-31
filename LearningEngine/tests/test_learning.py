import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import review_cli
from learning.app import create_app
from learning.kie_client import KieError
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
        self.answered, self.proposed = [], []

    def mention_queue(self, reviewer_type, limit):
        return [{"id": 7, "text": "Lê Lợi", "asked_as": reviewer_type}]

    def answer_mention(self, mention_id, body):
        applied = not (body["reviewer_type"] == "MODEL" and any(a["reviewer_type"] == "HUMAN" for a in self.answered))
        self.answered.append(body)
        return {"id": mention_id, "applied": applied}

    def mention_answers(self):
        return [{"text": name, "type": "PERSON", "parent_text": f"Trường THPT {name}", "left": "", "right": "",
                 "answer_type": "PERSON", "answer_role": "PART_OF_NAME"} for name in ("Nguyễn Trãi", "Lê Lợi")]

    def error_cases(self, limit, examples):
        return [{"key": "LOCATION>PERSON|SUBJECT>PART_OF_NAME", "count": 3, "status": "open", "asked": limit}]

    def mention_regression(self):
        return [{"text": "Lê Lợi", "state": state} for state in ("right", "wrong", "right")]

    def propose_patterns(self, patterns):
        self.proposed += patterns
        return [{**p, "id": 1, "status": "candidate"} for p in patterns]

    def set_pattern_status(self, pattern_id, body):
        raise KieError("KIE answered 409: not proven", 409)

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


def test_an_answer_goes_to_kie_with_who_answered_and_is_kept_when_applied(client):
    queue = client.get("/api/mentions?reviewer_type=HUMAN", headers=KEY).json()
    assert queue[0]["asked_as"] == "HUMAN"
    body = {"text": "Lê Lợi", "type": "PERSON", "role": "PART_OF_NAME"}
    person = client.post("/api/mentions/7", headers=KEY, json={**body, "reviewer": "v", "reviewer_type": "HUMAN"})
    model = client.post("/api/mentions/7", headers=KEY, json={**body, "reviewer": "m", "reviewer_type": "MODEL"})
    assert (person.json()["applied"], model.json()["applied"]) == (True, False)
    (kept,) = client.get("/api/labels", headers=KEY).json()
    assert (kept["kind"], kept["text"], kept["reviewer"], kept["judgment"]) == ("mention", "Lê Lợi", "v",
                                                                                "PART_OF_NAME")
    assert client.get("/api/feedback", headers=KEY).json() == []


def test_an_answer_must_say_whether_a_person_or_a_model_gave_it(client):
    assert client.post("/api/mentions/7", headers=KEY, json={"type": None, "reviewer": "v"}).status_code == 422


def test_answers_are_turned_into_candidate_patterns(client):
    (row,) = client.post("/api/patterns/learn", headers=KEY).json()
    assert (row["parent_head"], row["status"]) == ("trường thpt", "candidate")


def test_a_refusal_by_kie_is_passed_on(client):
    response = client.post("/api/patterns/1", headers=KEY, json={"status": "active", "reviewer": "v"})
    assert response.status_code == 409 and "not proven" in response.json()["detail"]


def test_the_session_answers_the_queue_as_a_model(monkeypatch, tmp_path, capsys):
    sent = []
    monkeypatch.setattr(review_cli, "call", lambda path, body=None: sent.append((path, body)) or {"applied": True})
    file = tmp_path / "answers.json"
    file.write_text('[{"id": 7, "text": "A", "type": "NONE", "role": "PART_OF_NAME"}]', encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["review_cli.py", "answer", str(file)])
    review_cli.main()
    assert sent == [("/api/mentions/7", {"id": 7, "text": "A", "type": "NONE", "role": "PART_OF_NAME",
                                         "reviewer": "claude-session", "reviewer_type": "MODEL"})]
    assert '"applied": 1' in capsys.readouterr().out


def test_error_cases_come_grouped_with_their_counts(client):
    (case,) = client.get("/api/errors?limit=5", headers=KEY).json()
    assert (case["count"], case["status"], case["asked"]) == (3, "open", 5)
    assert client.get("/api/errors").status_code == 401


def test_the_regression_set_is_every_judged_answer(client):
    assert [r["state"] for r in client.get("/api/regression", headers=KEY).json()] == ["right", "wrong", "right"]


def run_cli(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["review_cli.py", *argv])
    review_cli.main()


def test_the_regression_set_is_written_outside_the_repository(monkeypatch, tmp_path, capsys):
    rows = [{"text": "Lê Lợi", "state": "right"}, {"text": "An", "state": "wrong"}]
    monkeypatch.setattr(review_cli, "call", lambda path, body=None: rows)
    file = tmp_path / "regression.jsonl"
    run_cli(monkeypatch, "regression", str(file))
    assert [json.loads(x) for x in file.read_text(encoding="utf-8").splitlines()] == rows
    assert json.loads(capsys.readouterr().out) == {"rows": 2, "right": 1, "wrong": 1, "gone": 0, "file": str(file)}


def test_words_from_articles_are_never_written_into_the_repository(monkeypatch):
    monkeypatch.setattr(review_cli, "call", lambda path, body=None: pytest.fail("nothing to fetch"))
    inside = Path(review_cli.__file__).parent / "feedback" / "regression.jsonl"
    with pytest.raises(SystemExit):
        run_cli(monkeypatch, "regression", str(inside))
    assert not inside.exists()


def test_the_session_reads_the_error_cases(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(review_cli, "call", lambda path, body=None: asked.append(path) or [{"key": "a", "count": 2}])
    run_cli(monkeypatch, "errors", "--limit", "5")
    assert asked == ["/api/errors?limit=5"]
    assert json.loads(capsys.readouterr().out) == {"key": "a", "count": 2}
