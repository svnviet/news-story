"""Smoke tests for api/routes_video.py -- previously untested (see the
refactor plan's testability findings). External vimo-ai/yb-integration
calls are monkeypatched; background threads are made synchronous so
assertions can run immediately after the request completes."""

from datetime import datetime, timezone
from unittest.mock import Mock

import mongomock
import pytest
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


def _seed_script_job(db):
    """Saving an image selection is scoped to the script being reviewed, so it
    needs a job that already has a generated script (see
    VideoPublishService.save_image_selection)."""
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": "cluster-1",
            "vimo_project_id": "project-1",
            "video_generation_id": "generation-1",
            "script_snapshot": {
                "scenes": [{"scene_id": "scene_01"}, {"scene_id": "scene_02"}]
            },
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


def test_image_selection_round_trips_and_defaults_to_null():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_script_job(db)
    client, _pipeline = build_test_client(db)

    empty = client.get("/story-intelligence/clusters/cluster-1/video/images/selection")
    assert empty.status_code == 200
    assert empty.json() is None

    save = client.put(
        "/story-intelligence/clusters/cluster-1/video/images/selection",
        json={
            "selections": [
                {"scene_id": "scene_01", "image_url": "https://images.pexels.com/1.jpg"},
                {"scene_id": "scene_02", "image_url": "https://images.pexels.com/2.jpg"},
            ]
        },
    )
    assert save.status_code == 200

    saved = client.get("/story-intelligence/clusters/cluster-1/video/images/selection")
    assert saved.status_code == 200
    assert saved.json()["selections"] == [
        {"scene_id": "scene_01", "image_url": "https://images.pexels.com/1.jpg"},
        {"scene_id": "scene_02", "image_url": "https://images.pexels.com/2.jpg"},
    ]


def test_image_selection_404_for_missing_cluster():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, _pipeline = build_test_client(db)

    response = client.put(
        "/story-intelligence/clusters/no-such-cluster/video/images/selection",
        json={"selections": [{"scene_id": "scene_01", "image_url": "https://x/1.jpg"}]},
    )

    assert response.status_code == 404


def test_preview_story_plan_feeds_saved_image_selection_into_the_story_plan(
    monkeypatch,
):
    """A prior "Lưu lựa chọn" save is picked up the next time this
    cluster's StoryPlan is built -- see VideoPublishService.build_preview /
    pipeline/video/story_plan.py's manual_image_urls."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    _seed_script_job(db)
    client, _pipeline = build_test_client(db)
    client.put(
        "/story-intelligence/clusters/cluster-1/video/images/selection",
        json={
            "selections": [
                {"scene_id": "scene_01", "image_url": "https://images.pexels.com/1.jpg"},
            ]
        },
    )

    response = client.post("/story-intelligence/clusters/cluster-1/video/preview")

    assert response.status_code == 200
    sources = response.json()["story_plan_preview"]["story_plan"]["image_sources"]
    assert sources[0]["source_id"] == "manual-image-selection"
    assert sources[0]["image_urls"] == ["https://images.pexels.com/1.jpg"]


def test_preview_story_plan_uses_the_script_plan_not_the_raw_fact_sheet():
    """Script Plan is generated first (pipeline/scripting/script_planner.py)
    and StoryPlan.facts come from its selected items -- proven here by
    certainty mapping ("corroborated" -> "confirmed") and by fact_id/
    fact_id/fact_type coming from the plan's own items, not re-derived from
    the fact sheet independently."""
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
    assert by_fact_id["fact_001"]["fact_type"] == "main_event"
    assert "source_ids" not in by_fact_id["fact_001"]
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


def test_preview_story_plan_rejects_a_vimo_feasible_false_estimate():
    """VideoPublishService._vimo_feasibility_estimate calls vimo-ai's POST
    /v1/story-plans/estimate as a secondary check layered on top of the
    local min_seconds gate above -- a feasible=False response must still
    block the preview with a clear message, same 409 contract as the
    local checks."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    client, pipeline = build_test_client(db)
    monkeypatch_target = pipeline.vimo_client
    monkeypatch_target.estimate_story_plan = lambda story_plan: {
        "feasible": False,
        "expected_word_count": 1500,
        "achievable_word_count": 40,
        "achievable_duration_seconds": 16,
        "shortfall_seconds": 584,
    }

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/preview",
        json={"template_id": "short-news"},
    )

    assert response.status_code == 409
    assert "16s" in response.json()["detail"]
    assert "584s" in response.json()["detail"]
    assert db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"}) is None


def test_preview_story_plan_ignores_an_unreachable_vimo_estimate():
    """Fail-open: an unreachable/erroring vimo-ai estimate call must not
    block the existing local checks -- same precedent as
    ScriptPlanner._effective_words_per_second."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    _seed_fact_sheet(db)
    client, pipeline = build_test_client(db)

    def _boom(story_plan):
        raise ConnectionError("vimo-ai unreachable")

    pipeline.vimo_client.estimate_story_plan = _boom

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


def test_get_image_candidates_merges_current_and_search_results(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": "cluster-1",
            "status": "SCRIPT_READY",
            "vimo_project_id": "vimo-project-1",
            # current_image comes from the last successful render-assemble
            # call's own recorded mapping (see record_rendered_image_mapping)
            # -- scene_02 has none, so it must not appear as a current_image.
            "rendered_image_mapping": [
                {"scene_id": "scene_01", "image_url": "https://old.example/scene1.jpg"},
            ],
        }
    )
    client, pipeline = build_test_client(db)
    script = {
        "story_plan_id": "cluster-1",
        "version": 1,
        "language": "vi-VN",
        "estimated_duration_seconds": 15,
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "narration": "Narration 1",
                "headline": "Headline 1",
                "subtitle": "Subtitle 1",
                "fact_ids": ["fact_001"],
                "target_duration_seconds": 5,
                "visual_intent": {
                    "type": "documentary_image",
                    "subject": "Chủ thể 1",
                    "keywords": ["keyword1", "keyword2"],
                },
            },
            {
                "scene_id": "scene_02",
                "order": 2,
                "narration": "Narration 2",
                "headline": "Headline 2",
                "subtitle": "Subtitle 2",
                "fact_ids": ["fact_002"],
                "target_duration_seconds": 5,
                "visual_intent": {
                    "type": "information_card",
                    "subject": "Chủ thể 2",
                    "keywords": ["keyword3"],
                },
            },
        ],
    }
    monkeypatch.setattr(pipeline.vimo_client, "get_script", lambda project_id: script)
    monkeypatch.setattr(
        pipeline.vimo_client, "get_media_plan", lambda project_id: {"assignments": []}
    )

    search_calls = []

    def fake_search(scenes):
        search_calls.append(scenes)
        return {
            "scenes": [
                {
                    "sceneId": "scene_01",
                    "images": [
                        {
                            "provider": "google-custom-search",
                            "url": "https://new.example/scene1-a.jpg",
                            "sourceArticleUrl": "https://source.example/a",
                            "licenseStatus": "unknown",
                        }
                    ],
                },
                {"sceneId": "scene_02", "images": []},
            ]
        }

    monkeypatch.setattr(pipeline.vimo_client, "search_scene_images", fake_search)

    response = client.get(
        "/story-intelligence/clusters/cluster-1/video/images/candidates"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["cluster_id"] == "cluster-1"
    scene1, scene2 = body["scenes"]
    assert scene1["scene_id"] == "scene_01"
    assert scene1["current_image"]["url"] == "https://old.example/scene1.jpg"
    assert scene1["candidates"][0]["url"] == "https://new.example/scene1-a.jpg"
    assert scene2["current_image"] is None
    assert scene2["candidates"] == []
    assert scene1["keywords"] == "Chủ thể 1 keyword1 keyword2"
    assert scene2["keywords"] == "Chủ thể 2 keyword3"
    assert search_calls[0] == [
        {"sceneId": "scene_01", "imageDescription": "Chủ thể 1 keyword1 keyword2"},
        {"sceneId": "scene_02", "imageDescription": "Chủ thể 2 keyword3"},
    ]


def test_get_image_candidates_falls_back_to_vimo_ais_own_media_plan(monkeypatch):
    """The vast majority of clusters are auto-published and never go
    through render-assemble, so rendered_image_mapping is always empty for
    them -- current_image must still show what IMAGE_ACQUISITION actually
    put in the video (asset.originalUrl from GET .../media-plan), not just
    sit at None forever. scene_01 has an explicit rendered_image_mapping
    (an editor's manual pick takes priority); scene_02 has none, so it
    falls back to the media-plan assignment."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": "cluster-1",
            "status": "SCRIPT_READY",
            "vimo_project_id": "vimo-project-1",
            "rendered_image_mapping": [
                {"scene_id": "scene_01", "image_url": "https://manual.example/scene1.jpg"},
            ],
        }
    )
    client, pipeline = build_test_client(db)
    script = {
        "story_plan_id": "cluster-1",
        "version": 1,
        "language": "vi-VN",
        "estimated_duration_seconds": 15,
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "narration": "Narration 1",
                "headline": "Headline 1",
                "subtitle": "Subtitle 1",
                "fact_ids": ["fact_001"],
                "target_duration_seconds": 5,
                "visual_intent": {
                    "type": "documentary_image",
                    "subject": "Chủ thể 1",
                    "keywords": ["keyword1"],
                },
            },
            {
                "scene_id": "scene_02",
                "order": 2,
                "narration": "Narration 2",
                "headline": "Headline 2",
                "subtitle": "Subtitle 2",
                "fact_ids": ["fact_002"],
                "target_duration_seconds": 5,
                "visual_intent": {
                    "type": "information_card",
                    "subject": "Chủ thể 2",
                    "keywords": ["keyword2"],
                },
            },
        ],
    }
    monkeypatch.setattr(pipeline.vimo_client, "get_script", lambda project_id: script)
    monkeypatch.setattr(
        pipeline.vimo_client, "search_scene_images", lambda scenes: {"scenes": []}
    )
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_media_plan",
        lambda project_id: {
            "assignments": [
                {
                    "scene": {"sceneId": "scene_01"},
                    "asset": {"originalUrl": "https://auto.example/scene1.jpg"},
                },
                {
                    "scene": {"sceneId": "scene_02"},
                    "asset": {"originalUrl": "https://auto.example/scene2.jpg"},
                },
            ]
        },
    )

    response = client.get(
        "/story-intelligence/clusters/cluster-1/video/images/candidates"
    )

    assert response.status_code == 200
    scene1, scene2 = response.json()["scenes"]
    # scene_01's explicit editor mapping wins over the media-plan fallback.
    assert scene1["current_image"]["url"] == "https://manual.example/scene1.jpg"
    # scene_02 has no editor mapping -- falls back to what vimo-ai actually
    # assigned.
    assert scene2["current_image"]["url"] == "https://auto.example/scene2.jpg"


def test_get_image_candidates_caches_search_results(monkeypatch):
    """Reopening/reloading the review page must not re-run vimo-ai's
    image search every time -- only the first call per vimo_project_id
    should hit search_scene_images; later calls serve the cached copy."""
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
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "narration": "Narration 1",
                "headline": "Headline 1",
                "subtitle": "Subtitle 1",
                "fact_ids": ["fact_001"],
                "target_duration_seconds": 5,
                "visual_intent": {
                    "type": "documentary_image",
                    "subject": "Chủ thể 1",
                    "keywords": ["keyword1"],
                },
            },
        ],
    }
    monkeypatch.setattr(pipeline.vimo_client, "get_script", lambda project_id: script)
    monkeypatch.setattr(
        pipeline.vimo_client, "get_media_plan", lambda project_id: {"assignments": []}
    )

    search_calls = []

    def fake_search(scenes):
        search_calls.append(scenes)
        return {
            "scenes": [
                {
                    "sceneId": "scene_01",
                    "images": [
                        {
                            "provider": "google-custom-search",
                            "url": "https://new.example/scene1-a.jpg",
                        }
                    ],
                },
            ]
        }

    monkeypatch.setattr(pipeline.vimo_client, "search_scene_images", fake_search)

    first = client.get(
        "/story-intelligence/clusters/cluster-1/video/images/candidates"
    )
    second = client.get(
        "/story-intelligence/clusters/cluster-1/video/images/candidates"
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert len(search_calls) == 1


def test_search_image_candidates_updates_cached_candidates(monkeypatch):
    """After the editor re-searches a scene via "Tìm ảnh", the next
    get_image_candidates reload must reflect the new candidates instead of
    serving the originally cached ones."""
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
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "narration": "Narration 1",
                "headline": "Headline 1",
                "subtitle": "Subtitle 1",
                "fact_ids": ["fact_001"],
                "target_duration_seconds": 5,
                "visual_intent": {
                    "type": "documentary_image",
                    "subject": "Chủ thể 1",
                    "keywords": ["keyword1"],
                },
            },
        ],
    }
    monkeypatch.setattr(pipeline.vimo_client, "get_script", lambda project_id: script)
    monkeypatch.setattr(
        pipeline.vimo_client, "get_media_plan", lambda project_id: {"assignments": []}
    )
    monkeypatch.setattr(
        pipeline.vimo_client,
        "search_scene_images",
        lambda scenes: {
            "scenes": [
                {
                    "sceneId": "scene_01",
                    "images": [{"provider": "google-custom-search", "url": "https://new.example/original.jpg"}],
                }
            ]
        },
    )
    client.get("/story-intelligence/clusters/cluster-1/video/images/candidates")

    monkeypatch.setattr(
        pipeline.vimo_client,
        "search_scene_images",
        lambda scenes: {
            "scenes": [
                {
                    "sceneId": "scene_01",
                    "images": [{"provider": "google-custom-search", "url": "https://new.example/re-searched.jpg"}],
                }
            ]
        },
    )
    client.post(
        "/story-intelligence/clusters/cluster-1/video/images/search",
        json={"scenes": [{"scene_id": "scene_01", "keywords": "lu lut"}]},
    )

    reloaded = client.get(
        "/story-intelligence/clusters/cluster-1/video/images/candidates"
    )

    assert reloaded.status_code == 200
    assert reloaded.json()["scenes"][0]["candidates"][0]["url"] == "https://new.example/re-searched.jpg"


def test_get_image_candidates_404_without_vimo_project():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    client, _pipeline = build_test_client(db)

    response = client.get(
        "/story-intelligence/clusters/cluster-1/video/images/candidates"
    )

    assert response.status_code == 409


def test_search_image_candidates_uses_editor_keywords(monkeypatch):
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

    search_calls = []

    def fake_search(scenes):
        search_calls.append(scenes)
        return {
            "scenes": [
                {
                    "sceneId": "scene_01",
                    "images": [
                        {
                            "provider": "google-custom-search",
                            "url": "https://new.example/edited-a.jpg",
                            "sourceArticleUrl": "https://source.example/a",
                            "licenseStatus": "unknown",
                        }
                    ],
                },
            ]
        }

    monkeypatch.setattr(pipeline.vimo_client, "search_scene_images", fake_search)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/images/search",
        json={
            "scenes": [
                {"scene_id": "scene_01", "keywords": "  lu lut mien Trung  "},
                # blank keywords must be dropped, not sent upstream.
                {"scene_id": "scene_02", "keywords": "   "},
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["cluster_id"] == "cluster-1"
    assert body["scenes"] == [
        {
            "scene_id": "scene_01",
            "candidates": [
                {
                    "url": "https://new.example/edited-a.jpg",
                    "provider": "google-custom-search",
                    "source_article_url": "https://source.example/a",
                    "license_status": "unknown",
                    "license_url": None,
                    "author": None,
                    "width": None,
                    "height": None,
                }
            ],
        }
    ]
    assert search_calls == [
        [{"sceneId": "scene_01", "imageDescription": "lu lut mien Trung"}]
    ]


def test_search_image_candidates_passes_through_free_provider_attribution_fields(
    monkeypatch,
):
    """Regression: vimo-ai's IMAGE_PROVIDER_MODE=free (Pexels/Pixabay/
    Wikimedia Commons) candidates carry licenseUrl/author/width/height,
    which ImageCandidate (a StrictDto) used to reject outright as unknown
    fields -- 500ing the whole endpoint the moment vimo-ai switched modes
    (reproduced live on cluster bca04da6...). Confirms they now both parse
    and surface to the reviewer for attribution."""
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

    def fake_search(scenes):
        return {
            "scenes": [
                {
                    "sceneId": "scene_01",
                    "images": [
                        {
                            "provider": "pexels",
                            "url": "https://images.pexels.com/photos/1/photo.jpg",
                            "sourceArticleUrl": "https://www.pexels.com/photo/1/",
                            "licenseStatus": "pexels-license",
                            "licenseUrl": "https://www.pexels.com/license/",
                            "author": "Vietnam Tri Duong Photographer",
                            "width": 3168,
                            "height": 4752,
                        }
                    ],
                },
            ]
        }

    monkeypatch.setattr(pipeline.vimo_client, "search_scene_images", fake_search)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/images/search",
        json={"scenes": [{"scene_id": "scene_01", "keywords": "Hanoi skyline"}]},
    )

    assert response.status_code == 200
    candidate = response.json()["scenes"][0]["candidates"][0]
    assert candidate["author"] == "Vietnam Tri Duong Photographer"
    assert candidate["license_url"] == "https://www.pexels.com/license/"
    assert candidate["width"] == 3168
    assert candidate["height"] == 4752


def test_search_image_candidates_409_when_every_scene_is_blank():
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
    client, _pipeline = build_test_client(db)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/images/search",
        json={"scenes": [{"scene_id": "scene_01", "keywords": "   "}]},
    )

    assert response.status_code == 409


def test_search_image_candidates_409_without_vimo_project():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    client, _pipeline = build_test_client(db)

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/images/search",
        json={"scenes": [{"scene_id": "scene_01", "keywords": "anything"}]},
    )

    assert response.status_code == 409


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
        lambda cluster_id, project_id, headline, path, checksum, size, duration, channel_id=None, description="", tags=None, thumbnail_url=None: "yb-job-1",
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


def test_get_image_candidates_exposes_the_thumbnail_vimo_ai_picked(monkeypatch):
    """thumbnail_text/thumbnail_image_id come from the script snapshot;
    "<source_id>:<index>" resolves against the job's own story plan."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": "cluster-1",
            "status": "SCRIPT_READY",
            "vimo_project_id": "vimo-project-1",
            "thumbnail_url": None,
            "story_plan_preview": {
                "story_plan": {
                    "sources": [
                        {"source_id": "src-a", "image_urls": ["https://a.example/0.jpg"]},
                        {
                            "source_id": "src-b",
                            "image_urls": ["https://b.example/0.jpg", "https://b.example/1.jpg"],
                        },
                    ]
                }
            },
            "script_snapshot": {
                "story_plan_id": "cluster-1",
                "version": 1,
                "language": "vi-VN",
                "estimated_duration_seconds": 15,
                "scenes": [],
                "thumbnail_text": "Khánh thành Tượng đài",
                "thumbnail_image_id": "src-b:1",
            },
        }
    )
    client, pipeline = build_test_client(db)
    monkeypatch.setattr(
        pipeline.vimo_client, "search_scene_images", lambda scenes: {"scenes": []}
    )
    monkeypatch.setattr(
        pipeline.vimo_client, "get_media_plan", lambda project_id: {"assignments": []}
    )

    response = client.get(
        "/story-intelligence/clusters/cluster-1/video/images/candidates"
    )

    assert response.status_code == 200
    assert response.json()["thumbnail"] == {
        "text": "Khánh thành Tượng đài",
        "image_id": "src-b:1",
        "image_url": "https://b.example/1.jpg",
        "thumbnail_url": None,
    }


def test_thumbnail_info_reports_vimo_ais_thumbnail_image_url_as_the_thumbnail():
    from services.video_publish_service import VideoPublishService

    info = VideoPublishService._thumbnail_info(
        {
            "story_plan_preview": {
                "story_plan": {
                    "sources": [{"source_id": "s", "image_urls": ["https://plan.example/0.jpg"]}]
                }
            },
            "script_snapshot": {
                "thumbnail_image_id": "s:0",
                "thumbnail_image_url": "https://vimo.example/picked.jpg",
                "thumbnail_text": "t",
            },
        }
    )

    # The finished thumbnail and the source image it was made from are
    # reported separately.
    assert info["thumbnail_url"] == "https://vimo.example/picked.jpg"
    assert info["image_url"] == "https://plan.example/0.jpg"
    assert info["image_id"] == "s:0"


def test_upload_youtube_persists_yb_integrations_real_failure_detail(monkeypatch):
    """Regression for 2026-10-20: every real UPLOAD_FAILED auto-publish slot
    stored the exact same uninformative "status=UPLOAD_FAILED" string here
    for weeks, discarding whatever detail yb-integration's job response
    actually carried -- undiagnosable after the fact. The stored message
    must include the rest of the job payload, not just its status."""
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
            "script_snapshot": {
                "scenes": [],
                "thumbnail_text": None,
                "thumbnail_image_id": None,
                "thumbnail_image_url": None,
            },
        }
    )
    client, pipeline = build_test_client(db)
    monkeypatch.setattr(video_publish_service.threading, "Thread", _SyncThread)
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
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_script",
        lambda project_id: {"scenes": []},
    )
    monkeypatch.setattr(
        pipeline.youtube_client, "publish", lambda *args, **kwargs: "yb-job-1"
    )
    def _fake_poll_publication_job(job_id, on_update):
        job = {"status": "UPLOAD_FAILED", "error": "quota exceeded for channel"}
        on_update(job)
        return job

    monkeypatch.setattr(
        pipeline.youtube_client, "poll_publication_job", _fake_poll_publication_job
    )

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/upload-youtube"
    )

    assert response.status_code == 200
    job = db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})
    assert "quota exceeded for channel" in job["error_message"]
    publication = db.cluster_publications.find_one({"cluster_id": "cluster-1"})
    assert "quota exceeded for channel" in publication["last_error"]


def test_thumbnail_info_is_all_none_when_nothing_is_recorded_or_resolvable():
    from services.video_publish_service import VideoPublishService

    assert VideoPublishService._thumbnail_info({}) == {
        "text": None,
        "image_id": None,
        "image_url": None,
        "thumbnail_url": None,
    }
    # Unknown source / out-of-range index / malformed id: image_url stays
    # None but the id and text are still reported as-is.
    plan = {"story_plan": {"sources": [{"source_id": "s", "image_urls": ["u0"]}]}}
    for image_id in ("other:0", "s:5", "s:x", "no-colon"):
        info = VideoPublishService._thumbnail_info(
            {
                "story_plan_preview": plan,
                "script_snapshot": {"thumbnail_image_id": image_id, "thumbnail_text": "t"},
            }
        )
        assert info["image_url"] is None
        assert info["image_id"] == image_id
        assert info["text"] == "t"


def test_upload_youtube_refreshes_a_late_arriving_thumbnail_from_an_out_of_band_completion(
    monkeypatch,
):
    """upload()'s own re-verify-against-vimo-ai step (for a job that reached
    VIDEO_READY through a retry this poller never tracked, see its own
    comment) must also pick up a thumbnail that only became available after
    the one script read this job's script_snapshot was last written from."""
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
            "script_snapshot": {
                "scenes": [],
                "thumbnail_text": None,
                "thumbnail_image_id": None,
                "thumbnail_image_url": None,
            },
        }
    )
    client, pipeline = build_test_client(db)
    monkeypatch.setattr(video_publish_service.threading, "Thread", _SyncThread)
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_video_project_output",
        lambda project_id: {
            "videoUri": "/tmp/video.mp4",
            "contentHash": "abc123",  # unchanged -- mark_video_ready must not be the thing that triggers the refresh
            "fileSize": 1024,
            "durationMs": 15000,
        },
    )
    monkeypatch.setattr(
        pipeline.vimo_client,
        "get_script",
        lambda project_id: {
            "scenes": [],
            "thumbnail_text": "Mưa lớn diện rộng",
            "thumbnail_image_id": "src-1:0",
            "thumbnail_image_url": "https://im.example/late.jpg",
        },
    )
    published_kwargs = {}
    monkeypatch.setattr(
        pipeline.youtube_client,
        "publish",
        lambda cluster_id, project_id, headline, path, checksum, size, duration, channel_id=None, description="", tags=None, thumbnail_url=None: (
            published_kwargs.update(thumbnail_url=thumbnail_url) or "yb-job-1"
        ),
    )
    monkeypatch.setattr(
        pipeline.youtube_client,
        "poll_publication_job",
        lambda job_id, on_update: on_update({"status": "PUBLISHED", "published_video": {}})
        or {"status": "PUBLISHED", "published_video": {}},
    )

    response = client.post(
        "/story-intelligence/clusters/cluster-1/video/upload-youtube"
    )

    assert response.status_code == 200
    assert published_kwargs["thumbnail_url"] == "https://im.example/late.jpg"
    job = db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})
    assert job["script_snapshot"]["thumbnail_image_url"] == "https://im.example/late.jpg"


def _thumbnail_job(db, status="SCRIPT_READY"):
    _seeded_cluster(db)
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": "cluster-1",
            "status": status,
            "vimo_project_id": "vimo-project-1",
            "story_plan_preview": {
                "story_plan": {
                    "sources": [{"source_id": "src-a", "image_urls": ["https://a.example/0.jpg"]}]
                }
            },
            "script_snapshot": {
                "scenes": [],
                "thumbnail_text": "Tiêu đề cũ",
                "thumbnail_image_id": "src-a:0",
                "thumbnail_image_url": "https://im.vimob.sbs/api/v1/images/old",
            },
        }
    )


def test_regenerate_thumbnail_renders_and_overrides_upload_url(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _thumbnail_job(db)
    client, pipeline = build_test_client(db)
    calls = {}
    monkeypatch.setattr(
        pipeline.thumbnail_client,
        "download_background",
        lambda url: calls.setdefault("bg", url) and (b"img", "image/jpeg"),
    )

    def fake_create(image, text, **kwargs):
        calls["create"] = (image, text, kwargs)
        return {
            "image_id": "image_new",
            "image_url": "https://im.vimob.sbs/api/v1/images/image_new",
            "lines": ["LÃI SUẤT"],
        }

    monkeypatch.setattr(pipeline.thumbnail_client, "create", fake_create)

    response = client.put(
        "/story-intelligence/clusters/cluster-1/video/thumbnail",
        json={"text": "Lãi suất hôm nay", "badge_text": ""},
    )

    assert response.status_code == 200
    assert calls["bg"] == "https://a.example/0.jpg"  # default: vimo-ai's pick
    assert calls["create"][1] == "Lãi suất hôm nay"
    assert calls["create"][2]["badge_text"] == ""
    body = response.json()
    assert body["thumbnail_url"] == "https://im.vimob.sbs/api/v1/images/image_new"
    assert body["override"]["lines"] == ["LÃI SUẤT"]

    reset = client.delete("/story-intelligence/clusters/cluster-1/video/thumbnail")
    assert reset.json()["thumbnail_url"] == "https://im.vimob.sbs/api/v1/images/old"


def test_regenerate_thumbnail_rejects_published_and_missing_text():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _thumbnail_job(db, status="PUBLISHED")
    client, _ = build_test_client(db)
    url = "/story-intelligence/clusters/cluster-1/video/thumbnail"
    assert client.put(url, json={"text": "x"}).status_code == 409

    db.cluster_video_jobs.update_one({}, {"$set": {"status": "SCRIPT_READY", "script_snapshot": {}}})
    assert client.put(url, json={}).status_code == 422


def test_regenerate_thumbnail_on_published_video_pushes_to_youtube(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _thumbnail_job(db, status="PUBLISHED")
    db.cluster_video_jobs.update_one({}, {"$set": {"yb_job_id": "868"}})
    client, pipeline = build_test_client(db)
    monkeypatch.setattr(
        pipeline.thumbnail_client, "download_background", lambda url: (b"img", "image/jpeg")
    )
    monkeypatch.setattr(
        pipeline.thumbnail_client,
        "create",
        lambda image, text, **kw: {
            "image_id": "image_new",
            "image_url": "https://im.vimob.sbs/api/v1/images/image_new",
        },
    )
    pushed = []
    monkeypatch.setattr(
        pipeline.youtube_client,
        "set_thumbnail",
        lambda job_id, url, **kw: pushed.append((job_id, url)) or {"thumbnail_status": "SET"},
    )

    response = client.put(
        "/story-intelligence/clusters/cluster-1/video/thumbnail", json={"text": "Mới"}
    )

    assert response.status_code == 200
    assert pushed == [("868", "https://im.vimob.sbs/api/v1/images/image_new")]
    assert response.json()["youtube"] == {"thumbnail_status": "SET"}


def test_lookup_video_maps_youtube_id_to_cluster_and_flags_stale_generation():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _thumbnail_job(db, status="PUBLISHED")
    db.cluster_video_jobs.update_one({}, {"$set": {"video_generation_id": "video_new"}})
    now = datetime.now(timezone.utc)
    base = {"cluster_id": "cluster-1", "platform": "youtube", "created_at": now}
    db.cluster_publications.insert_many(
        [
            {**base, "publication_id": "p1", "video_generation_id": "video_old",
             "external_post_id": "ABC123", "upload_job_id": "10"},
            # legacy row: no external_post_id, only the URL
            {**base, "publication_id": "p2", "video_generation_id": "video_new",
             "public_url": "https://www.youtube.com/watch?v=XYZ789", "upload_job_id": "11"},
        ]
    )
    client, _ = build_test_client(db)
    url = "/story-intelligence/video/lookup"

    old = client.get(url, params={"youtube_video_id": "ABC123"}).json()["matches"]
    assert old[0]["cluster_id"] == "cluster-1" and old[0]["editable"] is False
    current = client.get(url, params={"youtube_video_id": "XYZ789"}).json()["matches"]
    assert current[0]["yb_job_id"] == "11" and current[0]["editable"] is True
    assert client.get(url, params={"youtube_video_id": "nope"}).status_code == 404


@pytest.mark.parametrize("current", ["video_old", "video_manual"])
def test_reading_an_unfinished_generation_syncs_it_unless_a_poller_owns_it(current):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    now = datetime.now(timezone.utc)
    db.cluster_video_jobs.insert_one(
        {"cluster_id": "cluster-1", "video_generation_id": current, "status": "PUBLISHED"}
    )
    db.cluster_video_generations.insert_one(
        {"cluster_id": "cluster-1", "video_generation_id": "video_manual",
         "vimo_project_id": "project-9", "status": "GENERATING", "created_at": now}
    )
    client, pipeline = build_test_client(db)
    vimo = pipeline.vimo_client
    vimo.get_video_project = Mock(return_value={"status": "COMPLETED", "current_stage": None})
    vimo.get_video_project_output = Mock(return_value={
        "videoUri": "v.mp4", "contentHash": "h", "fileSize": 1, "durationMs": 2000})
    vimo.get_script = Mock(return_value={"scenes": []})

    detail = client.get("/story-intelligence/clusters/cluster-1/videos/video_manual").json()
    listed = client.get("/story-intelligence/clusters/cluster-1/generations").json()

    synced = current != "video_manual"
    assert detail["status"] == ("VIDEO_READY" if synced else "GENERATING")
    assert listed["videos"][0]["status"] == detail["status"]
    assert vimo.get_video_project.called == synced
    # the cluster's own video is never touched by another generation
    job = db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})
    assert job["status"] == "PUBLISHED" and "video_uri" not in job


def test_a_history_video_uploads_to_its_own_channel_beside_the_current_one(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    db.cluster_video_jobs.insert_one(
        {"cluster_id": "cluster-1", "video_generation_id": "video_current",
         "status": "PUBLISHED", "youtube_url": "https://youtu.be/old"}
    )
    db.cluster_video_generations.insert_one(
        {"cluster_id": "cluster-1", "video_generation_id": "video_manual",
         "vimo_project_id": "project-9", "status": "VIDEO_READY", "video_checksum": "h",
         "video_file_size": 1, "duration_seconds": 2.0, "script_snapshot": {"scenes": []},
         "created_at": datetime.now(timezone.utc)}
    )
    client, pipeline = build_test_client(db)
    monkeypatch.setattr(video_publish_service.threading, "Thread", _SyncThread)
    vimo, youtube = pipeline.vimo_client, pipeline.youtube_client
    vimo.get_video_project_output = Mock(return_value={
        "videoUri": "v.mp4", "contentHash": "h", "fileSize": 1, "durationMs": 2000})
    vimo.get_script = Mock(return_value={"scenes": []})
    youtube.publish = Mock(return_value="yb-job-2")
    youtube.poll_publication_job = Mock(return_value={
        "status": "PUBLISHED", "published_video": {"youtube_url": "https://youtu.be/new"}})
    url = "/story-intelligence/clusters/cluster-1/videos/video_manual/upload-youtube"

    assert client.post(url, json={}).status_code == 409  # no channel picked
    assert client.post(url, json={"channel_id": "@second"}).status_code == 200

    args, kwargs = youtube.publish.call_args
    assert args[1] == "project-9" and kwargs["channel_id"] == "@second"
    assert args[3].endswith("/clusters/cluster-1/videos/video_manual/file")
    video = client.get("/story-intelligence/clusters/cluster-1/videos/video_manual").json()
    assert video["status"] == "PUBLISHED" and video["youtube_url"] == "https://youtu.be/new"
    assert video["publication"]["channel_id"] == "@second"
    job = db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})
    assert job["youtube_url"] == "https://youtu.be/old" and "yb_job_id" not in job
    assert client.post(url, json={"channel_id": "@third"}).status_code == 409
    assert youtube.publish.call_count == 1
