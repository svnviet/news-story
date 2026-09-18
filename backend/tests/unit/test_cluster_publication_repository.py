from datetime import datetime, timezone

import mongomock
from migrate_cluster_publications import backfill
from repositories import ClusterPublicationRepository


def test_cluster_can_publish_once_per_platform_but_to_multiple_platforms():
    db = mongomock.MongoClient().db
    repository = ClusterPublicationRepository(db)
    repository.ensure_indexes()

    youtube = repository.reserve(
        "cluster-1", "youtube", video_generation_id="video-1", destination_id="channel-1"
    )
    duplicate_youtube = repository.reserve(
        "cluster-1", "youtube", video_generation_id="video-1", destination_id="channel-2"
    )
    tiktok = repository.reserve(
        "cluster-1", "tiktok", video_generation_id="video-1", destination_id="account-1"
    )

    assert youtube is not None
    assert duplicate_youtube is None
    assert tiktok is not None
    assert db.cluster_publications.count_documents({"cluster_id": "cluster-1"}) == 2


def test_a_regenerated_video_can_be_published_even_though_an_earlier_generation_already_was():
    """Regression for cluster 769c6858 (2026-09-18): a video regenerated
    (retry/rebuild) after an earlier generation of the same cluster was
    already published used to be rejected with PublicationAlreadyExists --
    uniqueness must be per video_generation_id, not per cluster_id, since a
    regenerated video is a genuinely different upload."""
    db = mongomock.MongoClient().db
    repository = ClusterPublicationRepository(db)
    repository.ensure_indexes()

    first_generation = repository.reserve(
        "cluster-1", "youtube", video_generation_id="video-1"
    )
    repository.mark_published(first_generation["publication_id"])

    second_generation = repository.reserve(
        "cluster-1", "youtube", video_generation_id="video-2"
    )

    assert first_generation is not None
    assert second_generation is not None
    assert second_generation["publication_id"] != first_generation["publication_id"]
    assert db.cluster_publications.count_documents({"cluster_id": "cluster-1"}) == 2


def test_get_returns_the_most_recently_reserved_publication_for_a_cluster():
    """A cluster can now have more than one publication (one per
    video_generation_id, see the regression test above) -- get() must
    return the latest, not an arbitrary one. created_at is set with an
    explicit gap here rather than relying on two back-to-back reserve()
    calls to land on distinct datetime.now() values, which isn't
    guaranteed within the same clock tick and made this assertion flaky
    when it lived inside the regression test above."""
    db = mongomock.MongoClient().db
    repository = ClusterPublicationRepository(db)
    repository.ensure_indexes()
    older = repository.reserve("cluster-1", "youtube", video_generation_id="video-1")
    repository.mark_published(older["publication_id"])
    db.cluster_publications.update_one(
        {"publication_id": older["publication_id"]},
        {"$set": {"created_at": datetime(2026, 1, 1, tzinfo=timezone.utc)}},
    )
    newer = repository.reserve("cluster-1", "youtube", video_generation_id="video-2")
    db.cluster_publications.update_one(
        {"publication_id": newer["publication_id"]},
        {"$set": {"created_at": datetime(2026, 1, 2, tzinfo=timezone.utc)}},
    )

    assert repository.get("cluster-1", "youtube")["video_generation_id"] == "video-2"


def test_failed_publication_is_retried_in_the_same_mapping():
    db = mongomock.MongoClient().db
    repository = ClusterPublicationRepository(db)
    repository.ensure_indexes()
    first = repository.reserve("cluster-1", "youtube", video_generation_id="video-1")
    repository.mark_failed(first["publication_id"], "temporary failure")

    retry = repository.reserve("cluster-1", "youtube", video_generation_id="video-1")

    assert retry["publication_id"] == first["publication_id"]
    assert retry["status"] == "reserved"
    assert retry["attempts"] == 2
    assert db.cluster_publications.count_documents({}) == 1


def test_backfill_is_dry_run_by_default_and_idempotent_when_applied():
    db = mongomock.MongoClient().db
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": "cluster-1",
            "status": "PUBLISHED",
            "youtube_url": "https://youtube.com/watch?v=abc",
        }
    )

    assert backfill(db) == {"eligible": 1, "created": 0, "existing": 0}
    assert db.cluster_publications.count_documents({}) == 0
    assert backfill(db, apply=True)["created"] == 1
    assert backfill(db, apply=True)["existing"] == 1
    assert db.cluster_publications.count_documents({}) == 1
