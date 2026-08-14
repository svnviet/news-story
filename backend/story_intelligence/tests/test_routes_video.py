"""Smoke tests for api/routes_video.py -- previously untested (see the
refactor plan's testability findings). External vimo-ai/yb-integration
calls are monkeypatched; background threads are made synchronous so
assertions can run immediately after the request completes."""

from datetime import datetime, timezone

import mongomock

from story_intelligence.api import routes_video
from story_intelligence.repositories import ensure_indexes
from story_intelligence.video import vimo_client, yb_client

from .api_client import build_test_client


class _SyncThread:
    """threading.Thread stand-in that runs its target immediately, so
    background-poll closures finish before the test asserts on their result."""

    def __init__(self, target, args=(), daemon=None):
        self._target, self._args = target, args

    def start(self):
        self._target(*self._args)


def _seeded_cluster(db):
    now = datetime.now(timezone.utc)
    db.source_items.insert_one({"_id": "a", "source_id": "vnexpress", "title_raw": "Hà Nội tạm đóng tuyến đường X"})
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


def test_get_video_job_returns_null_when_missing():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, _ = build_test_client(db)

    response = client.get("/story-intelligence/clusters/cluster-1/video")

    assert response.status_code == 200
    assert response.json() is None


def test_preview_story_plan_stores_draft(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    _seeded_cluster(db)
    client, _ = build_test_client(db)

    response = client.post("/story-intelligence/clusters/cluster-1/video/preview")

    assert response.status_code == 200
    assert response.json()["status"] == "DRAFT"
    assert db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})["status"] == "DRAFT"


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
    client, _ = build_test_client(db)

    monkeypatch.setattr(routes_video.threading, "Thread", _SyncThread)
    monkeypatch.setattr(vimo_client, "create_video_project", lambda plan, cluster_id: "vimo-project-1")

    def fake_poll(project_id, on_update):
        project = {"status": "COMPLETED", "current_stage": "DONE", "stage_runs": []}
        on_update(project)
        return project

    monkeypatch.setattr(vimo_client, "poll_video_project", fake_poll)
    monkeypatch.setattr(
        vimo_client,
        "get_output",
        lambda project_id: {"videoUri": "/tmp/video.mp4", "contentHash": "abc123", "fileSize": 1024, "durationMs": 15000},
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
    client, _ = build_test_client(db)

    def raise_error(plan, cluster_id):
        raise RuntimeError("vimo-ai unreachable")

    monkeypatch.setattr(vimo_client, "create_video_project", raise_error)

    response = client.post("/story-intelligence/clusters/cluster-1/video/create")

    assert response.status_code == 502
    assert db.cluster_video_jobs.count_documents({"cluster_id": "cluster-1", "status": "GENERATING"}) == 0


def test_list_channels_returns_yb_client_result(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, _ = build_test_client(db)
    monkeypatch.setattr(yb_client, "list_active_channels", lambda: [{"channel_id": "c1", "name": "Kênh 1"}])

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
    client, _ = build_test_client(db)

    monkeypatch.setattr(routes_video.threading, "Thread", _SyncThread)
    monkeypatch.setattr(
        yb_client,
        "publish",
        lambda cluster_id, project_id, headline, path, checksum, size, duration, channel_id=None: "yb-job-1",
    )

    def fake_poll(job_id, on_update):
        result = {"status": "PUBLISHED", "published_video": {"youtube_url": "https://youtube.com/watch?v=abc"}}
        on_update(result)
        return result

    monkeypatch.setattr(yb_client, "poll_publication_job", fake_poll)

    response = client.post("/story-intelligence/clusters/cluster-1/video/upload-youtube")

    assert response.status_code == 200
    assert response.json()["status"] == "UPLOADING"
    job = db.cluster_video_jobs.find_one({"cluster_id": "cluster-1"})
    assert job["status"] == "PUBLISHED"
    assert job["youtube_url"] == "https://youtube.com/watch?v=abc"


def test_upload_youtube_409_when_not_ready():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, _ = build_test_client(db)

    response = client.post("/story-intelligence/clusters/cluster-1/video/upload-youtube")

    assert response.status_code == 409
