from datetime import datetime, timezone

import mongomock
from pipeline.clustering.cluster_service import ClusterService
from repositories import (
    ClusterRepository,
    MembershipRepository,
    SourceItemRepository,
    ensure_indexes,
)


def _source(identifier, source_id, title):
    return {
        "_id": identifier,
        "source_item_key": identifier,
        "source_id": source_id,
        "canonical_url": f"https://example.test/{identifier}",
        "title_raw": title,
        "summary_raw": "Thông tin giao thông mới nhất.",
        "category_id": "thoi-su",
        "published_at": datetime.now(timezone.utc),
    }


def test_matching_news_joins_the_cluster_already_bound_to_google_trend():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.google_trends.insert_one(
        {
            "trend_id": "trend-long-thanh",
            "keyword": "cao tốc Long Thành",
            "keyword_key": "cao tốc long thành",
            "geo": "VN",
            "approx_traffic_value": 50_000,
            "started_at": datetime.now(timezone.utc),
            "active": True,
        }
    )
    db.source_items.insert_many(
        [
            _source(
                "a",
                "vnexpress",
                "Cao tốc Long Thành - Dầu Giây điều tiết giao thông ngày 2/9",
            ),
            _source(
                "b",
                "tuoitre",
                "Điều tiết xe trên cao tốc Long Thành - Dầu Giây sau lễ 2/9",
            ),
        ]
    )
    service = ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    )

    first = service.process_source_item("a")
    second = service.process_source_item("b")

    assert second["cluster_id"] == first["cluster_id"]
    assert "GOOGLE_TREND_MATCH" in second["mapping_evidence"]["reason_codes"]
    cluster = db.story_clusters.find_one({"cluster_id": first["cluster_id"]})
    assert cluster["trend_keywords"] == ["cao tốc Long Thành"]
    assert cluster["google_trends"]["signal_score"] > 0
    assert (
        db.google_trend_matches.count_documents({"cluster_id": first["cluster_id"]})
        == 1
    )
