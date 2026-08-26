"""Tests for pipeline/auto_publish/worker.py: the full slot lifecycle
driven by repeated run() ticks, and the atomic claim() guard that keeps
concurrent ticks (or ThreadPoolExecutor workers within one tick) from
double-submitting the same slot to vimo-ai/YouTube. Schedules are
self-contained (times[] + template + eligibility bar + channel + enabled),
not scoped per category -- YouTube doesn't need topical consistency within
a channel."""

from datetime import datetime, timezone

import mongomock

from pipeline.auto_publish.worker import AutoPublishWorker
from repositories import AutoPublishScheduleRepository, AutoPublishSlotRepository, ensure_indexes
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


def _create_schedule(db, times=("00:00",), *, template_id=None, enabled=True, min_articles=4, min_images=4, channel_id=None):
    return AutoPublishScheduleRepository(db).create(
        {
            "times": list(times),
            "template_id": template_id,
            "enabled": enabled,
            "min_articles": min_articles,
            "min_images": min_images,
            "channel_id": channel_id,
        }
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
    _create_schedule(db)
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


def test_no_schedules_does_nothing(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    # No schedule created at all.
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters == {"slots_ensured": 0, "generation_started": 0, "uploads_started": 0, "published": 0, "errors": 0}
    assert db.auto_publish_slots.count_documents({}) == 0


def test_disabled_schedule_is_skipped(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _create_schedule(db, enabled=False)
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters == {"slots_ensured": 0, "generation_started": 0, "uploads_started": 0, "published": 0, "errors": 0}
    assert db.auto_publish_slots.count_documents({}) == 0


def test_schedule_with_multiple_times_creates_a_slot_per_time(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _create_schedule(db, times=["06:00", "12:00", "18:00"])
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters["slots_ensured"] == 3
    slot_times = sorted(s["slot_time"] for s in db.auto_publish_slots.find({}))
    assert slot_times == ["06:00", "12:00", "18:00"]


def test_run_is_idempotent_when_ticked_twice_without_state_change(monkeypatch):
    """A second run() while still "generating" must not submit a second
    vimo-ai project for the same slot."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _create_schedule(db)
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


def test_schedule_template_flows_into_the_generated_script(monkeypatch):
    """A schedule's template_id must (a) persist on the slot doc once
    generation starts, so results can be joined back to YouTube Analytics
    later, and (b) actually change the generated ScriptPlan's hook
    instruction -- not just be recorded and ignored."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _create_schedule(db, template_id="number-first")
    worker, pipeline = _build_worker(db, monkeypatch)

    worker.run()

    slot = db.auto_publish_slots.find_one({})
    assert slot["template_id"] == "number-first"
    job = pipeline.video_jobs.get("cluster-1")
    assert "con số" in job["story_plan_preview"]["story_plan"]["hook"]["instruction"]


def test_schedule_with_no_template_falls_back_to_the_short_news_control(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _create_schedule(db)  # template_id=None
    worker, _pipeline = _build_worker(db, monkeypatch)

    worker.run()

    assert db.auto_publish_slots.find_one({})["template_id"] == "short-news"


def test_invalid_schedule_template_reverts_the_slot_instead_of_getting_stuck(monkeypatch):
    """template_id is admin-editable config, so it can drift after PUT-time
    validation (routes_auto_publish.py) -- e.g. a template file deleted
    after being referenced. The worker must revert the slot back to
    pending_selection with a recorded error, not strand it in "selecting"."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _create_schedule(db, template_id="does-not-exist")
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters["errors"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "pending_selection"
    assert "does-not-exist" in slot["last_error"]


def test_unknown_schedule_template_id_is_rejected_at_save_time():
    from api.routes_auto_publish import ScheduleRequest
    from repositories import AutoPublishScheduleRepository

    db = mongomock.MongoClient().db
    body = ScheduleRequest(times=["08:00"], template_id="does-not-exist")
    try:
        body.validate_times(AutoPublishScheduleRepository(db), schedule_id=None)
    except Exception as exc:
        assert "does-not-exist" in str(exc) or "does-not-exist" in getattr(exc, "detail", "")
    else:
        raise AssertionError("Expected unknown template_id to be rejected")


def test_duplicate_time_within_one_schedule_is_rejected_at_save_time():
    from fastapi import HTTPException

    from api.routes_auto_publish import ScheduleRequest
    from repositories import AutoPublishScheduleRepository

    db = mongomock.MongoClient().db
    body = ScheduleRequest(times=["08:00", "08:00"])
    try:
        body.validate_times(AutoPublishScheduleRepository(db), schedule_id=None)
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "08:00" in exc.detail
    else:
        raise AssertionError("Expected a duplicate time within one schedule to be rejected")


def test_time_already_owned_by_another_schedule_is_rejected_at_save_time():
    from fastapi import HTTPException

    from api.routes_auto_publish import ScheduleRequest
    from repositories import AutoPublishScheduleRepository

    db = mongomock.MongoClient().db
    schedules = AutoPublishScheduleRepository(db)
    existing = schedules.create({"times": ["08:00"], "template_id": None, "enabled": True, "min_articles": 4, "min_images": 4, "channel_id": None})

    # A different schedule trying to claim the same time is rejected...
    body = ScheduleRequest(times=["08:00"])
    try:
        body.validate_times(schedules, schedule_id=None)
    except HTTPException as exc:
        assert exc.status_code == 422
        assert existing["schedule_id"] in exc.detail
    else:
        raise AssertionError("Expected a time already owned by another schedule to be rejected")

    # ...but the owning schedule itself editing its own other fields (same
    # time, same schedule_id) must not be rejected.
    body.validate_times(schedules, schedule_id=existing["schedule_id"])


def test_each_schedule_uses_its_own_eligibility_bar_and_channel(monkeypatch):
    """min_articles/min_images/channel_id live per schedule -- a schedule
    whose bar the seeded cluster doesn't clear must not pick it."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)  # article_count=4, 4 images
    _create_schedule(db, min_articles=10, channel_id="UC-strict")
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters["generation_started"] == 0
    assert db.auto_publish_slots.find_one({})["status"] == "pending_selection"


def test_no_eligible_cluster_leaves_slot_pending_for_retry(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _create_schedule(db)  # no cluster seeded at all
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters["generation_started"] == 0
    assert db.auto_publish_slots.find_one({})["status"] == "pending_selection"
