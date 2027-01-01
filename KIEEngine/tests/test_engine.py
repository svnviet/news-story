import json
import os
from pathlib import Path

import mongomock
import psycopg
import pytest
from fastapi.testclient import TestClient

from kie.api.app import create_app
from kie.config import Settings
from kie.database import Database
from kie.engine import build_engine
from kie.import_mongo import import_from
from kie.pipeline import build
from kie.pipeline.check import Checker
from kie.pipeline.mine import mine
from kie.pipeline.profile import scores
from kie.pipeline.story_api import sync

KEY = {"X-API-Key": "test"}


def _test_url() -> str:
    """The ``kie_test`` database next to the configured one, never the real one."""
    url = os.environ.get("KIE_DATABASE_URL", "")
    env = Path(__file__).resolve().parents[1] / ".env"
    if not url and env.exists():
        url = dict(line.split("=", 1) for line in env.read_text().splitlines() if "=" in line).get(
            "KIE_DATABASE_URL", "")
    if not url:
        pytest.skip("KIE_DATABASE_URL is not set")
    return url.rsplit("/", 1)[0] + "/kie_test"


@pytest.fixture(scope="module")
def database():
    db = Database(_test_url())
    db.migrate()
    yield db
    db.close()


@pytest.fixture
def engine(database):
    database.execute("TRUNCATE phrases, concepts, knowledge_nodes, entities, context_words, context_classes, "
                     "context_rules, context_cases, knowledge_claims, knowledge_releases, source_documents, sync_state, "
                     "embedding_models, fact_annotations CASCADE")
    database.execute("TRUNCATE entity_rules")
    source = mongomock.MongoClient().db
    source.entity_dictionary.insert_many([
        {"name": "Bộ Giáo dục và Đào tạo", "type": "ORGANIZATION", "status": "approved"},
        {"name": "Bộ GD&ĐT", "type": "ORGANIZATION", "status": "approved",
         "canonical": "Bộ Giáo dục và Đào tạo"},
        {"name": "Bộ", "type": "ORGANIZATION", "status": "rejected"},
    ])
    source.entity_context_words.insert_one({"word": "anh", "canonical": "Anh", "default": "other"})
    source.entity_context_rules.insert_one(
        {"id": "anh/a1", "word": "anh", "sense": "country", "when": {"prev_in": "place_lead"}})
    import_from(source, database)
    engine = build_engine(database)
    engine.db, engine.source = database, source
    return engine


def test_import_is_repeatable_and_keeps_what_kie_collected(engine):
    engine.entity.resolve("Mới Thấy", "PERSON")
    assert import_from(engine.source, engine.db)["entities"] == 3
    assert engine.db.one("SELECT count(*) AS n FROM entities")["n"] == 4
    assert engine.context.describe("Anh")["rules"][0]["when"] == {"prev_in": "place_lead"}


@pytest.fixture
def client(engine):
    return TestClient(create_app(Settings(api_key="test"), engine))


def test_unknown_entity_becomes_a_reviewable_candidate(engine):
    for n in range(1, 5):
        assert engine.entity.resolve("Sở KH&CN", "ORGANIZATION", f"câu {n}")["status"] == "candidate"
    stored = engine.db.one("SELECT * FROM entities WHERE name = 'Sở KH&CN'")
    assert stored["count"] == 4 and stored["examples"] == ["câu 2", "câu 3", "câu 4"]
    assert stored["found_by"] == ["nlp"]


def test_alias_resolves_to_its_canonical_name(engine):
    answer = engine.entity.resolve("Bộ GD&ĐT", "ORGANIZATION")
    assert answer["canonical"] == "Bộ Giáo dục và Đào tạo" and answer["aliases"] == ["Bộ GD&ĐT"]
    assert engine.entity.resolve("Bộ", "ORGANIZATION")["status"] == "rejected"


def test_one_phrase_can_express_several_concepts(engine):
    engine.vocabulary.add("giải ngân", ["giải ngân vốn"], status="approved")
    loan = engine.knowledge.add_concept("Giải ngân khoản vay", "ACTION")
    public = engine.knowledge.add_concept("Giải ngân vốn đầu tư công", "ACTION")
    engine.vocabulary.express("Giải ngân", loan)
    engine.vocabulary.express("giải ngân", public)
    assert len(engine.vocabulary.lookup("giải ngân vốn")["concepts"]) == 2
    engine.db.execute("UPDATE concepts SET status = 'VERIFIED' WHERE id = %s", (public,))
    engine.vocabulary.add("đầu tư công")  # candidate: not served
    result = engine.retrieval.retrieve("Bộ Giáo dục và Đào tạo đẩy nhanh Giải ngân vốn đầu tư công.")
    assert [t["text"] for t in result["terms"]] == ["giải ngân"]
    assert [c["name"] for c in result["terms"][0]["concepts"]] == ["Giải ngân vốn đầu tư công"]
    assert [e["name"] for e in result["entities"]] == ["Bộ Giáo dục và Đào tạo"]


def test_sightings_are_all_counted_but_sentences_are_capped(engine):
    for n in range(60):
        sentence = f"Ngân hàng giải ngân đợt {n}."
        engine.vocabulary.observe("giải ngân", sentence, sentence.index("giải"), "doc")
    engine.vocabulary.observe("giải ngân", sentence, sentence.index("giải"), "doc")
    assert engine.vocabulary.lookup("giải ngân")["frequency"] == 61
    assert engine.db.one("SELECT count(*) AS n FROM phrase_contexts")["n"] == 50
    assert engine.vocabulary.search("giải ngan")[0]["text"] == "giải ngân"
    with pytest.raises(ValueError):
        engine.vocabulary.observe("giải ngân", sentence, 0)


def test_tree_keeps_its_closure_when_nodes_are_added_and_moved(engine):
    tree = engine.knowledge
    finance = tree.add_node("Tài chính", "DOMAIN")
    bank = tree.add_node("Ngân hàng", "CATEGORY", finance)
    credit = tree.add_node("Hoạt động tín dụng", "CATEGORY", bank)
    disburse = tree.add_node("Giải ngân", "CONCEPT", credit)
    assert [(n["name"], n["depth"]) for n in tree.subtree(finance)][-1] == ("Giải ngân", 3)
    assert [n["name"] for n in tree.ancestors(disburse)] == ["Hoạt động tín dụng", "Ngân hàng", "Tài chính"]
    tree.move_node(credit, finance)
    assert [n["name"] for n in tree.ancestors(disburse)] == ["Hoạt động tín dụng", "Tài chính"]
    assert [n["name"] for n in tree.subtree(bank)] == ["Ngân hàng"]
    with pytest.raises(psycopg.errors.RaiseException):
        tree.move_node(finance, disburse)
    with pytest.raises(psycopg.errors.UniqueViolation):
        tree.add_node("Tài chính", "DOMAIN")


def test_relations_join_concepts_and_need_evidence(engine):
    a = engine.knowledge.add_concept("Vietcombank", "ENTITY")
    b = engine.knowledge.add_concept("Ngân hàng thương mại", "ABSTRACT")
    with pytest.raises(ValueError):
        engine.knowledge.relate(a, "INSTANCE_OF", b, " ")
    engine.knowledge.relate(a, "INSTANCE_OF", b, "bài 1")
    assert engine.knowledge.neighbours(b)[0]["evidence"] == ["bài 1"]


def test_api_needs_the_key_and_takes_only_candidates(client, engine):
    assert client.get("/healthz").status_code == 200
    assert client.post("/v1/retrieve", json={"text": "x"}).status_code == 401
    assert client.post("/v1/vocabulary", headers=KEY, json={"text": "Phong tỏa"}).json() == {"created": True}
    assert client.get("/v1/vocabulary/phong tỏa", headers=KEY).json()["status"] == "candidate"
    node = client.post("/v1/tree/nodes", headers=KEY, json={"name": "Pháp luật", "type": "DOMAIN"}).json()["id"]
    assert client.get(f"/v1/tree/nodes/{node}/subtree", headers=KEY).json()[0]["status"] == "DRAFT"
    assert client.post("/v1/concepts", headers=KEY, json={"name": "x", "type": "SAI"}).status_code == 422
    assert client.get("/v1/tree/nodes/khong-phai-uuid/subtree", headers=KEY).status_code == 422
    assert client.post("/v1/semantic/embed", headers=KEY, json={"texts": ["a"]}).status_code == 503
    assert client.post("/v1/entities/resolve", headers=KEY, json={"name": "A", "type": "X"}).status_code == 422
    assert client.get("/v1/context/nga", headers=KEY).status_code == 404
    assert client.get("/v1/context/anh", headers=KEY).json()["canonical"] == "Anh"


def test_service_refuses_to_start_without_a_key(engine):
    with pytest.raises(RuntimeError):
        create_app(Settings(), engine)


def _documents(n=30):
    return [{"cluster_id": f"c{i}", "title": "Đẩy nhanh giải ngân vốn đầu tư công tại Hà Nội",
             "category": "kinh-doanh", "facts": [{"text": "Các địa phương cần giải ngân vốn đầu tư công đúng hạn."}]}
            for i in range(n)]


def test_mining_keeps_recurring_phrases_not_their_fragments():
    texts = [m["text"] for m in mine(_documents(), min_documents=25, min_score=0.5)]
    assert any("giải ngân vốn" in t for t in texts)
    assert "giải ngân" not in texts and not any("Hà" in t for t in texts)


def test_checker_grades_against_reviewed_and_reference_names():
    reference = [("Đà Nẵng", "LOCATION", "Đà Nẵng"), ("Bộ Công an", "ORGANIZATION", "Bộ Công an")]
    checker = Checker([{"name": "VOV.VN", "type": "PERSON", "status": "rejected"}], reference)
    report = checker.run([{"cluster_id": "c", "title": "Bộ Công an làm việc tại Đà Nẵng",
                           "entities": {"organizations": ["Bộ Công"], "people": ["VOV.VN", "Ai Đó"]},
                           "facts": [{"text": "VOV.VN - tin ngắn", "entities": []}]}])
    assert report["entities"]["ORGANIZATION"]["truncated"] == 1
    assert report["entities"]["PERSON"] == {"confirmed": 0, "rejected": 1, "truncated": 0, "unverified": 1}
    assert report["reference_recall"]["LOCATION"]["recall"] == 0
    assert report["facts"]["boilerplate"] == 1


def test_frequency_alone_does_not_raise_or_lower_priority():
    common = scores(100, 1000, {"a": 1, "b": 1}, 3, 3, 100)
    plain = scores(100, 1000, {"a": 1, "b": 1}, 1, 1, 100)
    assert common["priority_score"] > plain["priority_score"]


def test_a_person_outranks_a_model_and_rejected_claims_stay(engine):
    claim = engine.evaluation.claim("entity", "NHNN", "IS_A", "Ngân hàng thương mại", "MODEL")
    assert engine.evaluation.judge(claim, "TRUE", "MODEL", "m1") == "ACCEPTED"
    assert engine.evaluation.judge(claim, "FALSE", "HUMAN", "v") == "REJECTED"
    assert engine.evaluation.judge(claim, "TRUE", "MODEL", "m2") == "REJECTED"
    assert engine.db.one("SELECT count(*) AS n FROM knowledge_judgments")["n"] == 3


def test_sync_resumes_and_the_build_is_repeatable(engine):
    class Client:
        calls = []

        def page(self, **params):
            self.calls.append(params)
            return {"items": [{"cluster_id": d["cluster_id"], "title": d["title"], "category_id": d["category"],
                               "facts": d["facts"]} for d in _documents()], "next_after": "x|1", "has_more": False}

    assert sync(Client(), engine.db, 7)["clusters"] == 30
    sync(Client(), engine.db, 7)
    assert Client.calls[-1]["after"] == "x|1"
    docs = build.documents(engine.db)
    build.fill_phrases(engine.db, docs)
    build.fill_phrases(engine.db, docs)
    phrase = engine.db.one("SELECT canonical_text, frequency FROM phrases ORDER BY frequency DESC LIMIT 1")
    assert phrase["frequency"] == 30
    build.annotate(engine.db, {"domains": {"kinh-te": [phrase["canonical_text"]]}}, "MODEL")
    build.annotate(engine.db, {"domains": {"kinh-te": [phrase["canonical_text"]]}}, "MODEL")
    assert engine.db.one("SELECT count(*) AS n FROM concepts")["n"] == 1
    assert build.build_profiles(engine.db) >= 1
    assert engine.search.priority()[0]["priority_score"] > 0
    first = build.release(engine.db, "a", {})
    assert engine.db.one("SELECT count(*) AS n FROM knowledge_release_items WHERE version = %s AND kind = 'concept'",
                         (first,))["n"] == 1


def test_processors_read_verdicts_and_write_sightings(client, engine):
    records = [{"name": "Bộ", "type": "ORGANIZATION", "seen": 5},
               {"name": "Sở Mới", "type": "ORGANIZATION", "seen": 3, "examples": ["a", "b"]},
               {"name": "x", "type": "LOAI-LA"}]
    body = {"source": "story-api", "records": records}
    assert client.post("/v1/entities/observations", headers=KEY, json=body).json() == {"stored": 2}
    assert engine.db.one("SELECT status, count FROM entities WHERE name = 'Bộ'")["status"] == "rejected"
    assert engine.db.one("SELECT count FROM entities WHERE name = 'Sở Mới'")["count"] == 3
    names = {r["name"]: r["status"] for r in client.get("/v1/entities/reviewed", headers=KEY).json()}
    assert names["Bộ"] == "rejected" and "Sở Mới" not in names


def test_a_model_labels_facts_but_never_overrules_a_person(client, engine):
    from kie.pipeline.build import harvest_entities
    text = "Ông Trần Văn Bảy đến thăm Công ty Sao Mai tại tỉnh Cà Mau vào sáng nay, theo ghi nhận."
    docs = [{"cluster_id": "c1", "title": "t", "entities": {"people": ["Sao Mai"]},
             "facts": [{"fact_id": "f1", "text": text, "entities": []}]}]
    engine.db.execute("INSERT INTO source_documents (cluster_id, title, entities, facts) VALUES "
                      "('c1', 't', %s::jsonb, %s::jsonb)", (json.dumps(docs[0]["entities"]), json.dumps(docs[0]["facts"])))
    assert harvest_entities(engine.db, docs)["new"] == 1
    assert harvest_entities(engine.db, docs)["new"] == 0
    assert client.get("/v1/review/facts", headers=KEY).json()[0]["fact_id"] == "f1"
    client.post("/v1/review/label", headers=KEY, json={"kind": "entity", "key": "Sao Mai", "type": "PERSON",
                                                      "judgment": "FALSE", "reviewer": "v"})
    model = {"cluster_id": "c1", "fact_id": "f1", "reviewer": "claude"}
    invented = [{"name": "Đà Lạt", "type": "LOCATION"}]
    assert client.post("/v1/review/facts", headers=KEY, json={**model, "entities": invented}).status_code == 422
    names = [{"name": "Trần Văn Bảy", "type": "PERSON"}, {"name": "Sao Mai", "type": "PERSON"}]
    done = client.post("/v1/review/facts", headers=KEY, json={**model, "entities": names}).json()
    assert done["new"] == 1 and done["kept_earlier_verdict"] == ["Sao Mai"]
    assert client.get("/v1/review/facts", headers=KEY).json() == []
    response = client.post("/v1/review/label", headers=KEY, json={
        "kind": "entity", "key": "Sao Mai", "type": "PERSON", "judgment": "TRUE", "reviewer": "claude",
        "reviewer_type": "MODEL"})
    assert response.status_code == 422


def test_the_most_specific_rule_decides_and_conflicts_wait(engine):
    from kie.services.entity_rules import EntityRules
    rules = EntityRules(engine.db)
    rules.add("Pháp", "LOCATION", "TRUE", "v", "HUMAN")
    rules.add("Pháp", "LOCATION", "FALSE", "v", "HUMAN", left="tòa")
    rules.add("Pháp", "LOCATION", "TRUE", "v", "HUMAN", left="tòa", right="xét")
    rules.add("Pháp", "LOCATION", "FALSE", "v", "HUMAN", left="ảnh", right="chụp")
    rules.add("Pháp", "LOCATION", "TRUE", "v", "HUMAN", left="ảnh")
    rules.add("Pháp", "LOCATION", "FALSE", "v", "HUMAN", left="ảnh")
    found = rules.decide("Pháp", "LOCATION",
                         "Tòa Pháp xét xử vụ án; ông Pháp đến; ảnh Pháp chụp tại đây; ảnh Pháp đẹp.")
    # two words around beat one word; a tie between a TRUE and a FALSE rule is UNCERTAIN
    assert [v["verdict"] for v in found] == ["TRUE", "TRUE", "FALSE", "UNCERTAIN"]
    assert rules.decide("Pháp", "LOCATION", "Nước Pháp tổ chức hội nghị.")[0]["verdict"] == "TRUE"
    with pytest.raises(ValueError):
        rules.add("Pháp", "LOCATION", "MAYBE", "v", "HUMAN")


def test_spelling_variants_count_toward_the_held_name(engine):
    from kie.services.entity_rules import EntityRules  # noqa: F401
    engine.entity.repository.observe("Sở  Nội vụ", "ORGANIZATION", 2, ["a"], "story-api")
    engine.entity.repository.observe("sở nội vụ", "ORGANIZATION", 3, ["b"], "story-api")
    rows = engine.db.all("SELECT name, count FROM entities WHERE type = 'ORGANIZATION' AND lower(regexp_replace(name, '\\s+', ' ', 'g')) = 'sở nội vụ'")
    assert len(rows) == 1 and rows[0]["count"] == 5


def test_an_entity_can_be_read_and_labelled_through_the_api(client, engine):
    engine.entity.resolve("Trần Văn Bảy", "PERSON", "Ông Trần Văn Bảy đến thăm tỉnh Cà Mau.")
    listed = client.get("/v1/entities", headers=KEY, params={"status": "candidate", "type": "PERSON", "q": "bảy"})
    assert [e["name"] for e in listed.json()] == ["Trần Văn Bảy"]
    assert client.get("/v1/entities", headers=KEY, params={"status": "nope"}).status_code == 422
    body = {"name": "Trần Văn Bảy", "type": "PERSON", "judgment": "TRUE", "reviewer": "claude",
            "reviewer_type": "MODEL"}
    labelled = client.post("/v1/entities/label", headers=KEY, json=body).json()
    assert labelled["status"] == "approved" and labelled["judgments"][0]["reviewer_type"] == "MODEL"
    read = client.get("/v1/entities/lookup", headers=KEY, params={"name": "Trần Văn Bảy", "type": "PERSON"})
    assert read.json()["judgments"][0]["reviewer_id"] == "claude"
    assert client.get("/v1/entities/lookup", headers=KEY, params={"name": "Ai Đó", "type": "PERSON"}).status_code == 404
    person = {**body, "judgment": "FALSE", "reviewer": "nguoi", "reviewer_type": "HUMAN"}
    assert client.post("/v1/entities/label", headers=KEY, json=person).json()["status"] == "rejected"
    refused = client.post("/v1/entities/label", headers=KEY, json={**body, "judgment": "TRUE"})
    assert refused.status_code == 422
    assert client.get("/v1/entities/lookup", headers=KEY, params={"name": "Trần Văn Bảy", "type": "PERSON"}
                      ).json()["status"] == "rejected"
