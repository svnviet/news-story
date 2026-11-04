from datetime import datetime, timezone
from types import SimpleNamespace

import mongomock
from repositories import ClusterRepository, ensure_indexes
from services.video_publish_service import VideoPublishService


def _pipeline(db):
    return SimpleNamespace(
        video_jobs=None,
        vimo_client=None,
        youtube_client=None,
        clusters=ClusterRepository(db),
    )


def _image(cluster_id, content_hash, url, usage_status="candidate", position=0):
    return {
        "cluster_id": cluster_id,
        "content_hash": content_hash,
        "image_url": url,
        "description": "",
        "position": position,
        "usage_status": usage_status,
    }


def test_cluster_image_pool_returns_a_plain_clusters_own_images():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.story_clusters.insert_one({"cluster_id": "cluster-1"})
    service = VideoPublishService(_pipeline(db), db)
    now = datetime.now(timezone.utc)
    service.cluster_images.upsert(_image("cluster-1", "h1", "https://cdn.test/a.jpg"), now)

    pool = service._cluster_image_pool("cluster-1")

    assert [p["url"] for p in pool] == ["https://cdn.test/a.jpg"]


def test_cluster_image_pool_falls_back_to_member_clusters_for_a_materialized_group():
    # GroupMaterializer never re-keys/copies a member cluster's own
    # cluster_images rows onto the new synthetic group cluster_id.
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.story_clusters.insert_many(
        [
            {"cluster_id": "member-a"},
            {"cluster_id": "member-b"},
            {
                "cluster_id": "group-1",
                "is_group": True,
                "member_cluster_ids": ["member-a", "member-b"],
            },
        ]
    )
    service = VideoPublishService(_pipeline(db), db)
    now = datetime.now(timezone.utc)
    service.cluster_images.upsert(_image("member-a", "h1", "https://cdn.test/a.jpg"), now)
    service.cluster_images.upsert(_image("member-b", "h1", "https://cdn.test/b.jpg"), now)

    pool = service._cluster_image_pool("group-1")

    assert sorted(p["url"] for p in pool) == [
        "https://cdn.test/a.jpg",
        "https://cdn.test/b.jpg",
    ]


def test_cluster_image_pool_excludes_rejected_images_from_member_clusters():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.story_clusters.insert_many(
        [
            {"cluster_id": "member-a"},
            {
                "cluster_id": "group-1",
                "is_group": True,
                "member_cluster_ids": ["member-a"],
            },
        ]
    )
    service = VideoPublishService(_pipeline(db), db)
    now = datetime.now(timezone.utc)
    service.cluster_images.upsert(
        _image("member-a", "h1", "https://cdn.test/a.jpg", usage_status="rejected"), now
    )

    assert service._cluster_image_pool("group-1") == []


def test_cluster_image_pool_for_an_unknown_cluster_id_falls_back_to_itself():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    service = VideoPublishService(_pipeline(db), db)

    assert service._cluster_image_pool("ghost") == []


def test_vimo_feasibility_estimate_is_none_when_no_vimo_client_is_configured():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    service = VideoPublishService(_pipeline(db), db)  # vimo_client=None

    assert service._vimo_feasibility_estimate({"story_plan_id": "cluster-1"}) is None


def test_vimo_feasibility_estimate_returns_the_estimate_when_a_vimo_client_is_set():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    pipeline = _pipeline(db)
    pipeline.vimo_client = SimpleNamespace(
        estimate_story_plan=lambda story_plan: {
            "feasible": False,
            "achievable_duration_seconds": 120,
            "shortfall_seconds": 480,
        }
    )
    service = VideoPublishService(pipeline, db)

    estimate = service._vimo_feasibility_estimate({"story_plan_id": "cluster-1"})

    assert estimate == {
        "feasible": False,
        "achievable_duration_seconds": 120,
        "shortfall_seconds": 480,
    }


def test_vimo_feasibility_estimate_fails_open_when_the_vimo_client_raises():
    # An unreachable/misconfigured vimo-ai, or one that hasn't shipped
    # POST /v1/story-plans/estimate yet, must not block build_preview's
    # existing local checks -- same fail-open precedent as
    # ScriptPlanner._effective_words_per_second.
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    pipeline = _pipeline(db)

    def _boom(story_plan):
        raise ConnectionError("vimo-ai unreachable")

    pipeline.vimo_client = SimpleNamespace(estimate_story_plan=_boom)
    service = VideoPublishService(pipeline, db)

    assert service._vimo_feasibility_estimate({"story_plan_id": "cluster-1"}) is None


def _generating_job(db, cluster_id, started):
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": cluster_id,
            "status": "GENERATING",
            "vimo_project_id": f"proj-{cluster_id}",
            "video_generation_id": f"gen-{cluster_id}",
            "video_started_at": started,
        }
    )


def _reconcile_service(db, monkeypatch):
    from repositories import VideoJobRepository

    pipeline = _pipeline(db)
    pipeline.video_jobs = VideoJobRepository(db)
    service = VideoPublishService(pipeline, db)
    attached = []
    monkeypatch.setattr(
        service, "continue_polling", lambda cid, pid, gid, **kw: attached.append(cid)
    )
    return service, attached


def test_reconcile_reattaches_poller_to_generating_job_without_one(monkeypatch):
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    _generating_job(db, "c1", now)
    service, attached = _reconcile_service(db, monkeypatch)

    counts = service.reconcile_generating(10800, now=now)

    assert counts == {"reattached": 1, "failed": 0}
    assert attached == ["c1"]


def test_reconcile_skips_job_with_live_poller(monkeypatch):
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    _generating_job(db, "c1", now)
    service, attached = _reconcile_service(db, monkeypatch)
    VideoPublishService._polling.add("c1")
    try:
        counts = service.reconcile_generating(10800, now=now)
    finally:
        VideoPublishService._polling.discard("c1")

    assert counts == {"reattached": 0, "failed": 0}
    assert attached == []


def test_reconcile_fails_job_past_the_hard_ceiling(monkeypatch):
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    _generating_job(db, "c1", now.replace(year=now.year - 1))
    service, attached = _reconcile_service(db, monkeypatch)

    counts = service.reconcile_generating(10800, now=now)

    assert counts == {"reattached": 0, "failed": 1}
    assert attached == []
    assert db.cluster_video_jobs.find_one({"cluster_id": "c1"})["status"] == "VIDEO_FAILED"


def test_poll_timeout_leaves_job_generating_for_the_reconciler(monkeypatch):
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    _generating_job(db, "c1", now)
    service, _ = _reconcile_service(db, monkeypatch)

    def slow_poll(project_id, on_update):
        raise TimeoutError("did not finish")

    service.vimo_client = SimpleNamespace(poll_video_project=slow_poll)

    service._run_poll("c1", "proj-c1", "gen-c1")

    assert db.cluster_video_jobs.find_one({"cluster_id": "c1"})["status"] == "GENERATING"
    assert "c1" not in VideoPublishService._polling
