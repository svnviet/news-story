from datetime import datetime, timezone

import mongomock

from pipeline.entity.vocabulary import Vocabulary
from repositories.entity_dictionary_repository import EntityDictionaryRepository
from services.entity_quality_service import EntityQualityService


def _service():
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    db.story_clusters.insert_one({
        "cluster_id": "c1", "canonical_title": "Bộ Ngoại giao thông tin", "article_count": 3,
        "last_activity_at": now, "entities": {"organizations": ["Bộ", "Bộ Ngoại"], "people": [], "locations": ["TPHCM"]},
    })
    db.source_items.insert_one({"_id": 1, "title_raw": "Bộ Ngoại giao thông tin", "first_seen_at": now})
    db.cluster_memberships.insert_one({"cluster_id": "c1", "source_item_id": 1, "active": True})
    db.fact_sheets.insert_one({"cluster_id": "c1", "revision": 1, "single_source_facts": [{"sentence": "Một câu."}]})
    return db, EntityQualityService(EntityDictionaryRepository(db), db.story_clusters,
                                    db.source_items, db.cluster_memberships, db.fact_sheets)


def test_review_decisions_reach_the_dictionary_and_skip_blank_rows():
    db, service = _service()
    service.dictionary.collection.insert_one(
        {"name": "Sở Y tế", "type": "ORGANIZATION", "status": "candidate", "count": 9, "examples": []})
    rows = service.export_review(10)
    assert service.apply_review(rows, "llm") == {"applied": 0, "skipped": 1}
    rows[0]["status"] = "approved"
    assert service.apply_review(rows, "llm")["applied"] == 1
    assert service.dictionary.reviewed()[0]["canonical"] == "Sở Y tế"


def test_report_samples_and_score_computes_precision():
    _, service = _service()
    metrics, sample = service.report(days=7, sample=10)
    assert metrics["names"]["generic_organizations"] == 1
    assert sample["clusters"][0]["titles"] == ["Bộ Ngoại giao thông tin"]
    sample["entities"][0]["correct"] = False
    sample["entities"][1]["correct"] = True
    assert service.score(sample, "llm")["entities"] == {"judged": 2, "correct": 1, "precision": 0.5}


def test_backfill_writes_only_when_asked():
    db, service = _service()
    assert service.backfill(7, Vocabulary(), apply=False)["changed"] == 1
    assert db.story_clusters.find_one()["entities"]["organizations"] == ["Bộ", "Bộ Ngoại"]
    service.backfill(7, Vocabulary(), apply=True)
    assert db.story_clusters.find_one()["entities"] == {
        "organizations": ["Bộ Ngoại giao"], "people": [], "locations": ["TP.HCM"]}


def test_verdicts_accumulate_reject_a_name_and_can_reverse_it():
    db, service = _service()

    def judge(cluster, correct, name="Bộ Khoa"):
        row = {"cluster_id": cluster, "type": "ORGANIZATION", "name": name, "correct": correct}
        return service.score({"entities": [row]}, "llm")["dictionary_changes"]

    assert judge("a", False) == [] and judge("a", False) == []  # the same story counts once
    assert judge("b", False) == []
    assert judge("c", False)[0]["status"] == "rejected"
    assert judge("d", True)[0]["status"] == "candidate"
    assert len(service.dictionary.get("Bộ Khoa", "ORGANIZATION")["history"]) == 2
    assert len(service.dictionary.wrong_cases(10)) == 3


def test_verdicts_never_override_a_human_decision():
    _, service = _service()
    service.apply_review([{"name": "Sở A", "type": "ORGANIZATION", "status": "approved"}], "human")
    for cluster in "abc":
        service.score({"entities": [{"cluster_id": cluster, "type": "ORGANIZATION",
                                     "name": "Sở A", "correct": False}]}, "llm")
    assert service.dictionary.get("Sở A", "ORGANIZATION")["status"] == "approved"


def test_stored_extractions_are_queued_as_candidates_only():
    db = mongomock.MongoClient().db
    entity = {"type": "PERSON", "canonical": "VOV.VN"}
    db.article_extractions.insert_many([
        {"entities": [entity], "evidence_units": [{"text": "Theo VOV.VN, trời mưa."}]} for _ in range(3)
    ] + [{"entities": [{"type": "PERSON", "canonical": "Hiếm Gặp"}]}])
    dictionary = EntityDictionaryRepository(db)
    service = EntityQualityService(dictionary, db.story_clusters, db.source_items,
                                   db.cluster_memberships, db.fact_sheets)

    assert service.mine_stored(db.article_extractions, 3) == {"names": 1, "new": 1}
    assert dictionary.reviewed() == []
    row = dictionary.candidates(10)[0]
    assert (row["name"], row["count"], row["examples"]) == ("VOV.VN", 3, ["Theo VOV.VN, trời mưa."])
