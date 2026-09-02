from datetime import datetime, timezone

import mongomock
from clients.dto.google_trends import GoogleTrendItem
from clients.google_trends_client import GoogleTrendsClient
from repositories.google_trend_match_repository import GoogleTrendMatchRepository
from repositories.google_trend_repository import GoogleTrendRepository
from services.google_trends_service import GoogleTrendsService

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0">
  <channel><item>
    <title>giao vien</title>
    <ht:approx_traffic>10K+</ht:approx_traffic>
    <pubDate>Tue, 1 Sep 2026 21:30:00 -0700</pubDate>
    <ht:picture>https://images.example/trend.jpg</ht:picture>
    <ht:news_item>
      <ht:news_item_title>News title</ht:news_item_title>
      <ht:news_item_url>https://news.example/article</ht:news_item_url>
      <ht:news_item_source>Example News</ht:news_item_source>
    </ht:news_item>
  </item></channel>
</rss>"""


def test_google_trends_client_parses_keyword_traffic_and_related_news():
    trends = GoogleTrendsClient.parse_feed(RSS, geo="vn")

    assert len(trends) == 1
    assert trends[0].geo == "VN"
    assert trends[0].keyword == "giao vien"
    assert trends[0].approx_traffic_value == 10_000
    assert trends[0].news_items[0].url == "https://news.example/article"


def test_google_trends_sync_upserts_and_marks_missing_keywords_inactive():
    db = mongomock.MongoClient().db
    repository = GoogleTrendRepository(db)
    repository.ensure_indexes()
    observed = datetime(2026, 9, 2, tzinfo=timezone.utc)
    first = GoogleTrendItem(
        keyword="Giáo viên",
        geo="VN",
        approx_traffic="10K+",
        approx_traffic_value=10_000,
        started_at=observed,
    )
    second = GoogleTrendItem(
        keyword="Thủy điện",
        geo="VN",
        approx_traffic="1K+",
        approx_traffic_value=1_000,
        started_at=observed,
    )

    repository.sync([first, second], geo="VN", observed_at=observed)
    repository.sync([first], geo="VN", observed_at=observed)

    active = repository.list(geo="VN", active=True)
    inactive = repository.list(geo="VN", active=False)
    assert [item["keyword"] for item in active] == ["Giáo viên"]
    assert [item["keyword"] for item in inactive] == ["Thủy điện"]
    assert db.google_trends.count_documents({}) == 2


def test_google_trends_service_keeps_http_and_storage_boundaries_separate():
    db = mongomock.MongoClient().db
    repository = GoogleTrendRepository(db)

    class FakeClient:
        def fetch_trending(self, geo):
            return GoogleTrendsClient.parse_feed(RSS, geo=geo)

    service = GoogleTrendsService(FakeClient(), repository)
    result = service.sync()

    assert result["geo"] == "VN"
    assert result["count"] == 1
    assert service.list()[0]["approx_traffic_value"] == 10_000


def test_google_trends_service_sync_backfills_matches_for_already_clustered_articles():
    """Regression: sync() must reverse-match each synced trend's news_items
    against articles this side already scraped/clustered before the trend
    existed -- otherwise those articles never get linked (best_trend()/
    record() only ever run for a *new* incoming article, see
    ClusterService.process_source_item)."""
    from pipeline.clustering.cluster_service import ClusterService
    from repositories import ClusterRepository, MembershipRepository, SourceItemRepository, ensure_indexes

    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.source_items.insert_one(
        {
            "_id": "a",
            "source_item_key": "a",
            "source_id": "vnexpress",
            "canonical_url": "https://news.example/article",
            "title_raw": "News title",
            "summary_raw": "Nội dung.",
            "category_id": "thoi-su",
            "published_at": datetime.now(timezone.utc),
        }
    )
    sources, clusters, memberships = SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    cluster_service = ClusterService(sources, clusters, memberships)
    clustered = cluster_service.process_source_item("a")

    class FakeClient:
        def fetch_trending(self, geo):
            return GoogleTrendsClient.parse_feed(RSS, geo=geo)

    service = GoogleTrendsService(
        FakeClient(),
        GoogleTrendRepository(db),
        matcher=cluster_service.google_trends,
        sources=sources,
        memberships=memberships,
        clusters=clusters,
    )

    result = service.sync()

    assert result["backfilled"] == 1
    match = db.google_trend_matches.find_one({"cluster_id": clustered["cluster_id"]})
    assert match is not None
    assert match["match_score"] == 1.0


def test_google_trend_cluster_mapping_is_many_to_many():
    db = mongomock.MongoClient().db
    repository = GoogleTrendMatchRepository(db)
    repository.ensure_indexes()
    trend = {
        "trend_id": "trend-1",
        "keyword": "giáo viên",
        "geo": "VN",
        "active": True,
        "approx_traffic_value": 10_000,
        "started_at": datetime.now(timezone.utc),
    }

    repository.upsert(
        trend=trend,
        cluster_id="cluster-a",
        source_item_id="news-a",
        match_score=0.9,
        matched_terms=["giáo viên"],
    )
    repository.upsert(
        trend=trend,
        cluster_id="cluster-b",
        source_item_id="news-b",
        match_score=0.8,
        matched_terms=["giáo viên"],
    )
    repository.upsert(
        trend={**trend, "trend_id": "trend-2", "keyword": "lương giáo viên"},
        cluster_id="cluster-a",
        source_item_id="news-c",
        match_score=0.85,
        matched_terms=["lương", "giáo viên"],
    )

    assert set(repository.cluster_ids_for_trend("trend-1")) == {
        "cluster-a",
        "cluster-b",
    }
    assert set(repository.keywords_for_cluster("cluster-a")) == {
        "giáo viên",
        "lương giáo viên",
    }
