from datetime import datetime, timedelta, timezone

import mongomock
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.facts.local_fact_extractor import (
    ClusterFactExtraction,
    EvidenceCitation,
    FactCandidate,
)
from pipeline.story_pipeline_worker import StoryPipelineWorker
from repositories import (
    FactSheetRepository,
    MembershipRepository,
    SourceItemRepository,
    ensure_indexes,
)
from services.story_api_services import StoryApiServices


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
                    citations=[
                        EvidenceCitation(
                            evidence_id=unit.evidence_id,
                            source_item_id=str(unit.source_item_id),
                            quote=unit.text,
                        )
                    ],
                )
            ]
        )


def _pipeline(db):
    facts = FactSheetService(FactSheetRepository(db), extractor=_FakeExtractor())
    return StoryApiServices(db, facts_service=facts), StoryPipelineWorker(
        db, facts_service=facts
    )


def _process(services, worker, item_id):
    job = services.jobs.submit_item(item_id)
    worker.process_queued_jobs(limit=1)
    return services.jobs.get_job_status(job["job_id"])


def _seed_snapshot(db, item_id, text="Nội dung bài viết đã được chuẩn hóa."):
    db.source_snapshots.insert_one(
        {
            "source_item_id": item_id,
            "text_content": text,
            "normalization": {
                "version": "extract-normalize-v1",
                "status": "valid",
                "normalized_at": datetime.now(timezone.utc),
            },
        }
    )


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
    _seed_snapshot(db, "a", item["summary_raw"])
    services, worker = _pipeline(db)
    first = _process(services, worker, "a")
    second = _process(services, worker, "a")
    assert first["cluster_id"] == second["cluster_id"]
    assert db.cluster_memberships.count_documents({"active": True}) == 1
    assert db.fact_sheets.count_documents({}) == 1
    assert (
        db.story_clusters.find_one({"cluster_id": first["cluster_id"]})["source_count"]
        == 1
    )
    assert db.story_clusters.find_one({"cluster_id": first["cluster_id"]})["entities"][
        "locations"
    ] == ["Hà Nội"]
    assert db.story_clusters.find_one({"cluster_id": first["cluster_id"]})[
        "source_ids"
    ] == ["vnexpress"]
    assert (
        db.story_clusters.find_one({"cluster_id": first["cluster_id"]})[
            "verification_version"
        ]
        == "verification-v1"
    )
    assert (
        db.source_items.find_one({"_id": "a"})["content_intelligence"]["version"]
        == "verification-v1"
    )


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

    selected = SourceItemRepository(db).list_unclustered(
        MembershipRepository(db), limit=6
    )

    assert [item["source_id"] for item in selected].count("vnexpress") == 3
    assert [item["source_id"] for item in selected].count("nld") == 3


def test_pipeline_runs_are_tracked_by_durable_jobs_not_sync_runs():
    db = mongomock.MongoClient().db
    # sync's own run_id unique index, to prove story_intelligence's audit
    # writes no longer share this collection and can't collide with it.
    db.sync_runs.create_index("run_id", unique=True)
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    for identifier, title in (
        ("a", "Hà Nội tạm đóng tuyến đường X"),
        ("b", "Đà Nẵng khai trương bệnh viện mới"),
    ):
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
        _seed_snapshot(db, identifier, title)

    services, worker = _pipeline(db)
    _process(services, worker, "a")
    _process(services, worker, "b")

    assert db.sync_runs.count_documents({}) == 0

    assert db.story_runs.count_documents({}) == 0
    assert db.cluster_jobs.count_documents({"status": "completed"}) == 2
    assert (
        db.context_jobs.count_documents(
            {"status": {"$in": ["completed", "insufficient_data"]}}
        )
        == 2
    )


def test_nearby_articles_about_same_person_are_combined_into_one_cluster():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    articles = [
        (
            "a",
            "vnexpress",
            "Thủ tướng Phạm Minh Chính chủ trì phiên họp Chính phủ",
            now,
        ),
        (
            "b",
            "tuoitre",
            "Thủ tướng Phạm Minh Chính yêu cầu đẩy nhanh giải ngân",
            now + timedelta(minutes=45),
        ),
    ]
    for identifier, source, title, published_at in articles:
        db.source_items.insert_one(
            {
                "_id": identifier,
                "source_item_key": identifier,
                "source_id": source,
                "canonical_url": f"https://example.test/{identifier}",
                "title_raw": title,
                "summary_raw": "Văn phòng Chính phủ cho biết phiên họp tập trung bàn việc giải ngân vốn đầu tư công của cả nước. "
                "Các bộ ngành được yêu cầu báo cáo tiến độ từng dự án trọng điểm trước ngày cuối cùng của tháng.",
                "category_id": "thoi-su",
                "published_at": published_at,
            }
        )
        _seed_snapshot(db, identifier, title)
    services, worker = _pipeline(db)
    first = _process(services, worker, "a")
    second = _process(services, worker, "b")
    cluster = db.story_clusters.find_one({"cluster_id": first["cluster_id"]})
    sheet = db.fact_sheets.find_one(
        {"cluster_id": first["cluster_id"]}, sort=[("revision", -1)]
    )
    assert second["cluster_id"] == first["cluster_id"]
    assert cluster["article_count"] == 2
    assert cluster["source_count"] == 2
    assert len(sheet["source_summary"]) == 2
    membership = db.cluster_memberships.find_one(
        {"source_item_id": "b", "active": True}
    )
    assert membership["assignment_version"] == "cluster-evidence-v3"
    assert membership["reason_codes"]
    assert membership["cohesion"]["passed"] is True
    assert membership["member_comparisons"]
