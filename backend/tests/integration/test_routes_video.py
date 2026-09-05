"""Smoke tests for api/routes_video.py -- previously untested (see the
refactor plan's testability findings). External vimo-ai/yb-integration
calls are monkeypatched; background threads are made synchronous so
assertions can run immediately after the request completes."""

from datetime import datetime, timezone

import mongomock
from api import routes_video
from repositories import ensure_indexes
from services import video_publish_service
from tests.api_client import build_test_client


class _SyncThread:
    """threading.Thread stand-in that runs its target immediately, so
    background-poll closures finish before the test asserts on their result."""

    def __init__(self, target, args=(), daemon=None):
        self._target, self._args = target, args

    def start(self):
        self._target(*self._args)


class _NoStartThread:
    def __init__(self, target, args=(), daemon=None):
        pass

    def start(self):
        pass


def _seeded_cluster(db):
    now = datetime.now(timezone.utc)
    db.source_items.insert_one(
        {
            "_id": "a",
            "source_id": "vnexpress",
            "title_raw": "Hà Nội tạm đóng tuyến đường X",
        }
    )
    db.story_clusters.insert_one(
        {
            "cluster_id": "cluster-1",
            "canonical_title": "Hà Nội tạm đóng tuyến đường X",
            "representative_item_id": "a",
            "status": "developing",
            "first_published_at": now,
            "last_activity_at": now,
            "trend": {"score": 0},
        }
    )


def _seed_fact_sheet(db):
    db.fact_sheets.insert_one(
        {
            "cluster_id": "cluster-1",
            "revision": 1,
            "status": "draft",
            "event": {"title": "Hà Nội tạm đóng tuyến đường X", "category_id": None},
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


def test_get_video_job_returns_null_when_missing():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, pipeline = build_test_client(db)

    response = client.get("/story-intelligence/clusters/cluster-1/video")

    assert response.status_code == 200
    assert response.json() is None


def test_preview_story_plan_stores_draft(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    client, pipeline = build_test_client(db)

    response = client.post("/story-intelligence/clusters/cluster-1/video/preview")

    assert response.status_code == 200
    assert response.json()["status"] == "DRAFT"
    assert (
        db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})["status"] == "DRAFT"
    )


def test_preview_story_plan_uses_the_script_plan_not_the_raw_fact_sheet():
    """Script Plan is generated first (pipeline/scripting/script_planner.py)
    and StoryPlan.facts come from its selected items -- proven here by
    certainty mapping ("corroborated" -> "confirmed") and by fact_id/
    source_ids coming from the plan's own items, not re-derived from the
    fact sheet independently."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    db.fact_sheets.insert_one(
        {
            "cluster_id": "cluster-1",
            "revision": 1,
            "status": "draft",
            "event": {
                "title": "Hà Nội tạm đóng tuyến đường X",
                "category_id": None,
                "started_at": "20/7",
            },
            "confirmed_facts": [
                {
                    "fact_id": "fact_001",
                    "sentence": "Tuyến đường X sẽ tạm đóng trong ba ngày.",
                    "citation_source_item_ids": ["a"],
                    "independent_source_count": 2,
                },
                {
                    "fact_id": "fact_002",
                    "sentence": "Cơ quan chức năng khuyến cáo người dân đi đường vòng.",
                    "citation_source_item_ids": ["a"],
                    "independent_source_count": 2,
                },
            ],
            "single_source_facts": [],
            "conflicting_facts": [],
            "unknowns": [],
            "timeline": [],
            "source_summary": [{"source_item_id": "a", "source_id": "vnexpress"}],
        }
    )
    client, _ = build_test_client(db)

    response = client.post("/story-intelligence/clusters/cluster-1/video/preview")

    assert response.status_code == 200
    facts = response.json()["story_plan_preview"]["story_plan"]["facts"]
    by_fact_id = {f["fact_id"]: f for f in facts}
    assert (
        by_fact_id["fact_001"]["statement"]
        == "Tuyến đường X sẽ tạm đóng trong ba ngày."
    )
    assert (
        by_fact_id["fact_002"]["statement"]
        == "Cơ quan chức năng khuyến cáo người dân đi đường vòng."
    )
    assert by_fact_id["fact_001"]["certainty"] == "confirmed"
    assert by_fact_id["fact_002"]["certainty"] == "confirmed"
    assert by_fact_id["fact_001"]["source_ids"] == ["a"]
    assert db.script_plans.count_documents({"cluster_id": "cluster-1"}) == 1


def test_preview_story_plan_selected_fact_ids_filters_the_pool():
    """Editor include/exclude selection (see VideoPublishService.
    _generate_script_plan) -- ScriptPlanner only ever sees the facts the
    editor kept, sentence text untouched (llm_fact_grounder.py's
    verbatim-citation guarantee stays intact)."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    db.fact_sheets.insert_one(
        {
            "cluster_id": "cluster-1",
            "revision": 1,
            "status": "draft",
            "event": {"title": "Hà Nội tạm đóng tuyến đường X", "category_id": None, "started_at": "20/7"},
            "confirmed_facts": [
                {
                    "fact_id": "fact_001",
                    "sentence": "Tuyến đường X sẽ tạm đóng trong ba ngày.",
                    "citation_source_item_ids": ["a"],
                    "independent_source_count": 2,
                },
                {
                    "fact_id": "fact_002",
                    "sentence": "Cơ quan chức năng khuyến cáo người dân đi đường vòng.",
                    "citation_source_item_ids": ["a"],
                    "independent_source_count": 2,
                },
            ],
            "single_source_facts": [],
            "conflicting_facts": [],
            "unknowns": [],
            "timeline": [],
            "source_summary": [{"source_item_id": "a", "source_id": "vnexpress"}],
        }
    )
    client, _ = build_test_client(db)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/preview",
        json={"selected_fact_ids": ["fact_001"]},
    )

    assert response.status_code == 200
    facts = response.json()["story_plan_preview"]["story_plan"]["facts"]
    fact_ids = {f["fact_id"] for f in facts}
    assert fact_ids == {"fact_001"}
    assert facts[0]["statement"] == "Tuyến đường X sẽ tạm đóng trong ba ngày."


def test_preview_story_plan_no_body_still_auto_selects_all_facts():
    """Omitting the body entirely (no selected_fact_ids) must behave exactly
    as before this feature existed -- ScriptPlanner picks automatically."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    client, _ = build_test_client(db)

    response = client.post("/story-intelligence/clusters/cluster-1/video/preview")

    assert response.status_code == 200
    facts = response.json()["story_plan_preview"]["story_plan"]["facts"]
    assert {f["fact_id"] for f in facts} == {"fact_001"}


def test_preview_story_plan_long_news_template_is_forwarded_and_used():
    """template_id flows route -> VideoPublishService -> ScriptPlanner --
    proven here by the min_seconds in the 409 error matching long-news's
    own template config (180s), not short-news's (15s, which this same
    thin fact sheet already clears -- see test_preview_story_plan_stores_draft)."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)  # one short fact -- nowhere near long-news's 180s floor
    client, _ = build_test_client(db)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/preview",
        json={"template_id": "long-news"},
    )

    assert response.status_code == 409
    assert "180s" in response.json()["detail"]
    assert "long-news" in response.json()["detail"]
    # Blocked before ever building/storing a draft -- no half-created job.
    assert db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"}) is None


def test_preview_story_plan_short_news_template_unaffected_by_the_new_gate():
    """Same thin fact sheet, explicit template_id="short-news" (as the new
    UI dropdown will always send) -- must keep working exactly like the
    no-body case (short-news's min_seconds=15 is not gated, see
    LONG_FORM_MIN_SECONDS_THRESHOLD)."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    client, _ = build_test_client(db)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/preview",
        json={"template_id": "short-news"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "DRAFT"


def test_preview_story_plan_404_for_missing_cluster():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, _ = build_test_client(db)

    response = client.post("/story-intelligence/clusters/does-not-exist/video/preview")

    assert response.status_code == 404


def test_create_video_polls_to_ready(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    client, pipeline = build_test_client(db)

    monkeypatch.setattr(video_publish_service.threading, "Thread", _SyncThread)
    monkeypatch.setattr(
        pipeline.vimo_client,
        "create_video_project",
        lambda plan, *, idempotency_key: {
            "video_project_id": "vimo-project-1",
            "status": "RECEIVED",
        },
    )

    def fake_poll(project_id, on_update):
        project = {"status": "COMPLETED", "current_stage": "DONE", "stage_runs": []}
        on_update(project)
        return project

    monkeypatch.setattr(pipeline.vimo_client, "poll_video_project", fake_poll)
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_video_project_output",
        lambda project_id: {
            "videoUri": "/tmp/video.mp4",
            "contentHash": "abc123",
            "fileSize": 1024,
            "durationMs": 15000,
        },
    )

    response = client.post("/story-intelligence/clusters/cluster-1/video/create")

    assert response.status_code == 200
    assert response.json()["status"] == "GENERATING"
    job = db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})
    assert job["status"] == "VIDEO_READY"
    assert job["video_uri"] == "/tmp/video.mp4"
    assert job["duration_seconds"] == 15.0


def test_create_video_marks_failed_on_vimo_error(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    client, pipeline = build_test_client(db)

    def raise_error(plan, *, idempotency_key):
        raise RuntimeError("vimo-ai unreachable")

    monkeypatch.setattr(pipeline.vimo_client, "create_video_project", raise_error)

    response = client.post("/story-intelligence/clusters/cluster-1/video/create")

    assert response.status_code == 502
    assert (
        db.cluster_video_jobs.count_documents(
            {"cluster_id": "cluster-1", "status": "GENERATING"}
        )
        == 0
    )


def test_story_and_video_can_be_regenerated_without_overwriting_history(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    client, pipeline = build_test_client(db)
    monkeypatch.setattr(video_publish_service.threading, "Thread", _NoStartThread)

    project_ids = iter(("vimo-project-1", "vimo-project-2"))
    monkeypatch.setattr(
        pipeline.vimo_client,
        "create_video_project",
        lambda plan, *, idempotency_key: {
            "video_project_id": next(project_ids),
            "status": "RECEIVED",
        },
    )

    assert (
        client.post("/story-intelligence/clusters/cluster-1/video/preview").status_code
        == 200
    )
    first = client.post("/story-intelligence/clusters/cluster-1/video/create").json()
    assert (
        client.post("/story-intelligence/clusters/cluster-1/video/preview").status_code
        == 200
    )
    second = client.post("/story-intelligence/clusters/cluster-1/video/create").json()

    assert first["story_generation_id"] != second["story_generation_id"]
    assert first["video_generation_id"] != second["video_generation_id"]
    assert (
        db.cluster_story_generations.count_documents({"cluster_id": "cluster-1"}) == 2
    )
    assert (
        db.cluster_video_generations.count_documents({"cluster_id": "cluster-1"}) == 2
    )
    first_video = db.cluster_video_generations.find_one(
        {"video_generation_id": first["video_generation_id"]}
    )
    assert first_video["story_generation_id"] == first["story_generation_id"]

    history = client.get("/story-intelligence/clusters/cluster-1/generations")
    assert history.status_code == 200
    assert len(history.json()["stories"]) == 2
    assert len(history.json()["videos"]) == 2


def test_script_can_be_reviewed_and_approved_before_rendering(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": "cluster-1",
            "status": "SCRIPT_READY",
            "vimo_project_id": "vimo-project-1",
        }
    )
    client, pipeline = build_test_client(db)
    script = {
        "story_plan_id": "cluster-1",
        "version": 1,
        "language": "vi-VN",
        "estimated_duration_seconds": 15,
        "scenes": [],
    }
    monkeypatch.setattr(pipeline.vimo_client, "get_script", lambda project_id: script)

    reviewed = client.get("/story-intelligence/clusters/cluster-1/video/script")

    assert reviewed.status_code == 200
    assert reviewed.json()["story_plan_id"] == "cluster-1"

    approved_calls = []
    monkeypatch.setattr(
        pipeline.vimo_client,
        "approve_script",
        lambda project_id, *, idempotency_key: approved_calls.append(
            (project_id, idempotency_key)
        ),
    )
    monkeypatch.setattr(video_publish_service.threading, "Thread", _NoStartThread)

    approved = client.post(
        "/story-intelligence/clusters/cluster-1/video/approve-script"
    )

    assert approved.status_code == 200
    assert approved.json() == {"status": "GENERATING", "script_approved": True}
    assert approved_calls[0][0] == "vimo-project-1"
    assert approved_calls[0][1].startswith(
        "story-intelligence:approve-script:vimo-project-1:"
    )
    assert (
        db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})["status"]
        == "GENERATING"
    )


def test_list_channels_returns_yb_client_result(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, pipeline = build_test_client(db)
    monkeypatch.setattr(
        pipeline.youtube_client,
        "list_active_channels",
        lambda: [{"channel_id": "c1", "name": "Kênh 1"}],
    )

    response = client.get("/story-intelligence/youtube-channels")

    assert response.status_code == 200
    assert response.json() == [{"channel_id": "c1", "name": "Kênh 1"}]


def test_upload_youtube_publishes_and_marks_published(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": "cluster-1",
            "status": "VIDEO_READY",
            "vimo_project_id": "vimo-project-1",
            "video_uri": "/tmp/video.mp4",
            "video_checksum": "abc123",
            "video_file_size": 1024,
            "duration_seconds": 15.0,
        }
    )
    client, pipeline = build_test_client(db)

    monkeypatch.setattr(video_publish_service.threading, "Thread", _SyncThread)
    monkeypatch.setattr(
        pipeline.youtube_client,
        "publish",
        lambda cluster_id, project_id, headline, path, checksum, size, duration, channel_id=None, description="", tags=None: "yb-job-1",
    )

    def fake_poll(job_id, on_update):
        result = {
            "status": "PUBLISHED",
            "published_video": {"youtube_url": "https://youtube.com/watch?v=abc"},
        }
        on_update(result)
        return result

    monkeypatch.setattr(pipeline.youtube_client, "poll_publication_job", fake_poll)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/upload-youtube"
    )

    assert response.status_code == 200
    assert response.json()["status"] == "UPLOADING"
    job = db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})
    assert job["status"] == "PUBLISHED"
    assert job["youtube_url"] == "https://youtube.com/watch?v=abc"


def test_upload_youtube_409_when_not_ready():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, _ = build_test_client(db)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/upload-youtube"
    )

    assert response.status_code == 409
