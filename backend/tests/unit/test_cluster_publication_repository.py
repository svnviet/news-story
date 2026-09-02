import mongomock
from migrate_cluster_publications import backfill
from repositories import ClusterPublicationRepository


def test_cluster_can_publish_once_per_platform_but_to_multiple_platforms():
    db = mongomock.MongoClient().db
    repository = ClusterPublicationRepository(db)
    repository.ensure_indexes()

    youtube = repository.reserve("cluster-1", "youtube", destination_id="channel-1")
    duplicate_youtube = repository.reserve(
        "cluster-1", "youtube", destination_id="channel-2"
    )
    tiktok = repository.reserve("cluster-1", "tiktok", destination_id="account-1")

    assert youtube is not None
    assert duplicate_youtube is None
    assert tiktok is not None
    assert db.cluster_publications.count_documents({"cluster_id": "cluster-1"}) == 2


def test_failed_publication_is_retried_in_the_same_mapping():
    db = mongomock.MongoClient().db
    repository = ClusterPublicationRepository(db)
    repository.ensure_indexes()
    first = repository.reserve("cluster-1", "youtube")
    repository.mark_failed(first["publication_id"], "temporary failure")

    retry = repository.reserve("cluster-1", "youtube")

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
