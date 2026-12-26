"""case_links mapping table: cluster- and article-level links, the finder's
identity guard, and that a person's decisions survive a rebuild."""

from datetime import datetime, timedelta

import mongomock
from bson import ObjectId

from pipeline.legal_case.case_registry import CaseRegistry
from pipeline.legal_case.dossier_builder import CaseDossierBuilder
from pipeline.legal_case.related_finder import LegalCaseRelatedFinder
from repositories import (
    CaseLinkRepository,
    CaseRepository,
    ClusterRepository,
    FactSheetRepository,
    MembershipRepository,
    ensure_indexes,
)

_NOW = datetime(2026, 12, 18, 12, 0)


def _cluster(cluster_id, title, tokens, category="phap-luat", **extra):
    return {
        "cluster_id": cluster_id,
        "canonical_title": title,
        "category_id": category,
        "status": "developing",
        "candidate_tokens": tokens,
        "last_activity_at": _NOW,
        **extra,
    }


def _world():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    case_tokens = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
    db.story_clusters.insert_many(
        [
            _cluster("seed", "Vụ Alpha Bravo Charlie Delta bị bắt", case_tokens),
            _cluster("same", "Alpha Bravo Charlie Delta hầu tòa", case_tokens),
            # one identifying name only -> weak
            _cluster("weak", "Delta Echo Foxtrot ở nơi khác", ["delta", "echo", "foxtrot", "x1", "x2", "x3"]),
            # Seed with no names: only generic vocabulary.
            _cluster("nameless", "Lùi xe đầu kéo gây tai nạn chết người", ["lùi", "xe", "kéo", "tai", "nạn", "chết"]),
            _cluster("other-crash", "Xe tải gây tai nạn chết người", ["xe", "tải", "tai", "nạn", "chết", "người"]),
        ]
        + [
            _cluster(f"noise{i}", f"tin {i}", ["tai", "nạn", "chết", "xe", f"n{i}"], category="thoi-su")
            for i in range(300)
        ]
    )
    db.cluster_memberships.insert_many(
        [
            {"cluster_id": "seed", "source_item_id": ObjectId(), "active": True, "source_id": "a"},
            {"cluster_id": "same", "source_item_id": ObjectId(), "active": True, "source_id": "b"},
            {"cluster_id": "weak", "source_item_id": ObjectId(), "active": True, "source_id": "c"},
        ]
    )
    return db


def _registry(db):
    repo = ClusterRepository(db)
    return repo, CaseRegistry(
        CaseRepository(db), CaseLinkRepository(db), repo, MembershipRepository(db)
    )


def _register(db, seed_id="seed", now=_NOW):
    repo, registry = _registry(db)
    finder = LegalCaseRelatedFinder(repo)
    seed = repo.get(seed_id)
    return registry.register(seed, finder.find_links(seed, min_score=0.1, min_overlap=2), now=now)


def test_nameless_seed_is_not_merged_with_other_crashes():
    db = _world()
    repo = ClusterRepository(db)
    found = LegalCaseRelatedFinder(repo).find_links(repo.get("nameless"), min_score=0.1, min_overlap=2)
    assert found["links"] == [] and found["reason"] == "no_identifying_tokens"
    registered = _register(db, "nameless")
    assert registered["member_ids"] == ["nameless"]  # filed alone
    assert db.cases.find_one({"seed_cluster_id": "nameless"})["link_reason"] == "no_identifying_tokens"


def test_register_stores_cluster_and_article_links_and_only_strong_are_members():
    db = _world()
    registered = _register(db)
    assert registered["member_ids"] == ["seed", "same"]  # weak is not a member
    links = CaseLinkRepository(db)
    case_id = registered["case_id"]
    clusters = {l["ref_id"]: l for l in links.list_for_case(case_id, kind="cluster")}
    assert clusters["same"]["confidence"] == "strong" and clusters["weak"]["confidence"] == "weak"
    assert clusters["seed"]["relation"] == "seed"
    articles = links.list_for_case(case_id, kind="article")
    assert {a["cluster_id"] for a in articles} == {"seed", "same", "weak"}
    assert {a["confidence"] for a in articles if a["cluster_id"] == "weak"} == {"weak"}
    # pointer on the cluster document
    assert ClusterRepository(db).get("same")["case_id"] == case_id


def test_rebuild_keeps_manual_decisions_and_marks_vanished_links_stale():
    db = _world()
    first = _register(db)
    links = CaseLinkRepository(db)
    case_id = first["case_id"]
    assert links.set_status(case_id, "cluster", "same", "rejected")
    # the finder no longer sees "weak": it falls out of the window
    db.story_clusters.update_one({"cluster_id": "weak"}, {"$set": {"last_activity_at": _NOW - timedelta(days=200)}})
    again = _register(db, now=_NOW + timedelta(hours=1))
    assert again["case_id"] == case_id
    assert again["member_ids"] == ["seed"]  # rejected stays out
    rows = {l["ref_id"]: l for l in links.list_for_case(case_id, kind="cluster")}
    assert rows["same"]["status"] == "rejected"
    assert rows["weak"]["status"] == "stale"


def test_confirmed_cluster_stays_member_when_finder_misses_it():
    db = _world()
    first = _register(db)
    links = CaseLinkRepository(db)
    links.set_status(first["case_id"], "cluster", "weak", "confirmed")
    again = _register(db, now=_NOW + timedelta(hours=1))
    assert "weak" in again["member_ids"]


def test_other_seed_of_same_case_reuses_case_id():
    db = _world()
    first = _register(db)
    second = _register(db, "same", now=_NOW + timedelta(hours=1))
    assert second["case_id"] == first["case_id"]
    assert db.cases.count_documents({}) == 1


def test_merged_cluster_is_replaced_by_its_target():
    db = _world()
    db.story_clusters.insert_one(_cluster("target", "Alpha Bravo Charlie Delta tổng hợp", ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]))
    db.story_clusters.update_one({"cluster_id": "same"}, {"$set": {"status": "merged", "merged_into": "target"}})
    # merged clusters are not live candidates, so simulate the stale found row
    repo, registry = _registry(db)
    seed = repo.get("seed")
    found = {"links": [{"cluster_id": "same", "score": 0.9, "overlap": 5, "shared_tokens": ["alpha"],
                        "confidence": "strong", "category_id": "phap-luat", "relation": "same_case_news",
                        "reason": "x"}], "rare": set(), "identifying": set(), "reason": None}
    registered = registry.register(seed, found, now=_NOW)
    assert registered["member_ids"] == ["seed", "target"]


def test_fact_of_rejected_article_is_dropped_from_dossier():
    db = _world()
    article = ObjectId()
    db.cluster_memberships.insert_one({"cluster_id": "same", "source_item_id": article, "active": True, "source_id": "z"})
    FactSheetRepository(db).collection.insert_one(
        {"cluster_id": "same", "revision": 1, "single_source_facts": [], "confirmed_facts": [
            {"fact_id": "f1", "sentence": "Alpha Bravo bị khởi tố về tội lừa đảo chiếm đoạt tài sản của nhiều người.",
             "citation_source_item_ids": [str(article)]}]}
    )
    repo, registry = _registry(db)
    links = CaseLinkRepository(db)
    case_id = _register(db)["case_id"]
    links.set_status(case_id, "article", str(article), "rejected")
    builder = CaseDossierBuilder(LegalCaseRelatedFinder(repo), FactSheetRepository(db), repo, registry)
    dossier = builder.build(repo.get("seed"), now=_NOW + timedelta(hours=1))
    assert dossier["dropped"].get("rejected_article") == 1
    assert dossier["case_id"] == case_id


def test_homonym_sharing_one_name_is_weak_not_strong():
    db = _world()
    seed_tokens = ["thanh", "nhàn", "giám", "hầu", "tòa", "tiền", "a1", "a2", "a3"]
    db.story_clusters.insert_many(
        [
            _cluster("hospital", "Cựu giám đốc Bệnh viện Thanh Nhàn hầu tòa", seed_tokens),
            _cluster("person", "Chủ tịch Thanh Nhàn bị khởi tố giám đốc hầu tòa", ["thanh", "nhàn", "giám", "hầu", "tòa", "aic"]),
        ]
    )
    # "thanh" is a common syllable in real news, so it is not identifying.
    db.story_clusters.insert_many(
        [_cluster(f"thanh{i}", f"tin thanh {i}", ["thanh", f"t{i}"], category="thoi-su") for i in range(20)]
    )
    repo = ClusterRepository(db)
    found = LegalCaseRelatedFinder(repo).find_links(repo.get("hospital"), min_score=0.1, min_overlap=2)
    rows = {r["cluster_id"]: r for r in found["links"]}
    assert "person" in rows and rows["person"]["confidence"] == "weak"
