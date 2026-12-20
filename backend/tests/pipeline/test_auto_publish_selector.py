"""Proves each exclusion rule in pipeline/auto_publish/selector.py
individually: a cluster that already has a video job (any status --
in-flight, ready, published, or even failed) is never picked again, and a
cluster that doesn't clear the article/image bar is skipped too."""

from datetime import datetime, timedelta, timezone

import mongomock
from pipeline.auto_publish.selector import find_eligible_cluster
from repositories import ensure_indexes


def _cluster(
    db,
    cluster_id,
    *,
    article_count=5,
    status="developing",
    review_required=False,
    trend_score=1.0,
    last_activity_at=None,
    category_id=None,
    title=None,
    keywords=(),
):
    db.story_clusters.insert_one(
        {
            "cluster_id": cluster_id,
            "status": status,
            "article_count": article_count,
            "clustering": {"review_required": review_required},
            "trend": {"score": trend_score},
            "last_activity_at": last_activity_at,
            "category_id": category_id,
            "canonical_title": title,
            "keywords": list(keywords),
        }
    )


def _images(db, cluster_id, count, *, rejected=0):
    for i in range(count):
        db.cluster_images.insert_one(
            {
                "cluster_id": cluster_id,
                "content_hash": f"{cluster_id}-{i}",
                "usage_status": "candidate",
            }
        )
    for i in range(rejected):
        db.cluster_images.insert_one(
            {
                "cluster_id": cluster_id,
                "content_hash": f"{cluster_id}-rej-{i}",
                "usage_status": "rejected",
            }
        )


def _db():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    return db


def test_skips_cluster_that_already_has_any_video_job():
    db = _db()
    _cluster(db, "already-published")
    _images(db, "already-published", 5)
    db.cluster_video_jobs.insert_one(
        {"cluster_id": "already-published", "status": "PUBLISHED"}
    )

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked is None


def test_skips_cluster_already_reserved_for_the_target_platform():
    db = _db()
    _cluster(db, "reserved-for-youtube")
    _images(db, "reserved-for-youtube", 5)
    db.cluster_publications.insert_one(
        {
            "publication_id": "publication-1",
            "cluster_id": "reserved-for-youtube",
            "platform": "youtube",
            "status": "reserved",
        }
    )

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set(), platform="youtube"
    )

    assert picked is None


def test_publication_on_another_platform_does_not_block_selection():
    db = _db()
    _cluster(db, "published-on-tiktok")
    _images(db, "published-on-tiktok", 5)
    db.cluster_publications.insert_one(
        {
            "publication_id": "publication-1",
            "cluster_id": "published-on-tiktok",
            "platform": "tiktok",
            "status": "published",
        }
    )

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set(), platform="youtube"
    )

    assert picked == "published-on-tiktok"


def test_skips_cluster_with_a_failed_video_job_too():
    """A previously-failed attempt still counts as "already handled" -- the
    worker doesn't auto-retry a cluster a human hasn't looked at."""
    db = _db()
    _cluster(db, "failed-once")
    _images(db, "failed-once", 5)
    db.cluster_video_jobs.insert_one(
        {"cluster_id": "failed-once", "status": "VIDEO_FAILED"}
    )

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked is None


def test_skips_cluster_below_min_articles():
    db = _db()
    _cluster(db, "too-few-articles", article_count=2)
    _images(db, "too-few-articles", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked is None


def test_skips_cluster_below_min_images():
    db = _db()
    _cluster(db, "too-few-images")
    _images(db, "too-few-images", 2)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked is None


def test_rejected_images_do_not_count_toward_the_image_bar():
    db = _db()
    _cluster(db, "mostly-rejected")
    _images(db, "mostly-rejected", 1, rejected=5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked is None


def test_skips_cluster_flagged_review_required():
    db = _db()
    _cluster(db, "needs-review", review_required=True)
    _images(db, "needs-review", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked is None


def test_skips_closed_and_merged_clusters():
    db = _db()
    _cluster(db, "closed-one", status="closed")
    _images(db, "closed-one", 5)
    _cluster(db, "merged-one", status="merged")
    _images(db, "merged-one", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked is None


def test_respects_explicit_exclusion_set():
    db = _db()
    _cluster(db, "excluded-by-caller")
    _images(db, "excluded-by-caller", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids={"excluded-by-caller"}
    )

    assert picked is None


def test_picks_the_eligible_cluster_and_ignores_ineligible_ones():
    db = _db()
    _cluster(db, "ineligible-few-articles", article_count=1)
    _images(db, "ineligible-few-articles", 5)
    _cluster(db, "ineligible-has-video")
    _images(db, "ineligible-has-video", 5)
    db.cluster_video_jobs.insert_one(
        {"cluster_id": "ineligible-has-video", "status": "PUBLISHED"}
    )
    _cluster(db, "eligible-one", trend_score=2.0)
    _images(db, "eligible-one", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked == "eligible-one"


def test_picks_highest_trend_score_among_multiple_eligible_clusters():
    db = _db()
    _cluster(db, "low-trend", trend_score=1.0)
    _images(db, "low-trend", 5)
    _cluster(db, "high-trend", trend_score=9.0)
    _images(db, "high-trend", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked == "high-trend"


def test_since_none_does_not_filter_by_time():
    """Backward compatible: omitting `since` (as every test above does)
    must keep matching a cluster whose last_activity_at is unset/None."""
    db = _db()
    _cluster(db, "no-timestamp", last_activity_at=None)
    _images(db, "no-timestamp", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked == "no-timestamp"


def test_since_excludes_a_cluster_last_active_before_the_cutoff():
    db = _db()
    cutoff = datetime(2026, 8, 26, tzinfo=timezone.utc)
    _cluster(db, "stale", last_activity_at=cutoff - timedelta(minutes=1))
    _images(db, "stale", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set(), since=cutoff
    )

    assert picked is None


def test_since_includes_a_cluster_active_on_or_after_the_cutoff():
    db = _db()
    cutoff = datetime(2026, 8, 26, tzinfo=timezone.utc)
    _cluster(db, "fresh", last_activity_at=cutoff)
    _images(db, "fresh", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set(), since=cutoff
    )

    assert picked == "fresh"


def test_category_id_restricts_selection_to_that_category():
    db = _db()
    _cluster(db, "thoi-su-one", category_id="thoi-su", trend_score=9.0)
    _images(db, "thoi-su-one", 5)
    _cluster(db, "giai-tri-one", category_id="giai-tri", trend_score=1.0)
    _images(db, "giai-tri-one", 5)

    picked = find_eligible_cluster(
        db,
        min_articles=4,
        min_images=4,
        excluded_cluster_ids=set(),
        category_id="giai-tri",
    )

    # Ignores the much-higher-trend thoi-su cluster -- category_id scopes
    # the search before trend score ever gets a say.
    assert picked == "giai-tri-one"


def test_category_id_none_matches_any_category():
    db = _db()
    _cluster(db, "uncategorized", category_id=None)
    _images(db, "uncategorized", 5)

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set()
    )

    assert picked == "uncategorized"


def test_cluster_category_restricts_to_clusters_filed_under_it():
    db = _db()
    for cid, score in (("hot-news", 9.0), ("policy-a", 1.0), ("policy-b", 2.0)):
        _cluster(db, cid, trend_score=score)
        _images(db, cid, 5)
    for cid in ("policy-a", "policy-b"):
        db.cluster_category_map.insert_one({"cluster_id": cid, "category_id": "chinh-sach"})

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set(), cluster_category_id="chinh-sach"
    )
    assert picked == "policy-b"  # best trend score among the filed clusters, not hot-news

    again = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids={"policy-b"}, cluster_category_id="chinh-sach"
    )
    assert again == "policy-a"


def test_cluster_category_ranks_gov_documents_above_higher_trend_clusters():
    db = _db()
    _cluster(db, "trending-rss", trend_score=90.0)
    _images(db, "trending-rss", 5)
    # A gov-document cluster has trend score 0 and no images of its own.
    _cluster(db, "gov-doc", trend_score=0.0)
    db.story_clusters.update_one({"cluster_id": "gov-doc"}, {"$set": {"origin": "gov"}})
    for cid in ("trending-rss", "gov-doc"):
        db.cluster_category_map.insert_one({"cluster_id": cid, "category_id": "chinh-sach"})

    picked = find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set(), cluster_category_id="chinh-sach"
    )
    assert picked == "gov-doc"

    # Without a cluster category, trend still decides.
    db.cluster_category_map.delete_many({})
    assert find_eligible_cluster(db, min_articles=4, min_images=4, excluded_cluster_ids=set()) == "trending-rss"

    # The gov cluster used up, the trending cluster is still reachable.
    for cid in ("trending-rss", "gov-doc"):
        db.cluster_category_map.insert_one({"cluster_id": cid, "category_id": "chinh-sach"})
    assert find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids={"gov-doc"}, cluster_category_id="chinh-sach"
    ) == "trending-rss"


def test_cluster_category_with_nothing_filed_picks_nothing():
    db = _db()
    _cluster(db, "hot-news")
    _images(db, "hot-news", 5)
    assert find_eligible_cluster(
        db, min_articles=4, min_images=4, excluded_cluster_ids=set(), cluster_category_id="chinh-sach"
    ) is None


def test_group_cluster_counts_images_of_its_member_clusters():
    db = _db()
    _cluster(db, "member-a", article_count=2)
    _cluster(db, "member-b", article_count=2)
    _images(db, "member-a", 3)
    _images(db, "member-b", 3)
    db.story_clusters.insert_one(
        {"cluster_id": "group-1", "status": "developing", "article_count": 4, "is_group": True,
         "member_cluster_ids": ["member-a", "member-b"], "clustering": {"review_required": False},
         "trend": {"score": 1.0}, "last_activity_at": None}
    )
    db.story_clusters.update_many({"cluster_id": {"$in": ["member-a", "member-b"]}}, {"$set": {"folded_into_group_id": "group-1"}})
    assert find_eligible_cluster(db, min_articles=4, min_images=4, excluded_cluster_ids=set()) == "group-1"


def _published(db, cluster_id, days_ago=1):
    db.cluster_publications.insert_one(
        {
            "cluster_id": cluster_id,
            "platform": "youtube",
            "status": "published",
            "created_at": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days_ago),
        }
    )


def test_skips_cluster_on_the_same_story_as_a_recent_video():
    db = _db()
    _cluster(db, "done", title="Bộ Y tế làm rõ đề xuất hiến mô, tạng ở trẻ dưới 18 tuổi", keywords=["Mô Tạng", "Dưới 18"])
    _published(db, "done")
    _cluster(db, "again", title="Bộ Y tế lên tiếng về hiến mô, bộ phận cơ thể người dưới 18 tuổi", keywords=["Hiến", "Mô"])
    _images(db, "again", 5)
    _cluster(db, "other", trend_score=0.1, title="Bão Dolphin mạnh lên rất nhanh", keywords=["Bão"])
    _images(db, "other", 5)

    picked = find_eligible_cluster(db, min_articles=4, min_images=4, excluded_cluster_ids=set())

    assert picked == "other"


def test_same_story_check_ignores_videos_older_than_a_week():
    db = _db()
    _cluster(db, "done", title="Bộ Y tế làm rõ đề xuất hiến mô, tạng ở trẻ dưới 18 tuổi")
    _published(db, "done", days_ago=10)
    _cluster(db, "again", title="Bộ Y tế lên tiếng về hiến mô, bộ phận cơ thể người dưới 18 tuổi")
    _images(db, "again", 5)

    assert find_eligible_cluster(db, min_articles=4, min_images=4, excluded_cluster_ids=set()) == "again"


def test_gov_cluster_needs_no_images_because_the_document_is_the_root():
    db = _db()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    _cluster(db, "plain", article_count=3, last_activity_at=now)
    _cluster(db, "gov-1", article_count=1, last_activity_at=now)
    db.story_clusters.update_one({"cluster_id": "gov-1"}, {"$set": {"origin": "gov", "is_group": True}})
    # no images anywhere: the plain cluster is skipped, the gov-rooted one is eligible
    assert find_eligible_cluster(db, min_articles=1, min_images=1, excluded_cluster_ids=set()) == "gov-1"


def test_skips_cluster_without_a_usable_fact_core():
    db = _db()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    _cluster(db, "roundup", article_count=8, last_activity_at=now)
    _cluster(db, "story", article_count=8, last_activity_at=now, trend_score=0.5)
    _images(db, "roundup", 6)
    _images(db, "story", 6)
    db.story_clusters.update_one({"cluster_id": "roundup"}, {"$set": {"clustering.fact_core_ok": False}})
    assert find_eligible_cluster(db, min_articles=4, min_images=4, excluded_cluster_ids=set()) == "story"


def test_skips_a_gov_cluster_flagged_not_video_ready():
    db = _db()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    _cluster(db, "gov-thin", article_count=6, last_activity_at=now)
    _cluster(db, "gov-full", article_count=6, last_activity_at=now)
    db.story_clusters.update_one({"cluster_id": "gov-thin"}, {"$set": {"origin": "gov", "video_ready": False}})
    db.story_clusters.update_one({"cluster_id": "gov-full"}, {"$set": {"origin": "gov", "video_ready": True}})
    assert find_eligible_cluster(db, min_articles=1, min_images=1, excluded_cluster_ids=set()) == "gov-full"
    db.story_clusters.update_one({"cluster_id": "gov-full"}, {"$set": {"video_ready": False}})
    assert find_eligible_cluster(db, min_articles=1, min_images=1, excluded_cluster_ids=set()) is None
