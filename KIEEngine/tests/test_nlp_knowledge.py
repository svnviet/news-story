"""Entity linking, error cases with their regression set, and assertions over mentions."""

import pytest

from .test_engine import database  # noqa: F401  (the kie_test database)
from .test_nlp_mentions import answer, client, mention, mentions, post, queue, school  # noqa: F401


@pytest.fixture
def entities(mentions, database):  # noqa: F811
    database.execute("TRUNCATE entities CASCADE")
    database.execute("TRUNCATE nlp.assertion_set CASCADE")
    for name, kind, status, canonical in (
            ("Bộ Mẫu Vật", "ORGANIZATION", "approved", None),
            ("Bộ MV", "ORGANIZATION", "approved", "Bộ Mẫu Vật"),
            ("Sở Thử", "ORGANIZATION", "candidate", None),
            ("Cục Thử", "ORGANIZATION", "approved", "Tên Chưa Có"),
            ("Trần Văn Mẫu", "PERSON", "approved", None),
            ("Huế", "LOCATION", "approved", None)):
        database.execute("INSERT INTO entities (name, type, status, canonical) VALUES (%s, %s, %s, %s)",
                         (name, kind, status, canonical))
    return database


def linked(client, document):
    return {m["text"]: m["entity"] and m["entity"]["name"]
            for m in client.get("/v1/mentions", params={"document": document}).json()}


def documents(client, name, kind, **params):
    return client.get("/v1/entity-documents", params={"name": name, "type": kind, **params}).json()


def test_a_mention_links_only_to_an_approved_name_or_alias(client, entities):
    post(client, "a1", [mention("Bộ Mẫu Vật", 0, "ORGANIZATION"), mention("Bộ MV", 20, "ORGANIZATION"),
                        mention("Sở Thử", 30, "ORGANIZATION"), mention("Cục Thử", 40, "ORGANIZATION"),
                        mention("Trần Văn Mẫu", 50, "LOCATION"), mention("bộ mẫu vật", 70, "ORGANIZATION"),
                        mention("Huế", 90, "LOCATION", uncertain="CAPITALS_ONLY")])
    assert linked(client, "a1") == {"Bộ Mẫu Vật": "Bộ Mẫu Vật", "Bộ MV": "Bộ Mẫu Vật", "Sở Thử": None,
                                    "Cục Thử": None, "Trần Văn Mẫu": None, "bộ mẫu vật": None, "Huế": None}


def test_an_answer_decides_what_is_linked(client, entities):
    post(client, "a1", [mention("Trần Văn Mẫu", 0, "LOCATION", uncertain="NO_TYPE")])
    case = queue(client)[0]["id"]
    answer(client, case, "PERSON")
    assert linked(client, "a1") == {"Trần Văn Mẫu": "Trần Văn Mẫu"}
    answer(client, case, None)
    assert linked(client, "a1") == {"Trần Văn Mẫu": None}


def test_which_articles_is_an_entity_in(client, entities):
    post(client, "a1", [mention("Bộ MV", 0, "ORGANIZATION"), mention("Bộ Mẫu Vật", 20, "ORGANIZATION")])
    post(client, "a2", [mention("Bộ Mẫu Vật", 0, "ORGANIZATION", role="PHOTO_CREDIT")])
    post(client, "a3", [mention("Bộ Mẫu Vật", 0, "ORGANIZATION")])
    post(client, "a3", [], version="v2")                  # the newest run no longer finds it
    found = documents(client, "Bộ MV", "ORGANIZATION")
    assert found["entity"] == {"name": "Bộ Mẫu Vật", "type": "ORGANIZATION"}
    assert [(d["document_id"], d["mentions"], d["written"]) for d in found["documents"]] == [
        ("a1", 2, ["Bộ MV", "Bộ Mẫu Vật"]), ("a2", 1, ["Bộ Mẫu Vật"])]
    assert [d["document_id"] for d in documents(client, "Bộ Mẫu Vật", "ORGANIZATION",
                                                role="SUBJECT")["documents"]] == ["a1"]
    assert documents(client, "Sở Thử", "ORGANIZATION") == {"entity": None, "documents": []}


def teach(client, document, person, kind, reviewer_type="MODEL"):
    post(client, document, school(person))
    found = client.get("/v1/mentions", params={"document": document, "text": person}).json()[0]
    answer(client, found["id"], kind, reviewer_type)


def test_answers_that_differ_from_the_prediction_are_grouped(client):
    teach(client, "a1", "Lê Lợi", "PERSON", "HUMAN")
    teach(client, "a2", "Trần Phú", "PERSON")
    teach(client, "a3", "Đà Mẫu", "NONE")
    teach(client, "a4", "Hà Mẫu", None)                   # cannot tell is not an error
    cases = client.get("/v1/error-cases", params={"examples": 1}).json()
    assert [(c["key"], c["count"], c["documents"], c["human"], c["status"]) for c in cases] == [
        ("LOCATION>PERSON|SUBJECT>PART_OF_NAME", 2, 2, 1, "open"),
        ("LOCATION>NONE|SUBJECT>PART_OF_NAME", 1, 1, 0, "open")]
    words = {(w["side"], w["word"]): w["count"] for w in cases[0]["words"]}
    assert words == {("left", "thpt"): 2, ("right", "khai"): 2, ("parent_head", "trường thpt"): 2}
    assert len(cases[0]["examples"]) == 1
    assert cases[0]["examples"][0]["text"] == "Lê Lợi"


def test_the_regression_set_says_what_the_latest_run_gets_right(client):
    teach(client, "a1", "Lê Lợi", "PERSON")
    teach(client, "a2", "Trần Phú", "PERSON")
    teach(client, "a3", "Đà Mẫu", "NONE")
    rows = school("Lê Lợi")
    rows[1].update(type="PERSON", role="PART_OF_NAME", uncertain=None)
    post(client, "a1", rows, version="v2")                # fixed
    post(client, "a2", school("Trần Phú")[:1], version="v2")  # lost
    post(client, "a3", school("Đà Mẫu")[:1], version="v2")    # rightly gone
    regression = client.get("/v1/mentions/regression").json()
    assert [(r["document_id"], r["state"], r["now_type"]) for r in regression] == [
        ("a1", "right", "PERSON"), ("a2", "gone", None), ("a3", "right", None)]
    status = {c["key"]: c["status"] for c in client.get("/v1/error-cases").json()}
    assert status == {"LOCATION>PERSON|SUBJECT>PART_OF_NAME": "gone",
                      "LOCATION>NONE|SUBJECT>PART_OF_NAME": "fixed"}


ARTICLE = [mention("Bộ MV", 0, "ORGANIZATION"), mention("Huế", 20, "LOCATION")]


def pointer(row):
    return {key: row[key] for key in ("field", "sentence", "start", "end", "text")}


def assertion(*arguments, kind="EVENT", code="VISIT"):
    return {"kind": kind, "type": code, "arguments": list(arguments)}


def save(client, document, assertions, version="v1"):
    return client.post("/v1/assertions", json={"document": document, "pipeline_version": version,
                                               "assertions": assertions})


VISIT = assertion({"role": "SUBJECT", "mention": pointer(ARTICLE[0])},
                  {"role": "PLACE", "mention": pointer(ARTICLE[1])},
                  {"role": "TIME", "value": "thứ Hai"})


def test_assertions_point_to_mentions_and_entities(client, entities):
    post(client, "a1", ARTICLE)
    post(client, "a2", [])
    assert save(client, "a1", [VISIT]).json() == {"stored": 1}
    save(client, "a2", [assertion({"role": "SUBJECT", "entity": {"name": "Trần Văn Mẫu", "type": "PERSON"}},
                                  kind="FACT", code="APPOINTED")])
    found = client.get("/v1/assertions", params={"name": "Bộ Mẫu Vật", "type": "ORGANIZATION"}).json()
    assert [(a["document_id"], a["kind"], a["type"]) for a in found] == [("a1", "EVENT", "VISIT")]
    assert [(a["role"], a["entity"] and a["entity"]["name"], a["value"]) for a in found[0]["arguments"]] == [
        ("SUBJECT", "Bộ Mẫu Vật", None), ("PLACE", "Huế", None), ("TIME", None, "thứ Hai")]
    assert found[0]["arguments"][0]["mention"]["text"] == "Bộ MV"
    by_entity = client.get("/v1/assertions", params={"name": "Trần Văn Mẫu", "type": "PERSON"}).json()
    assert [a["document_id"] for a in by_entity] == ["a2"]
    assert [a["kind"] for a in client.get("/v1/assertions", params={"kind": "FACT"}).json()] == ["FACT"]
    assert client.get("/v1/assertions", params={"name": "Huế"}).status_code == 422


def test_the_last_saved_set_of_a_document_replaces_the_others(client, entities):
    post(client, "a1", ARTICLE)
    save(client, "a1", [VISIT])
    save(client, "a1", [VISIT, VISIT])
    assert len(client.get("/v1/assertions", params={"document": "a1"}).json()) == 2
    save(client, "a1", [VISIT], version="v2")
    assert [a["pipeline_version"] for a in client.get("/v1/assertions").json()] == ["v2"]
    save(client, "a1", [], version="v3")
    assert client.get("/v1/assertions").json() == []


@pytest.mark.parametrize("argument", [
    {"role": "SUBJECT", "mention": {**pointer(ARTICLE[0]), "start": 1, "end": 6}},
    {"role": "SUBJECT", "entity": {"name": "Sở Thử", "type": "ORGANIZATION"}},
    {"role": "SUBJECT", "value": "x", "entity": {"name": "Huế", "type": "LOCATION"}},
    {"role": "SUBJECT"},
    {"role": "subject", "value": "x"},
])
def test_a_pointer_to_nothing_stores_nothing(client, entities, argument):
    post(client, "a1", ARTICLE)
    assert save(client, "a1", [VISIT, assertion(argument)]).status_code == 422
    assert client.get("/v1/assertions").json() == []
