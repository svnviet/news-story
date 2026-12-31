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
    copied = ("Đơn vị quản lý cho biết sẽ phân luồng từ xa và đóng tạm một số lối vào khi lượng xe tăng đột biến. "
              "Tài xế được khuyến cáo chủ động chọn lộ trình khác trong khung giờ cao điểm của ngày nghỉ lễ.")
    db.source_items.update_many({}, {"$set": {"summary_raw": copied}})
    service = ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    )

    first = service.process_source_item("a")
    second = service.process_source_item("b")

    # The two articles carry the same sentences -- the trend tie is incidental here, not
    # what caused the merge. See test_trend_match_alone_never_merges_
    # organically_dissimilar_articles below for the case that used to be
    # a false-positive merge.
    assert second["cluster_id"] == first["cluster_id"]
    cluster = db.story_clusters.find_one({"cluster_id": first["cluster_id"]})
    assert cluster["trend_keywords"] == ["cao tốc Long Thành"]
    assert cluster["google_trends"]["signal_score"] > 0
    first_item = db.source_items.find_one({"_id": "a"})
    assert first_item["trend_keywords"] == ["cao tốc Long Thành"]
    assert "cao tốc Long Thành" in first_item["keywords"]
    assert (
        db.google_trend_matches.count_documents({"cluster_id": first["cluster_id"]})
        == 1
    )


def test_trend_match_alone_never_merges_organically_dissimilar_articles():
    """Regression: a shared trending keyword ("tiết kiệm") used to blend
    30% into the merge score (settings.config.GOOGLE_TRENDS_WEIGHT), which
    could push two only-loosely-related articles over the merge bar just
    because both matched the same trend -- e.g. "tiết kiệm" legitimately
    ties to lãi suất ngân hàng, mua vàng, and trả nợ mua nhà clusters alike,
    none of which are the same event. Clustering must now be organic-
    similarity-only; Google Trends still records/boosts ranking regardless."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.google_trends.insert_one(
        {
            "trend_id": "trend-tiet-kiem",
            "keyword": "tiết kiệm",
            "keyword_key": "tiết kiệm",
            "geo": "VN",
            "approx_traffic_value": 50_000,
            "started_at": datetime.now(timezone.utc),
            "active": True,
        }
    )
    db.source_items.insert_many(
        [
            _source("a", "vnexpress", "Lãi suất tiết kiệm ngân hàng tăng mạnh dịp cuối năm"),
            _source("b", "tuoitre", "Mẹo tiết kiệm điện nước cho gia đình trẻ mùa hè"),
        ]
    )
    service = ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    )

    first = service.process_source_item("a")
    second = service.process_source_item("b")

    # Same trending keyword, unrelated events -- must land in separate
    # clusters despite both being tagged with the "tiết kiệm" trend.
    assert second["cluster_id"] != first["cluster_id"]
    first_cluster = db.story_clusters.find_one({"cluster_id": first["cluster_id"]})
    second_cluster = db.story_clusters.find_one({"cluster_id": second["cluster_id"]})
    assert first_cluster["trend_keywords"] == ["tiết kiệm"]
    assert second_cluster["trend_keywords"] == ["tiết kiệm"]


def test_backfill_from_news_items_links_an_already_clustered_article():
    """Regression: a trend's own news_items (title+url from Google's RSS)
    are frequently articles already scraped/clustered *before* the trend
    existed -- best_trend()/record() only ever run from process_source_item,
    which short-circuits once an item has an active membership, so without
    an explicit reverse-match those articles would never get linked."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.source_items.insert_one(_source("a", "vnexpress", "Bão số 5 đổ bộ miền Trung"))
    service = ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    )
    result = service.process_source_item("a")
    trend = {
        "trend_id": "trend-bao-so-5",
        "keyword": "Bão số 5",
        "geo": "VN",
        "approx_traffic_value": 20_000,
        "active": True,
        "news_items": [
            {"title": "Bão số 5 đổ bộ miền Trung", "url": "https://example.test/a"},
            {"title": "Không khớp bài nào", "url": "https://example.test/missing"},
        ],
    }

    linked = service.google_trends.backfill_from_news_items(
        trend,
        SourceItemRepository(db),
        MembershipRepository(db),
        ClusterRepository(db),
    )

    assert linked == 1
    match = db.google_trend_matches.find_one(
        {"trend_id": "trend-bao-so-5", "cluster_id": result["cluster_id"]}
    )
    assert match is not None
    assert match["match_score"] == 1.0
    item = db.source_items.find_one({"_id": "a"})
    assert item["trend_keywords"] == ["Bão số 5"]
    assert "Bão số 5" in item["keywords"]


def test_backfill_from_news_items_is_a_noop_when_nothing_matches():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    service = ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    )
    trend = {
        "trend_id": "trend-none",
        "keyword": "Không tồn tại",
        "geo": "VN",
        "active": True,
        "news_items": [{"title": "X", "url": "https://example.test/nowhere"}],
    }

    linked = service.google_trends.backfill_from_news_items(
        trend,
        SourceItemRepository(db),
        MembershipRepository(db),
        ClusterRepository(db),
    )

    assert linked == 0
    assert db.google_trend_matches.count_documents({}) == 0
