"""Tests for pipeline/auto_publish/worker.py: the full slot lifecycle
driven by repeated run() ticks, and the atomic claim() guard that keeps
concurrent ticks (or ThreadPoolExecutor workers within one tick) from
double-submitting the same slot to vimo-ai/YouTube. Any number of
independent schedules can run concurrently (auto_publish_schedules), each
owning one channel -- not per-category, since a channel doesn't need
topical consistency within itself."""

from datetime import datetime, timedelta, timezone

import mongomock
from pipeline.auto_publish.worker import VN_TZ, AutoPublishWorker
from repositories import (
    AutoPublishScheduleRepository,
    AutoPublishSlotRepository,
    ensure_indexes,
)
from services.story_api_services import StoryApiServices

# Fixed reference "now" for every test below (passed explicitly to
# worker.run(now_vn=...)) instead of relying on the real wall clock.
# _select_and_start() now blocks a slot whose clock time has already
# passed (see worker.py) -- a slot_time of "00:00" (this file's old
# default, always in the past by the time a test actually runs) would
# never even start generating under that rule. Tests that need a slot to
# both start generating *and* be immediately upload-eligible use a
# slot_time equal to _NOW itself: not blocked as "already passed" (not
# strictly after) and not blocked as "too early" (LEAD_TIME), while
# _maybe_upload's `now_vn < slot_at` is also false, so upload proceeds
# without needing to fast-forward the clock between run() calls.
_NOW = datetime(2026, 1, 1, 9, 0, tzinfo=VN_TZ)
_NOW_HHMM = _NOW.strftime("%H:%M")


def _seed_eligible_cluster(
    db, *, cluster_id="cluster-1", short_script=False, trend_score=1.0
):
    """short_script=True seeds only a single short fact -- at the fallback
    4.8 words/second estimate (vimo-ai's tts-settings is unreachable in
    tests, see ScriptPlanner._effective_words_per_second/
    ScriptDurationValidator's 2026-10-05 empirical recalibration), its ~7
    words come in at ~1.5s, well under AUTO_PUBLISH_MIN_SCRIPT_SECONDS's
    default 20s. The default (short_script=False) seeds enough facts to
    clear that bar comfortably, so existing tests unrelated to the duration
    gate keep generating normally."""
    now = datetime.now(timezone.utc)
    db.source_items.insert_one(
        {
            "_id": f"a-{cluster_id}",
            "source_id": "vnexpress",
            "title_raw": "Hà Nội tạm đóng tuyến đường X",
        }
    )
    db.story_clusters.insert_one(
        {
            "cluster_id": cluster_id,
            "canonical_title": "Hà Nội tạm đóng tuyến đường X",
            "representative_item_id": f"a-{cluster_id}",
            "category_id": "thoi-su",
            "status": "developing",
            "article_count": 4,
            "first_published_at": now,
            "last_activity_at": now,
            "trend": {"score": trend_score},
        }
    )
    for i in range(4):
        db.cluster_images.insert_one(
            {
                "cluster_id": cluster_id,
                "content_hash": f"h-{cluster_id}-{i}",
                "usage_status": "candidate",
            }
        )
    if short_script:
        confirmed_facts = [
            {
                "fact_id": "fact_001",
                "sentence": "Tuyến đường X sẽ tạm đóng trong ba ngày.",
                "citation_source_item_ids": [f"a-{cluster_id}"],
                "independent_source_count": 2,
            }
        ]
    else:
        # ScriptContextBuilder may only select one of these into the plan
        # (e.g. just main_event) -- each sentence alone must still clear
        # AUTO_PUBLISH_MIN_SCRIPT_SECONDS (20s at the 4.8 words/second
        # fallback used in tests -- ScriptDurationValidator's 2026-10-05
        # empirical recalibration -- i.e. at least ~96 words), not just
        # their combined total.
        confirmed_facts = [
            {
                "fact_id": "fact_001",
                "sentence": (
                    "Tuyến đường X tại trung tâm Hà Nội sẽ tạm đóng trong ba "
                    "ngày liên tiếp kể từ đầu tuần sau để phục vụ thi công "
                    "hệ thống thoát nước ngầm và nâng cấp toàn bộ mặt đường "
                    "theo kế hoạch chỉnh trang đô thị của Sở Giao thông Vận "
                    "tải thành phố đã được phê duyệt trước đó, trong bối cảnh "
                    "nhiều tuyến đường lân cận cũng đang được rà soát để đồng "
                    "bộ tiến độ thi công, tránh tình trạng đào đường chồng "
                    "chéo gây lãng phí ngân sách và kéo dài thời gian ảnh "
                    "hưởng đến đời sống người dân sống dọc hai bên tuyến phố "
                    "này."
                ),
                "citation_source_item_ids": [f"a-{cluster_id}"],
                "independent_source_count": 2,
            },
            {
                "fact_id": "fact_002",
                "sentence": (
                    "Các phương tiện được khuyến cáo di chuyển theo tuyến "
                    "đường vòng qua phố Y và phố Z trong suốt thời gian thi "
                    "công để tránh ùn tắc giao thông vào giờ cao điểm, đồng "
                    "thời lực lượng chức năng sẽ bố trí thêm biển báo và "
                    "người hướng dẫn tại các nút giao quan trọng, trong khi "
                    "đó chính quyền địa phương cũng khuyến nghị người dân "
                    "nên chủ động theo dõi thông báo chính thức trên các "
                    "kênh truyền thông của thành phố để cập nhật kịp thời "
                    "mọi thay đổi về phân luồng giao thông, tránh di chuyển "
                    "vào khung giờ cao điểm nếu không thực sự cần thiết "
                    "nhằm giảm thiểu tối đa ảnh hưởng đến sinh hoạt hàng "
                    "ngày của cư dân khu vực."
                ),
                "citation_source_item_ids": [f"a-{cluster_id}"],
                "independent_source_count": 2,
            },
        ]
    db.fact_sheets.insert_one(
        {
            "cluster_id": cluster_id,
            "revision": 1,
            "status": "draft",
            "event": {
                "title": "Hà Nội tạm đóng tuyến đường X",
                "category_id": "thoi-su",
            },
            "confirmed_facts": confirmed_facts,
            "single_source_facts": [],
            "conflicting_facts": [],
            "unknowns": [],
            "timeline": [],
            "source_summary": [
                {"source_item_id": f"a-{cluster_id}", "source_id": "vnexpress"}
            ],
        }
    )


def _enable_publisher(
    db,
    slot_time=_NOW_HHMM,
    *,
    channel_id="channel-1",
    platform="youtube",
    min_articles=4,
    min_images=4,
    category_id=None,
):
    return AutoPublishScheduleRepository(db).create(
        {
            "enabled": True,
            "platform": platform,
            "channel_id": channel_id,
            "items": [
                {
                    "time": slot_time,
                    "template_id": "short-news",
                    "enabled": True,
                    "min_articles": min_articles,
                    "min_images": min_images,
                    "category_id": category_id,
                }
            ],
        }
    )


def _build_worker(db, monkeypatch, *, video_status="COMPLETED", max_concurrency=4):
    pipeline = StoryApiServices(db)
    monkeypatch.setattr(
        pipeline.vimo_client,
        "create_video_project",
        lambda request, *, idempotency_key: {"video_project_id": "vimo-project-1"},
    )
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_video_project",
        lambda project_id: {"status": video_status, "script_approved": True},
    )
    # refresh_thumbnail_from_script's re-read at COMPLETED (see
    # pipeline/video/youtube_metadata.py) -- None by default so tests that
    # don't care about this exercise the "nothing new" no-op path instead of
    # a real network call. test_completed_status_refreshes_a_late_thumbnail
    # overrides this to a script that actually has thumbnail fields.
    monkeypatch.setattr(pipeline.vimo_client, "get_script", lambda project_id: None)
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_video_project_output",
        lambda project_id: {
            "videoUri": "/tmp/v.mp4",
            "contentHash": "abc",
            "fileSize": 10,
            "durationMs": 15000,
        },
    )
    monkeypatch.setattr(
        pipeline.youtube_client, "publish", lambda *args, **kwargs: "yb-job-1"
    )
    monkeypatch.setattr(
        pipeline.youtube_client, "nudge_status_check", lambda job_id: None
    )
    monkeypatch.setattr(
        pipeline.youtube_client,
        "get_publication_job",
        lambda job_id: {
            "status": "PUBLISHED",
            "published_video": {"youtube_url": "https://youtu.be/xyz"},
        },
    )
    return AutoPublishWorker(pipeline, db, max_concurrency=max_concurrency), pipeline


def test_full_lifecycle_across_ticks(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)

    first = worker.run(now_vn=_NOW)
    assert first["generation_started"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "generating"
    assert slot["cluster_id"] == "cluster-1"
    assert pipeline.video_jobs.get("cluster-1")["status"] == "GENERATING"

    second = worker.run(now_vn=_NOW)  # vimo project reports COMPLETED -- generating -> ready
    assert second["published"] == 0
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "ready"
    assert pipeline.video_jobs.get("cluster-1")["status"] == "VIDEO_READY"

    third = worker.run(now_vn=_NOW)  # slot time reached (== _NOW) -- ready -> uploading
    assert third["uploads_started"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "uploading"
    assert pipeline.video_jobs.get("cluster-1")["status"] == "UPLOADING"

    fourth = worker.run(now_vn=_NOW)  # yb-integration reports PUBLISHED
    assert fourth["published"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "published"
    assert slot["youtube_url"] == "https://youtu.be/xyz"
    assert pipeline.video_jobs.get("cluster-1")["status"] == "PUBLISHED"


def test_upload_waits_for_the_minimum_gap_since_the_channels_last_attempt(
    monkeypatch,
):
    from settings import Config

    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    monkeypatch.setattr(Config, "AUTO_PUBLISH_MIN_UPLOAD_INTERVAL_SECONDS", 600)

    # A previous upload attempt on this same channel 2 minutes ago -- well
    # inside the 10-minute gate -- regardless of how it turned out.
    worker.publications.reserve(
        "some-other-cluster",
        "youtube",
        video_generation_id="video_prior",
        destination_id="channel-1",
    )
    db.cluster_publications.update_one(
        {"video_generation_id": "video_prior"},
        {
            "$set": {
                "created_at": _NOW.astimezone(timezone.utc).replace(tzinfo=None)
                - timedelta(minutes=2)
            }
        },
    )

    worker.run(now_vn=_NOW)  # generation started
    worker.run(now_vn=_NOW)  # generating -> ready
    third = worker.run(now_vn=_NOW)  # ready, but held by the gate

    assert third["uploads_started"] == 0
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "ready"

    # Past the 10-minute gate now -- the same tick proceeds normally.
    monkeypatch.setattr(Config, "AUTO_PUBLISH_MIN_UPLOAD_INTERVAL_SECONDS", 60)
    fourth = worker.run(now_vn=_NOW)
    assert fourth["uploads_started"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "uploading"


def test_check_upload_renudges_the_upload_worker_while_job_is_still_ready(monkeypatch):
    """Regression for production incidents 2026-09-15 and 2026-09-16:
    publish()'s one-time POST /ops/jobs/{id}/run at job creation can lose
    yb-integration's strict-FIFO claim to an older due job (even one that
    will fail forever on a stale bad payload) -- the job we actually care
    about is then stuck at READY with zero attempts and, before this fix,
    nothing left to ever give it another turn. _check_upload must keep
    nudging the upload worker every tick while status is still READY."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    monkeypatch.setattr(
        pipeline.youtube_client,
        "get_publication_job",
        lambda job_id: {"status": "READY"},
    )
    nudge_calls = []
    monkeypatch.setattr(
        pipeline.youtube_client,
        "nudge_upload_worker",
        lambda job_id: nudge_calls.append(job_id),
    )

    worker.run(now_vn=_NOW)  # pending_selection -> generating
    worker.run(now_vn=_NOW)  # generating -> ready
    worker.run(now_vn=_NOW)  # ready -> uploading
    worker.run(now_vn=_NOW)  # uploading: still READY -- must nudge again

    assert nudge_calls == ["yb-job-1"]
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "uploading"  # not stuck silently -- still being retried


def test_check_upload_persists_yb_integrations_real_failure_detail(monkeypatch):
    """Regression for 2026-10-20: this worker's own _check_upload has a
    separate polling path from video_publish_service.py::_poll_upload (fixed
    the same day) -- every real UPLOAD_FAILED auto-publish slot still stored
    the exact same uninformative "status=UPLOAD_FAILED" string here,
    discarding whatever detail yb-integration's job response actually
    carried. The stored message (on the job, the publication, and the slot's
    last_error) must include the rest of the job payload, not just status."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    monkeypatch.setattr(
        pipeline.youtube_client,
        "get_publication_job",
        lambda job_id: {
            "status": "UPLOAD_FAILED",
            "id": job_id,
            "error": "quota exceeded for channel @tin-360-pr",
        },
    )

    worker.run(now_vn=_NOW)  # pending_selection -> generating
    worker.run(now_vn=_NOW)  # generating -> ready
    worker.run(now_vn=_NOW)  # ready -> uploading
    worker.run(now_vn=_NOW)  # uploading -> failed

    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "failed"
    assert "quota exceeded for channel @tin-360-pr" in slot["last_error"]

    job = db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})
    assert "quota exceeded for channel @tin-360-pr" in job["error_message"]


def test_check_generation_approves_from_media_ready_not_just_script_ready(monkeypatch):
    """Regression: vimo-ai's IMAGE_ACQUISITION runs before the approval gate
    as of its 71e367a, and finishes in seconds -- so by the time this polls
    again, status has almost always already moved past SCRIPT_READY to
    MEDIA_READY while still awaiting approval (script_approved stays false
    either way). A check for SCRIPT_READY alone missed this window
    entirely: real production videos got stuck in "generating" forever
    (auto-publish never approves) or timed out after 20 minutes (manual
    upload's poll_video_project, see VimoClient.AWAITING_APPROVAL_STATUSES)."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_video_project",
        lambda project_id: {"status": "MEDIA_READY", "script_approved": False},
    )
    approve_calls = []
    monkeypatch.setattr(
        pipeline.vimo_client,
        "approve_script",
        lambda project_id, *, idempotency_key: approve_calls.append(project_id),
    )
    monkeypatch.setattr(pipeline.vimo_client, "get_script", lambda project_id: None)

    worker.run(now_vn=_NOW)  # pending_selection -> generating
    worker.run(now_vn=_NOW)  # generating: sees MEDIA_READY, not yet approved -> must approve

    assert approve_calls == ["vimo-project-1"]


def test_disabled_publisher_does_nothing(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    # No _enable_publisher() call -- no schedule exists at all, run() has
    # nothing to iterate.
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run()

    assert counters == {
        "slots_ensured": 0,
        "generation_started": 0,
        "uploads_started": 0,
        "published": 0,
        "errors": 0,
    }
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
        lambda request, *, idempotency_key: (
            calls.append(idempotency_key),
            real_create(request, idempotency_key=idempotency_key),
        )[1],
    )

    worker.run(now_vn=_NOW)
    worker.run(now_vn=_NOW)  # still "generating" (video_status is a non-terminal, non-COMPLETED status)

    assert len(calls) == 1
    assert db.auto_publish_slots.find_one({})["status"] == "generating"


def test_claim_only_lets_one_caller_transition_a_slot():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    slots = AutoPublishSlotRepository(db)
    slot = slots.ensure_slot(
        "2026-01-01",
        "item-1",
        "08:00",
        schedule_id="schedule-1",
        platform="youtube",
        channel_id="channel-1",
        template_id="short-news",
        min_articles=4,
        min_images=4,
    )

    first = slots.claim(
        slot["_id"], from_status="pending_selection", to_status="selecting"
    )
    second = slots.claim(
        slot["_id"], from_status="pending_selection", to_status="selecting"
    )

    assert first is not None
    assert first["status"] == "selecting"
    assert second is None
    assert db.auto_publish_slots.find_one({"_id": slot["_id"]})["status"] == "selecting"


def test_no_eligible_cluster_leaves_slot_pending_for_retry(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _enable_publisher(db)  # no cluster seeded at all
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run(now_vn=_NOW)

    assert counters["generation_started"] == 0
    assert db.auto_publish_slots.find_one({})["status"] == "pending_selection"


def test_cluster_with_a_too_short_script_is_skipped_for_a_longer_one(monkeypatch):
    """A cluster that clears the article/image bar but only has enough
    substantive facts for a few seconds of narration must not be selected
    -- AUTO_PUBLISH_MIN_SCRIPT_SECONDS (default 20s) makes worker.py try a
    different cluster instead, same as the insufficient-fact-sheet path."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    # Distinct trend scores make selection order deterministic (find_eligible_
    # cluster sorts by trend.score desc) instead of depending on two
    # back-to-back datetime.now() calls landing in insertion order.
    _seed_eligible_cluster(
        db, cluster_id="cluster-short", short_script=True, trend_score=2.0
    )
    _seed_eligible_cluster(
        db, cluster_id="cluster-long", short_script=False, trend_score=1.0
    )
    _enable_publisher(db)
    worker, _pipeline = _build_worker(db, monkeypatch)

    first = worker.run(now_vn=_NOW)  # picks cluster-short, too thin -- reverted + excluded
    assert first["generation_started"] == 0
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "pending_selection"
    assert "cluster-short" in (slot.get("tried_cluster_ids") or [])

    second = worker.run(now_vn=_NOW)  # cluster-short now excluded -- picks cluster-long
    assert second["generation_started"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["cluster_id"] == "cluster-long"


def test_cluster_with_a_too_short_script_leaves_slot_pending_when_no_alternative(
    monkeypatch,
):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db, cluster_id="cluster-short", short_script=True)
    _enable_publisher(db)
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run(now_vn=_NOW)

    assert counters["generation_started"] == 0
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "pending_selection"
    assert "cluster-short" in (slot.get("tried_cluster_ids") or [])


def _force_duration(pipeline, monkeypatch, **duration):
    real = pipeline.script_planner.generate

    def generate(*args, **kwargs):
        plan = real(*args, **kwargs)
        plan["duration"] = {**plan["duration"], **duration}
        return plan

    monkeypatch.setattr(pipeline.script_planner, "generate", generate)


def test_enforced_template_minimum_skips_a_cluster_below_the_window(monkeypatch):
    """short-news-45s sets duration.enforce: a cluster whose estimate is under
    the template's min_seconds is not published, even though it clears the
    global AUTO_PUBLISH_MIN_SCRIPT_SECONDS floor."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db, cluster_id="cluster-long", short_script=False)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    _force_duration(pipeline, monkeypatch, enforce=True, min_seconds=10_000)

    counters = worker.run(now_vn=_NOW)

    assert counters["generation_started"] == 0
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "pending_selection"
    assert "cluster-long" in (slot.get("tried_cluster_ids") or [])


def test_template_minimum_is_ignored_unless_enforced(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db, cluster_id="cluster-long", short_script=False)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    _force_duration(pipeline, monkeypatch, enforce=False, min_seconds=10_000)

    assert worker.run(now_vn=_NOW)["generation_started"] == 1


def test_slot_pinned_to_a_category_ignores_a_cluster_of_a_different_category(
    monkeypatch,
):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)  # category_id="thoi-su"
    _enable_publisher(db, category_id="giai-tri")
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run(now_vn=_NOW)

    assert counters["generation_started"] == 0
    assert db.auto_publish_slots.find_one({})["status"] == "pending_selection"


def test_slot_pinned_to_a_category_picks_a_matching_cluster(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)  # category_id="thoi-su"
    _enable_publisher(db, category_id="thoi-su")
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run(now_vn=_NOW)

    assert counters["generation_started"] == 1
    slot = db.auto_publish_slots.find_one({})
    assert slot["category_id"] == "thoi-su"
    assert slot["cluster_id"] == "cluster-1"


def test_generation_is_skipped_for_a_slot_time_already_passed_today(monkeypatch):
    """Enabling a schedule (or the worker's first tick of the day) after a
    slot's own clock time has already passed must not "catch up" by
    generating/publishing for it late -- e.g. a schedule with items at
    08:00/12:00/15:00 enabled at 18:00 used to immediately fire all three
    at once, since the only existing guard (LEAD_TIME) only ever blocked
    starting *too early*, never too late."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db, slot_time="07:00")  # _NOW is 09:00 -- already past
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run(now_vn=_NOW)

    assert counters["generation_started"] == 0
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "missed"
    assert slot["last_error"]

    # Terminal like "published"/"failed" -- a later tick the same day must
    # not resurrect it into generating.
    second = worker.run(now_vn=_NOW)
    assert second["generation_started"] == 0
    assert db.auto_publish_slots.find_one({})["status"] == "missed"


def test_generation_proceeds_within_the_missed_grace_period(monkeypatch):
    """MISSED_GRACE_PERIOD (10 min) absorbs a brief in-process restart
    landing right at a slot's deadline -- a slot only 5 minutes past its
    own clock time must still be allowed to start, not marked missed."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db, slot_time="08:55")  # _NOW is 09:00 -- 5 min past
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run(now_vn=_NOW)

    assert counters["generation_started"] == 1
    assert db.auto_publish_slots.find_one({})["status"] != "missed"


def test_generation_is_still_skipped_well_beyond_the_missed_grace_period(monkeypatch):
    """The grace period is bounded -- a slot 15 minutes past its own clock
    time (beyond MISSED_GRACE_PERIOD) must still be marked missed, same as
    before this grace period existed."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db, slot_time="08:45")  # _NOW is 09:00 -- 15 min past
    worker, _pipeline = _build_worker(db, monkeypatch)

    counters = worker.run(now_vn=_NOW)

    assert counters["generation_started"] == 0
    assert db.auto_publish_slots.find_one({})["status"] == "missed"


def test_active_cluster_ids_is_scoped_per_platform():
    """AutoPublishSlotRepository.active_cluster_ids(platform) -- the piece
    this change actually adds -- must not leak a cluster claimed on one
    platform into another platform's exclusion set, tested directly against
    the repository rather than through the full worker (see the next test
    for why the worker-level effect of this is currently masked by an
    unrelated, pre-existing limit in pipeline/auto_publish/selector.py)."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    slots = AutoPublishSlotRepository(db)
    slot = slots.ensure_slot(
        "2026-01-01",
        "item-1",
        "08:00",
        schedule_id="schedule-1",
        platform="youtube",
        channel_id="channel-1",
        template_id="short-news",
        min_articles=4,
        min_images=4,
    )
    slots.claim(slot["_id"], from_status="pending_selection", to_status="selecting")
    slots.update(slot["_id"], {"cluster_id": "cluster-1", "status": "generating"})

    assert slots.active_cluster_ids("youtube") == {"cluster-1"}
    assert slots.active_cluster_ids("tiktok") == set()


def test_cluster_with_an_existing_video_job_is_not_reselected_for_another_platform(
    monkeypatch,
):
    """Known current limitation, not a bug in this change: VideoJobRepository
    (pipeline.video_jobs / cluster_video_jobs) stores at most one video job
    per cluster_id, with no platform dimension -- so selector.py's
    has_video_job check (unrelated to active_cluster_ids, see selector.py)
    excludes a cluster from every platform once any platform has a job for
    it, even though active_cluster_ids itself is now correctly platform-
    scoped (previous test). Making the same cluster usable by two platforms
    at once needs VideoJobRepository re-keyed to (cluster_id, platform) --
    out of scope for this change; asserted here so a future fix has a
    failing test to flip green instead of silently changing behavior."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)  # only one eligible cluster exists
    _enable_publisher(db, channel_id="yt-channel-1", platform="youtube")
    _enable_publisher(db, channel_id="tt-channel-1", platform="tiktok")
    worker, _pipeline = _build_worker(db, monkeypatch, max_concurrency=1)

    counters = worker.run(now_vn=_NOW)

    slots = list(db.auto_publish_slots.find({}))
    statuses = sorted(s["status"] for s in slots)
    assert statuses == ["generating", "pending_selection"]
    assert counters["generation_started"] == 1


def test_run_now_flag_bypasses_every_clock_gate(monkeypatch):
    """The "Chạy ngay" button (request_run_now) must let a slot generate
    despite being far ahead of its clock time (LEAD_TIME hold) and upload
    the moment the render is ready instead of holding until slot_time."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db, slot_time="20:00")  # _NOW is 09:00 -- well outside LEAD_TIME
    worker, pipeline = _build_worker(db, monkeypatch)

    assert worker.run(now_vn=_NOW)["generation_started"] == 0  # too early, as usual
    slot = db.auto_publish_slots.find_one({})
    assert AutoPublishSlotRepository(db).request_run_now(slot["_id"], "2026-01-01")

    assert worker.run(now_vn=_NOW)["generation_started"] == 1
    worker.run(now_vn=_NOW)  # generating -> ready
    assert worker.run(now_vn=_NOW)["uploads_started"] == 1  # 11h before slot_time
    assert worker.run(now_vn=_NOW)["published"] == 1


def test_upload_passes_vimo_ais_thumbnail_image_url_to_youtube(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    published = []
    monkeypatch.setattr(
        pipeline.youtube_client,
        "publish",
        lambda *args, **kwargs: published.append(kwargs) or "yb-job-1",
    )
    worker.run(now_vn=_NOW)  # generation started
    worker.run(now_vn=_NOW)  # generating -> ready
    db.cluster_video_jobs.update_one(
        {"cluster_id": "cluster-1"},
        {"$set": {"script_snapshot": {"thumbnail_image_url": "https://vimo.example/t1.jpg"}}},
    )

    worker.run(now_vn=_NOW)  # ready -> uploading

    assert published[0]["thumbnail_url"] == "https://vimo.example/t1.jpg"


def test_failed_upload_request_fails_the_slot_instead_of_retrying_every_tick(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    attempts = []

    def boom(*args, **kwargs):
        attempts.append(1)
        raise RuntimeError("500 Server Error")

    monkeypatch.setattr(pipeline.youtube_client, "publish", boom)
    worker.run(now_vn=_NOW)  # generation started
    worker.run(now_vn=_NOW)  # generating -> ready

    assert worker.run(now_vn=_NOW)["errors"] == 1  # ready -> upload attempt fails
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "failed"
    assert "500 Server Error" in slot["last_error"]

    worker.run(now_vn=_NOW)
    worker.run(now_vn=_NOW)

    assert len(attempts) == 1


def test_run_now_revives_a_missed_slot(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db, slot_time="07:00")  # _NOW is 09:00 -- already past
    worker, _pipeline = _build_worker(db, monkeypatch)
    worker.run(now_vn=_NOW)
    slot = db.auto_publish_slots.find_one({})
    assert slot["status"] == "missed"

    revived = AutoPublishSlotRepository(db).request_run_now(slot["_id"], "2026-01-01")

    assert revived["status"] == "pending_selection"
    assert revived["last_error"] is None
    assert worker.run(now_vn=_NOW)["generation_started"] == 1


def test_run_now_rejects_other_days_and_terminal_slots(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _enable_publisher(db)
    worker, _pipeline = _build_worker(db, monkeypatch)
    worker.run(now_vn=_NOW)
    slots = AutoPublishSlotRepository(db)
    slot = db.auto_publish_slots.find_one({})

    assert slots.request_run_now(slot["_id"], "2025-12-31") is None  # not today
    slots.update(slot["_id"], {"status": "uploading"})
    assert slots.request_run_now(slot["_id"], "2026-01-01") is None  # already uploading
    slots.update(slot["_id"], {"status": "failed"})
    assert slots.request_run_now(slot["_id"], "2026-01-01") is None


def test_completed_status_refreshes_a_late_arriving_thumbnail(monkeypatch):
    """The only get_script() call in the SCRIPT_READY/MEDIA_READY branch
    happens before rendering even starts -- vimo-ai only fills in
    thumbnail_text/thumbnail_image_id/thumbnail_image_url once
    TIMELINE_ASSEMBLY (after TTS) has run, so that first read is usually too
    early. COMPLETED must re-read the script once to pick up whatever
    arrived late (see refresh_thumbnail_from_script)."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    late_script = {
        "scenes": [],
        "thumbnail_text": "Mưa lớn diện rộng",
        "thumbnail_image_id": "src-1:0",
        "thumbnail_image_url": "https://im.example/late.jpg",
    }
    monkeypatch.setattr(pipeline.vimo_client, "get_script", lambda project_id: late_script)

    worker.run(now_vn=_NOW)  # pending_selection -> generating
    worker.run(now_vn=_NOW)  # generating: COMPLETED -> ready, refresh happens here

    job = pipeline.video_jobs.get("cluster-1")
    assert job["script_snapshot"]["thumbnail_image_url"] == "https://im.example/late.jpg"


def test_completed_status_merges_real_scene_timing_from_output(monkeypatch):
    """GET :id/output's own scenes[] (start_ms/end_ms, already offset for
    the final rendered video) is the right source for chapter timestamps --
    see merge_scene_timing/_build_timestamps in pipeline/video/
    youtube_metadata.py. Must be merged into script_snapshot at COMPLETED,
    reusing the same output response already fetched for mark_video_ready
    (no extra vimo-ai call)."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_script",
        lambda project_id: {
            "scenes": [{"scene_id": "scene_01", "headline": "Mở đầu"}],
            # _build_worker's default video_status jumps straight to
            # COMPLETED, so this (via refresh_thumbnail_from_script) is the
            # only thing that ever persists a script_snapshot in this test
            # -- without a truthy thumbnail field, record_script is never
            # called at all and there's nothing for merge_scene_timing to
            # merge into.
            "thumbnail_text": "Mưa lớn diện rộng",
        },
    )
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_video_project_output",
        lambda project_id: {
            "videoUri": "/tmp/v.mp4",
            "contentHash": "abc",
            "fileSize": 10,
            "durationMs": 15000,
            "scenes": [{"scene_id": "scene_01", "start_ms": 2000, "end_ms": 9500}],
        },
    )

    worker.run(now_vn=_NOW)  # pending_selection -> generating
    worker.run(now_vn=_NOW)  # generating: COMPLETED -> ready, merge happens here

    job = pipeline.video_jobs.get("cluster-1")
    scene = job["script_snapshot"]["scenes"][0]
    assert scene["start_ms"] == 2000
    assert scene["end_ms"] == 9500


def test_upload_applies_seo_and_thumbnail_overrides(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seed_eligible_cluster(db)
    _enable_publisher(db)
    worker, pipeline = _build_worker(db, monkeypatch)
    published = []
    monkeypatch.setattr(
        pipeline.youtube_client,
        "publish",
        lambda *args, **kwargs: published.append((args, kwargs)) or "yb-job-1",
    )
    worker.run(now_vn=_NOW)  # generation started
    worker.run(now_vn=_NOW)  # generating -> ready
    db.cluster_video_jobs.update_one(
        {"cluster_id": "cluster-1"},
        {
            "$set": {
                "seo_overrides": {"title": "Tiêu đề sửa", "tags": ["a", "b"]},
                "thumbnail_override": {"thumbnail_url": "https://im.vimob.sbs/api/v1/images/new"},
            }
        },
    )

    worker.run(now_vn=_NOW)  # ready -> uploading

    args, kwargs = published[0]
    assert args[2] == "Tiêu đề sửa"
    assert kwargs["tags"] == ["a", "b"]
    assert kwargs["thumbnail_url"] == "https://im.vimob.sbs/api/v1/images/new"
