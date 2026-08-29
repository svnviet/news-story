"""Tests for pipeline/auto_publish/worker.py: the full slot lifecycle
driven by repeated run() ticks, and the atomic claim() guard that keeps
concurrent ticks (or ThreadPoolExecutor workers within one tick) from
double-submitting the same slot to vimo-ai/YouTube. One global schedule,
not per-category -- YouTube doesn't need topical consistency within a
channel, so auto_publish_configs is a singleton, not one doc per category."""

from datetime import datetime, timezone

import mongomock

from pipeline.auto_publish.worker import AutoPublishWorker
from repositories import AutoPublishConfigRepository, AutoPublishSlotRepository, ensure_indexes
from services.story_api_services import StoryApiServices


def _seed_eligible_cluster(db):
    now = datetime.now(timezone.utc)
    db.source_items.insert_one({"_id": "a", "source_id": "vnexpress", "title_raw": "Hà Nội tạm đóng tuyến đường X"})
    db.story_clusters.insert_one(
        {
            "cluster_id": "cluster-1",
            "canonical_title": "Hà Nội tạm đóng tuyến đường X",
            "representative_item_id": "a",
            "category_id": "thoi-su",
            "status": "developing",
            "article_count": 4,
            "first_published_at": now,
            "last_activity_at": now,
            "trend": {"score": 1.0},
        }
    )
    for i in range(4):
        db.cluster_images.insert_one({"cluster_id": "cluster-1", "content_hash": f"h{i}", "usage_status": "candidate"})
    db.fact_sheets.insert_one(
        {
            "cluster_id": "cluster-1",
            "revision": 1,
            "status": "draft",
            "event": {"title": "Hà Nội tạm đóng tuyến đường X", "category_id": "thoi-su"},
            "confirmed_facts": [
                {
                    "fact_id": "fact_001",
                    "sentence": "Tuyến đường X sẽ tạm đóng trong ba ngày.",
                    "citation_source_item_ids": ["a"],
                    "independent_source_count": 2,
                }
            ],
            "single_source_facts": [],
            "conflicting_facts": [],
            "unknowns": [],
            "timeline": [],
            "source_summary": [{"source_item_id": "a", "source_id": "vnexpress"}],
        }
    )


def _enable_publisher(db, slot_time="00:00"):
    AutoPublishConfigRepository(db).upsert(
        {"enabled": True, "videos_per_day": 1, "upload_times": [slot_time], "min_articles": 4, "min_images": 4}
    )


def _build_worker(db, monkeypatch, *, video_status="COMPLETED"):
    pipeline = StoryApiServices(db)
    monkeypatch.setattr(
        pipeline.vimo_client,
        "create_video_project",
        lambda request, *, idempotency_key: {"video_project_id": "vimo-project-1"},
    )
    monkeypatch.setattr(
        pipeline.vimo_client, "get_video_project", lambda project_id: {"status": video_status, "script_approved": True}
    )
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_video_project_output",
        lambda project_id: {"videoUri": "/tmp/v.mp4", "contentHash": "abc", "fileSize": 10, "durationMs": 15000},
    )
    monkeypatch.setattr(
        pipeline.youtube_client, "publish", lambda *args, **kwargs: "yb-job-1"
    )
    monkeypatch.setattr(pipeline.youtube_client, "nudge_status_check", lambda job_id: None)
    monkeypatch.setattr(
        pipeline.youtube_client,
        "get_publication_job",
        lambda job_id: {"status": "PUBLISHED", "published_video": {"youtube_url": "https://youtu.be/xyz"}},
    )
    return AutoPublishWorker(pipeline, db, max_concurrency=4), pipeline


def test_full_lifecycle_across_ticks(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)

    first = worker.run()
    assert first["generation_started"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "generating"
    assert slot["cluster_id"] == "cluster-1"
    assert pipeline.video_jobs.get("cluster-1")["status"] == "GENERATING"

    second = worker.run()  # vimo project reports COMPLETED -- generating -> ready
    assert second["published"] == 0
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "ready"
    assert pipeline.video_jobs.get("cluster-1")["status"] == "VIDEO_READY"

    third = worker.run()  # past slot time (00:00) -- ready -> uploading
    assert third["uploads_started"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "uploading"
    assert pipeline.video_jobs.get("cluster-1")["status"] == "UPLOADING"

    fourth = worker.run()  # yb-integration reports PUBLISHED
    assert fourth["published"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "published"
    assert slot["youtube_url"] == "https://youtu.be/xyz"
    assert pipeline.video_jobs.get("cluster-1")["status"] == "PUBLISHED"


def test_disabled_publisher_does_nothing(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    # No _enable_publisher() call -- config defaults to enabled=False.
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters == {"slots_ensured": 0, "generation_started": 0, "uploads_started": 0, "published": 0, "errors": 0}
    assert db.auto_publish_slots.count_documents({}) == 0


def test_run_is_idempotent_when_ticked_twice_without_state_change(monkeypatch):
    """A second run() while still "generating" must not submit a second
    vimo-ai project for the same slot."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch, video_status="VIDEO_RENDERING")

    calls = []
    real_create = pipeline.vimo_client.create_video_project
    monkeypatch.setattr(
        pipeline.vimo_client,
        "create_video_project",
        lambda request, *, idempotency_key: (calls.append(idempotency_key), real_create(request, idempotency_key=idempotency_key))[1],
    )

    worker.run()
    worker.run()  # still "generating" (video_status is a non-terminal, non-COMPLETED status)

    assert len(calls) == 1
    assert db.auto_publish_slots.find_one({})["status"] == "generating"


def test_claim_only_lets_one_caller_transition_a_slot():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    slots = AutoPublishSlotRepository(db)
    slot = slots.ensure_slot("2026-01-01", "08:00")

    first = slots.claim(slot["_id"], from_status="pending_selection", to_status="selecting")
    second = slots.claim(slot["_id"], from_status="pending_selection", to_status="selecting")

    assert first is not None
    assert first["status"] == "selecting"
    assert second is None
    assert db.auto_publish_slots.find_one({"_id": slot["_id"]})["status"] == "selecting"


def test_no_eligible_cluster_leaves_slot_pending_for_retry(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _enable_publisher(db)  # no cluster seeded at all
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters["generation_started"] == 0
    assert db.auto_publish_slots.find_one({})["status"] == "pending_selection"
