import asyncio
from datetime import datetime, timedelta, timezone

import mongomock

from story_intelligence.facts.fact_sheet_service import FactSheetService
from story_intelligence.facts.llm_fact_extractor import ClusterFactExtraction, EvidenceCitation, FactCandidate
from story_intelligence.repositories import ensure_indexes
from story_intelligence.repositories import FactSheetRepository, MembershipRepository, SourceItemRepository
from story_intelligence.services.story_pipeline import StoryPipeline


class _FakeExtractor:
    """Avoids a real Anthropic API call in these offline pipeline tests --
    fact-content correctness is covered by test_fact_sheet.py; these tests
    only exercise clustering/trend/audit plumbing around FactSheetService."""

    def extract(self, evidence_units):
        if not evidence_units:
            return ClusterFactExtraction()
        unit = evidence_units[0]
        return ClusterFactExtraction(
            facts=[
                FactCandidate(
                    local_id="f1",
                    subject="Sự kiện",
                    predicate="ghi nhận",
                    value="thông tin mới",
                    sentence=unit.text,
                    citations=[EvidenceCitation(evidence_id=unit.evidence_id, source_item_id=str(unit.source_item_id), quote=unit.text)],
                )
            ]
        )


def _pipeline(db):
    return StoryPipeline(db, facts_service=FactSheetService(FactSheetRepository(db), extractor=_FakeExtractor()))


def test_pipeline_is_idempotent_and_same_source_not_double_counted():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    item = {
        "_id": "a",
        "source_item_key": "a",
        "source_id": "vnexpress",
        "canonical_url": "https://a",
        "title_raw": "Tạm đóng tuyến đường X ngày 20/7",
        "summary_raw": "Cơ quan A tại Hà Nội thông báo tạm đóng tuyến đường X ngày 20/7",
        "category_id": "thoi-su",
        "published_at": now,
    }
    db.source_items.insert_one(item)
    pipeline = _pipeline(db)
    first = asyncio.run(pipeline.process_new_item("a"))
    second = asyncio.run(pipeline.process_new_item("a"))
    assert first["cluster_id"] == second["cluster_id"]
    assert db.cluster_memberships.count_documents({"active": True}) == 1
    assert db.fact_sheets.count_documents({}) == 1
    assert db.story_clusters.find_one({"cluster_id": first["cluster_id"]})["source_count"] == 1
    assert db.story_clusters.find_one({"cluster_id": first["cluster_id"]})["entities"]["locations"] == ["Hà Nội"]
    assert db.story_clusters.find_one({"cluster_id": first["cluster_id"]})["source_ids"] == ["vnexpress"]
    # The synchronous pipeline path is unversioned, unlike VerificationWorker's
    # queued path, which stamps VERIFICATION_VERSION on the same fields.
    assert "verification_version" not in db.story_clusters.find_one({"cluster_id": first["cluster_id"]})
    assert "version" not in db.source_items.find_one({"_id": "a"})["content_intelligence"]


def test_unclustered_batch_round_robins_across_sources():
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    for index in range(20):
        db.source_items.insert_one(
            {
                "_id": f"vne-{index}",
                "source_id": "vnexpress",
                "published_at": now - timedelta(minutes=index),
            }
        )
    for index in range(3):
        db.source_items.insert_one(
            {
                "_id": f"nld-{index}",
                "source_id": "nld",
                "published_at": now - timedelta(days=20, minutes=index),
            }
        )

    selected = SourceItemRepository(db).list_unclustered(MembershipRepository(db), limit=6)

    assert [item["source_id"] for item in selected].count("vnexpress") == 3
    assert [item["source_id"] for item in selected].count("nld") == 3


def test_pipeline_audit_records_land_in_story_runs_not_sync_runs():
    db = mongomock.MongoClient().db
    # sync's own run_id unique index, to prove story_intelligence's audit
    # writes no longer share this collection and can't collide with it.
    db.sync_runs.create_index("run_id", unique=True)
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    for identifier, title in (("a", "Hà Nội tạm đóng tuyến đường X"), ("b", "Đà Nẵng khai trương bệnh viện mới")):
        db.source_items.insert_one(
            {
                "_id": identifier,
                "source_item_key": identifier,
                "source_id": "vnexpress",
                "canonical_url": f"https://example.test/{identifier}",
                "title_raw": title,
                "summary_raw": "Thông tin sự kiện được ghi nhận hôm nay.",
                "category_id": "thoi-su",
                "published_at": now,
            }
        )

    pipeline = _pipeline(db)
    asyncio.run(pipeline.process_new_item("a"))
    asyncio.run(pipeline.process_new_item("b"))

    assert db.sync_runs.count_documents({}) == 0

    audits = list(db.story_runs.find({"run_type": "story_intelligence"}))
    assert len(audits) == 2
    assert len({audit["run_id"] for audit in audits}) == 2
    assert all(audit["run_id"].startswith("story_") for audit in audits)


def test_nearby_articles_about_same_person_are_combined_into_one_cluster():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    articles = [
        ("a", "vnexpress", "Thủ tướng Phạm Minh Chính chủ trì phiên họp Chính phủ", now),
        ("b", "tuoitre", "Thủ tướng Phạm Minh Chính yêu cầu đẩy nhanh giải ngân", now + timedelta(minutes=45)),
    ]
    for identifier, source, title, published_at in articles:
        db.source_items.insert_one(
            {
                "_id": identifier,
                "source_item_key": identifier,
                "source_id": source,
                "canonical_url": f"https://example.test/{identifier}",
                "title_raw": title,
                "summary_raw": "Thông tin mới được công bố trong phiên họp hôm nay.",
                "category_id": "thoi-su",
                "published_at": published_at,
            }
        )
    pipeline = _pipeline(db)
    first = asyncio.run(pipeline.process_new_item("a"))
    second = asyncio.run(pipeline.process_new_item("b"))
    cluster = db.story_clusters.find_one({"cluster_id": first["cluster_id"]})
    sheet = db.fact_sheets.find_one({"cluster_id": first["cluster_id"]}, sort=[("revision", -1)])
    assert second["cluster_id"] == first["cluster_id"]
    assert cluster["article_count"] == 2
    assert cluster["source_count"] == 2
    assert len(sheet["source_summary"]) == 2
    membership = db.cluster_memberships.find_one({"source_item_id": "b", "active": True})
    assert membership["assignment_version"] == "cluster-evidence-v3"
    assert membership["reason_codes"]
    assert membership["cohesion"]["passed"] is True
    assert membership["member_comparisons"]
