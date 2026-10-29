from datetime import datetime, timedelta, timezone

import mongomock

from services.system_stats_service import SystemStatsService


def test_snapshot_counts_clusters_by_status_and_group_state():
    db = mongomock.MongoClient().db
    db.story_clusters.insert_many(
        [
            {"cluster_id": "a", "status": "developing"},
            {"cluster_id": "b", "status": "developing"},
            {"cluster_id": "c", "status": "active"},
            {"cluster_id": "group_1", "status": "developing", "is_group": True},
            {"cluster_id": "d", "status": "developing", "folded_into_group_id": "group_1"},
        ]
    )

    snapshot = SystemStatsService(db).snapshot()

    assert snapshot["clusters"]["total"] == 5
    assert snapshot["clusters"]["by_status"] == {"developing": 4, "active": 1}
    assert snapshot["clusters"]["materialized_groups"] == 1
    assert snapshot["clusters"]["folded_into_group"] == 1


def test_snapshot_counts_cluster_groups_by_status():
    db = mongomock.MongoClient().db
    db.cluster_groups.insert_many(
        [
            {"group_id": "g1", "status": "proposed"},
            {"group_id": "g2", "status": "materialized"},
            {"group_id": "g3", "status": "materialized"},
            {"group_id": "g4", "status": "rejected"},
        ]
    )

    snapshot = SystemStatsService(db).snapshot()

    assert snapshot["cluster_groups"]["by_status"] == {
        "proposed": 1,
        "materialized": 2,
        "rejected": 1,
    }


def test_snapshot_counts_video_jobs_by_status():
    db = mongomock.MongoClient().db
    db.cluster_video_jobs.insert_many(
        [
            {"cluster_id": "a", "status": "VIDEO_READY"},
            {"cluster_id": "b", "status": "GENERATING"},
            {"cluster_id": "c", "status": "VIDEO_FAILED"},
        ]
    )

    snapshot = SystemStatsService(db).snapshot()

    assert snapshot["video_jobs"]["total"] == 3
    assert snapshot["video_jobs"]["by_status"] == {
        "VIDEO_READY": 1,
        "GENERATING": 1,
        "VIDEO_FAILED": 1,
    }


def test_snapshot_counts_publications_published_today_only():
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    db.cluster_publications.insert_many(
        [
            {"publication_id": "p1", "status": "published", "published_at": now},
            {
                "publication_id": "p2",
                "status": "published",
                "published_at": now - timedelta(days=2),
            },
            {"publication_id": "p3", "status": "failed"},
        ]
    )

    snapshot = SystemStatsService(db).snapshot()

    assert snapshot["publications"]["by_status"] == {"published": 2, "failed": 1}
    assert snapshot["publications"]["published_today"] == 1


def test_snapshot_counts_enabled_schedules_and_todays_slots_only():
    db = mongomock.MongoClient().db
    db.auto_publish_schedules.insert_many(
        [
            {"schedule_id": "s1", "enabled": True},
            {"schedule_id": "s2", "enabled": False},
        ]
    )
    today = datetime.now(timezone(timedelta(hours=7))).strftime("%Y-%m-%d")
    yesterday = (
        datetime.now(timezone(timedelta(hours=7))) - timedelta(days=1)
    ).strftime("%Y-%m-%d")
    db.auto_publish_slots.insert_many(
        [
            {"slot_id": "sl1", "date": today, "status": "published"},
            {"slot_id": "sl2", "date": today, "status": "generating"},
            {"slot_id": "sl3", "date": yesterday, "status": "published"},
        ]
    )

    snapshot = SystemStatsService(db).snapshot()

    assert snapshot["auto_publish"]["schedules_total"] == 2
    assert snapshot["auto_publish"]["schedules_enabled"] == 1
    assert snapshot["auto_publish"]["slots_today_by_status"] == {
        "published": 1,
        "generating": 1,
    }


def test_snapshot_counts_job_queue_statuses():
    db = mongomock.MongoClient().db
    db.cluster_jobs.insert_many(
        [
            {"status": "pending"},
            {"status": "pending"},
            {"status": "failed"},
        ]
    )
    db.script_jobs.insert_one({"status": "completed"})

    snapshot = SystemStatsService(db).snapshot()

    assert snapshot["job_queues"]["cluster_jobs"] == {"pending": 2, "failed": 1}
    assert snapshot["job_queues"]["script_jobs"] == {"completed": 1}
    assert snapshot["job_queues"]["context_jobs"] == {}
