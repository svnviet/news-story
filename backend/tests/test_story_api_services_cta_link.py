"""get_landing_url/build_youtube_cta_link -- see docs/youtube-shorts-cta-link.md."""

from datetime import datetime, timezone
from unittest.mock import Mock

import mongomock
from repositories import ensure_indexes
from services.story_api_services import StoryApiServices


def _pipeline(**service_overrides):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    news_collection_client = Mock()
    news_collection_client.landing_url.side_effect = (
        lambda key, slug=None: f"https://tin360.test/news/{slug or key}"
    )
    shortlink_service = Mock()
    pipeline = StoryApiServices(
        db,
        news_collection_client=service_overrides.pop(
            "news_collection_client", news_collection_client
        ),
        shortlink_service=service_overrides.pop("shortlink_service", shortlink_service),
    )
    return pipeline, db


def _seed_membership(db, cluster_id, source_item_key, published_at):
    db.source_items.insert_one(
        {
            "_id": source_item_key,
            "source_item_key": source_item_key,
            "published_at": published_at,
        }
    )
    db.cluster_memberships.insert_one(
        {"cluster_id": cluster_id, "source_item_id": source_item_key, "active": True}
    )


def test_get_landing_url_returns_none_without_dated_membership():
    pipeline, db = _pipeline()

    assert pipeline.get_landing_url("cluster-1") is None


def test_get_landing_url_picks_newest_dated_member():
    pipeline, db = _pipeline()
    _seed_membership(
        db, "cluster-1", "older", datetime(2026, 1, 1, tzinfo=timezone.utc)
    )
    _seed_membership(
        db, "cluster-1", "newer", datetime(2026, 6, 1, tzinfo=timezone.utc)
    )

    landing_url, source_item_key = pipeline.get_landing_url("cluster-1")

    assert source_item_key == "newer"
    assert landing_url == "https://tin360.test/news/newer"


def test_build_youtube_cta_link_is_none_without_landing_page():
    pipeline, db = _pipeline()

    assert pipeline.build_youtube_cta_link("cluster-1") is None


def test_build_youtube_cta_link_shortens_tagged_landing_url():
    shortlink_service = Mock()
    shortlink_service.get_or_create.return_value = "https://lnkfl.sbs/abc123"
    pipeline, db = _pipeline(shortlink_service=shortlink_service)
    _seed_membership(
        db, "cluster-1", "item-1", datetime(2026, 1, 1, tzinfo=timezone.utc)
    )

    cta_link = pipeline.build_youtube_cta_link("cluster-1")

    assert cta_link == "https://lnkfl.sbs/abc123"
    long_url = shortlink_service.get_or_create.call_args.args[1]
    assert long_url.startswith("https://tin360.test/news/item-1?")
    assert "utm_source=youtube" in long_url
    assert "utm_medium=shorts" in long_url
    assert "utm_content=item-1" in long_url


def test_build_youtube_cta_link_falls_back_to_long_url_when_shortlink_service_fails():
    shortlink_service = Mock()
    shortlink_service.get_or_create.side_effect = RuntimeError(
        "LinkFlow error RATE_LIMITED: too many requests"
    )
    pipeline, db = _pipeline(shortlink_service=shortlink_service)
    _seed_membership(
        db, "cluster-1", "item-1", datetime(2026, 1, 1, tzinfo=timezone.utc)
    )

    cta_link = pipeline.build_youtube_cta_link("cluster-1")

    assert cta_link.startswith("https://tin360.test/news/item-1?")
