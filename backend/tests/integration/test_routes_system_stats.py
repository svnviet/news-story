"""Smoke test for api/routes_system_stats.py -- the System Stats dashboard
endpoint, separate from the editorial dashboard (test_routes_dashboard.py)."""

import mongomock
from repositories import ensure_indexes
from tests.api_client import build_test_client


def test_system_stats_returns_a_full_snapshot_shape():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.story_clusters.insert_one({"cluster_id": "a", "status": "developing"})
    client, _ = build_test_client(db)

    response = client.get("/story-intelligence/system-stats")

    assert response.status_code == 200
    body = response.json()
    assert body["clusters"]["total"] == 1
    assert body["clusters"]["by_status"] == {"developing": 1}
    for key in ("cluster_groups", "video_jobs", "publications", "auto_publish", "job_queues"):
        assert key in body
