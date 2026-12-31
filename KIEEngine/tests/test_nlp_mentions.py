"""Mentions inside mentions, the review queue, answers, and the patterns learnt from them."""

import pytest
from fastapi.testclient import TestClient

from kie.api.app import create_app
from kie.config import Settings
from kie.engine import build_engine
from kie.repositories.mention import MentionRepository

from .test_engine import KEY, database  # noqa: F401  (the kie_test database)


@pytest.fixture
def mentions(database):  # noqa: F811
    database.migrate()
    database.execute("TRUNCATE nlp.answer, nlp.pattern, nlp.mention, nlp.run CASCADE")
    return MentionRepository(database)


@pytest.fixture
def client(mentions, database):  # noqa: F811
    return TestClient(create_app(Settings(api_key="test"), build_engine(database)), headers=KEY)


def mention(text, start, kind, role="SUBJECT", parent=None, field="body", **more):
    return {"field": field, "sentence": 0, "start": start, "end": start + len(text), "text": text,
            "type": kind, "role": role, "parent": parent, **more}


def post(client, document, rows, version="v1"):
    return client.post("/v1/mentions", json={"document": document, "pipeline_version": version,
                                             "mentions": rows})


STATION = [mention("Đài Truyền hình Việt Nam", 0, "ORGANIZATION"),
           mention("Việt Nam", 16, "LOCATION", role="PART_OF_NAME", parent=0),
           mention("Việt Nam", 40, "LOCATION")]

# a prize inside a programme inside an organisation's name
DEEP = [mention("Quỹ Giải thưởng Trần Văn Mẫu Việt Nam", 0, "ORGANIZATION"),
        mention("Giải thưởng Trần Văn Mẫu", 4, "PROGRAM", role="PART_OF_NAME", parent=0),
        mention("Trần Văn Mẫu", 16, "PERSON", role="PART_OF_NAME", parent=1)]


def school(person, **more):
    """A person named inside a school's name, not certain."""
    name = f"Trường THPT {person}"
    return [mention(name, 4, "ORGANIZATION"),
            mention(person, 4 + len("Trường THPT "), "LOCATION", parent=0,
                    uncertain="NO_TYPE", left="trường THPT", right="khai giảng.", **more)]


def test_a_place_inside_a_name_and_on_its_own(mentions):
    mentions.save("a1", "gold", STATION)
    inside = mentions.find(text="Việt Nam", role="PART_OF_NAME")
    assert [(m["parent_text"], m["parent_type"]) for m in inside] == [("Đài Truyền hình Việt Nam", "ORGANIZATION")]
    alone = mentions.find(text="Việt Nam", role="SUBJECT")
    assert [(m["start_pos"], m["parent_text"]) for m in alone] == [(40, None)]


def test_names_nest_to_any_depth(client):
    assert post(client, "a1", DEEP).json() == {"stored": 3}
    person = client.get("/v1/mentions", params={"text": "Trần Văn Mẫu"}).json()[0]
    assert person["depth"] == 2
    assert [a["type"] for a in person["ancestors"]] == ["ORGANIZATION", "PROGRAM"]
    inside = client.get("/v1/mentions", params={"inside": "ORGANIZATION"}).json()
    assert sorted(m["type"] for m in inside) == ["PERSON", "PROGRAM"]


@pytest.mark.parametrize("child", [
    {"parent": 2},
    {"field": "title"},
    {"sentence": 1},
    {"start": 30, "end": 38},
    {"start": 0, "end": 24},
    {"type": "Location"},
])
def test_the_api_refuses_a_child_that_is_not_inside_its_parent(client, child):
    rows = [STATION[0], {**STATION[1], **child}, STATION[2]]
    assert post(client, "a1", rows).status_code == 422


def test_the_api_needs_the_key(client):
    assert client.get("/v1/mentions/queue", headers={"X-API-Key": "no"}).status_code == 401
    assert client.get("/v1/mention-patterns", headers={"X-API-Key": "no"}).status_code == 401


def test_saving_the_same_article_again_replaces_it(mentions):
    mentions.save("a1", "gold", STATION)
    mentions.save("a1", "gold", STATION[:1])
    assert len(mentions.find(document="a1")) == 1
    mentions.save("a1", "other-run", STATION[:1])
    assert len(mentions.find(document="a1")) == 2


def test_only_uncertain_mentions_wait_most_repeated_first(client):
    post(client, "a0", [mention("Huế", 0, "LOCATION", uncertain="CAPITALS_ONLY", right="có mưa")])
    post(client, "a1", school("Lê Lợi"))
    post(client, "a2", school("Lê Lợi"))
    queue = client.get("/v1/mentions/queue", params={"reviewer_type": "MODEL"}).json()
    assert [(m["text"], m["seen"]) for m in queue] == [("Lê Lợi", 2), ("Lê Lợi", 2), ("Huế", 1)]
    first = queue[0]
    assert (first["parent_text"], first["left"], first["right"], first["uncertain"]) == (
        "Trường THPT Lê Lợi", "trường THPT", "khai giảng.", "NO_TYPE")


def test_the_latest_run_decides_what_waits(client):
    post(client, "a1", school("Lê Lợi"))
    post(client, "a1", [school("Lê Lợi")[0]], version="v2")
    assert client.get("/v1/mentions/queue").json() == []


def answer(client, mention_id, kind, reviewer_type="MODEL", reviewer="m1", role="PART_OF_NAME"):
    return client.post(f"/v1/mentions/{mention_id}/review",
                       json={"type": kind, "role": role, "reviewer_type": reviewer_type, "reviewer": reviewer})


def queue(client, reviewer_type="MODEL"):
    return client.get("/v1/mentions/queue", params={"reviewer_type": reviewer_type}).json()


def test_a_persons_answer_stands_over_a_models(client):
    post(client, "a1", school("Lê Lợi"))
    case = queue(client)[0]["id"]
    assert answer(client, case, "PERSON").json() == {"id": case, "applied": True}
    assert queue(client) == []
    waiting = queue(client, "HUMAN")
    assert [(m["answered_by"], m["answer_type"]) for m in waiting] == [("MODEL", "PERSON")]
    assert answer(client, case, "NONE", "HUMAN", "editor").json()["applied"] is True
    assert answer(client, case, "PERSON").json()["applied"] is False
    assert queue(client, "HUMAN") == []
    row = client.get("/v1/mentions", params={"text": "Lê Lợi"}).json()[0]
    assert (row["type"], row["answer_type"], row["reviewer_type"], row["reviewer"]) == (
        "LOCATION", "NONE", "HUMAN", "editor")
    assert answer(client, 999999999, "PERSON").status_code == 404


def test_cannot_tell_leaves_the_model_queue_for_a_person(client):
    post(client, "a1", school("Lê Lợi"))
    answer(client, queue(client)[0]["id"], None, role=None)
    assert queue(client) == []
    assert [m["answer_type"] for m in queue(client, "HUMAN")] == [None]


def test_an_answer_survives_the_article_being_sent_again(client):
    post(client, "a1", school("Lê Lợi"))
    answer(client, queue(client)[0]["id"], "PERSON")
    post(client, "a1", [school("Lê Lợi")[0]])            # the extractor now drops the inner name
    assert len(client.get("/v1/mentions/answers").json()) == 1
    post(client, "a1", school("Lê Lợi"), version="v2")
    assert queue(client) == []
    given = client.get("/v1/mentions/answers").json()[0]
    assert (given["type"], given["answer_type"], given["parent_type"], given["left"]) == (
        "LOCATION", "PERSON", "ORGANIZATION", "trường THPT")


PATTERN = {"parent_head": "Trường THPT", "inner_type": "LOCATION", "type": "PERSON",
           "role": "PART_OF_NAME", "proposed_by": "learner"}


def propose(client, **change):
    return client.post("/v1/mention-patterns", json=[{**PATTERN, **change}])


def listed(client, **params):
    return client.get("/v1/mention-patterns", params=params).json()


def activate(client, pattern_id, status="active", reviewer_type="MODEL"):
    return client.post(f"/v1/mention-patterns/{pattern_id}/status",
                       json={"status": status, "reviewer_type": reviewer_type, "reviewer": "r"})


def teach(client, document, person, kind="PERSON", reviewer_type="MODEL"):
    post(client, document, school(person))
    found = client.get("/v1/mentions", params={"document": document, "text": person}).json()[0]
    answer(client, found["id"], kind, reviewer_type)


def test_matching_often_does_not_prove_a_pattern(client):
    pattern = propose(client).json()[0]
    assert (pattern["parent_head"], pattern["status"], pattern["support"]) == ("trường thpt", "candidate", 0)
    for n in range(9):
        post(client, f"a{n}", school(f"Người Số {n}"))
    assert listed(client)[0]["support"] == 0
    assert activate(client, pattern["id"]).status_code == 409
    for n in range(5):                                    # one name, however often
        teach(client, f"b{n}", "Lê Lợi")
    assert (listed(client)[0]["support"], listed(client)[0]["proven"]) == (5, False)


def test_a_proven_pattern_is_activated_deliberately_and_a_contrary_answer_suspends_it(client):
    pattern = propose(client).json()[0]
    teach(client, "a1", "Lê Lợi")
    teach(client, "a2", "Chu Văn An", reviewer_type="HUMAN")
    teach(client, "a3", "Trần Phú")
    row = listed(client)[0]
    assert (row["status"], row["proven"], row["support"], row["names"], row["human"], row["against"]) == (
        "candidate", True, 3, 3, 1, 0)
    assert listed(client, status="active") == []
    assert activate(client, pattern["id"]).json() == {"id": pattern["id"], "changed": True}
    assert [p["id"] for p in listed(client, status="active")] == [pattern["id"]]
    assert propose(client).json()[0]["status"] == "active"          # an upsert keeps the status
    teach(client, "a4", "Đà Lạt", kind="LOCATION")
    assert listed(client, status="active") == []
    assert (listed(client)[0]["status"], listed(client)[0]["against"]) == ("candidate", 1)


def test_a_model_cannot_undo_what_a_person_set_on_a_pattern(client):
    pattern = propose(client).json()[0]
    assert activate(client, pattern["id"], "disabled", "HUMAN").json()["changed"] is True
    assert activate(client, pattern["id"], "candidate").json()["changed"] is False
    again = propose(client, type="ORGANIZATION").json()[0]
    assert (again["status"], again["type"]) == ("disabled", "PERSON")
    assert activate(client, 999999999, "disabled").status_code == 404


def test_a_changed_answer_makes_a_pattern_a_candidate_again(client):
    pattern = propose(client).json()[0]
    for n, person in enumerate(("Lê Lợi", "Chu Văn An", "Trần Phú")):
        teach(client, f"a{n}", person)
    activate(client, pattern["id"])
    changed = propose(client, type="NONE").json()[0]
    assert (changed["id"], changed["type"], changed["status"]) == (pattern["id"], "NONE", "candidate")


def test_punctuation_tells_a_credit_from_a_picture(client):
    for n, (left, name) in enumerate((("(Ảnh:", "Lê Mẫu"), ("Ảnh:", "Trần Mẫu"), (". ảnh:", "Vũ Mẫu"),
                                      ("xem hình ảnh", "Hà Mẫu"))):
        post(client, f"a{n}", [mention(name, 20, "PERSON", uncertain="NO_TYPE", left=left)])
        role = "SUBJECT" if "hình" in left else "PHOTO_CREDIT"
        answer(client, queue(client)[0]["id"], "PERSON", role=role)
    row = propose(client, parent_head="", inner_type="", left="Ảnh :", role="PHOTO_CREDIT").json()[0]
    assert (row["left"], row["support"], row["against"]) == ("ảnh :", 3, 0)


def test_a_pattern_needs_a_condition_about_the_surroundings(client):
    assert propose(client, parent_head="").status_code == 422


def test_common_names_are_listed(database):  # noqa: F811
    engine = build_engine(database)
    database.execute("DELETE FROM entities WHERE name IN ('Tổ chức Rất Phổ Biến', 'Tổ chức Hiếm Gặp')")
    database.execute("INSERT INTO entities (name, type, count) VALUES ('Tổ chức Rất Phổ Biến', 'ORGANIZATION', 500), "
                     "('Tổ chức Hiếm Gặp', 'ORGANIZATION', 2)")
    client = TestClient(create_app(Settings(api_key="test"), engine))
    found = client.get("/v1/entities/common", params={"seen": 100}, headers=KEY).json()
    assert "Tổ chức Rất Phổ Biến" in found and "Tổ chức Hiếm Gặp" not in found
