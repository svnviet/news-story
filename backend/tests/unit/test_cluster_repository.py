from datetime import datetime, timedelta, timezone

import mongomock
from repositories import ClusterRepository

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
_SINCE = _NOW - timedelta(days=30)


def _cluster(cluster_id, status, category_id="thoi-su"):
    return {
        "cluster_id": cluster_id,
        "status": status,
        "category_id": category_id,
        "last_activity_at": _NOW,
    }


def test_find_closed_candidates_only_returns_closed_status():
    db = mongomock.MongoClient().db
    repository = ClusterRepository(db)
    repository.ensure_indexes()
    db.story_clusters.insert_many(
        [
            _cluster("developing", "developing"),
            _cluster("active", "active"),
            _cluster("closed", "closed"),
            _cluster("merged", "merged"),
        ]
    )

    results = repository.find_closed_candidates("thoi-su", _SINCE, 50)

    assert [r["cluster_id"] for r in results] == ["closed"]


def test_find_closed_candidates_respects_category_and_window():
    db = mongomock.MongoClient().db
    repository = ClusterRepository(db)
    repository.ensure_indexes()
    other_category = _cluster("other-category", "closed", category_id="the-thao")
    too_old = _cluster("too-old", "closed")
    too_old["last_activity_at"] = _SINCE - timedelta(days=1)
    db.story_clusters.insert_many(
        [_cluster("match", "closed"), other_category, too_old]
    )

    results = repository.find_closed_candidates("thoi-su", _SINCE, 50)

    assert [r["cluster_id"] for r in results] == ["match"]


def test_find_candidates_any_status_includes_every_live_status_but_excludes_merged():
    db = mongomock.MongoClient().db
    repository = ClusterRepository(db)
    repository.ensure_indexes()
    db.story_clusters.insert_many(
        [
            _cluster("developing", "developing"),
            _cluster("active", "active"),
            _cluster("closed", "closed"),
            _cluster("merged", "merged"),
        ]
    )

    results = repository.find_candidates_any_status("thoi-su", _SINCE, 50)

    assert sorted(r["cluster_id"] for r in results) == ["active", "closed", "developing"]


def test_find_candidates_any_status_respects_category_and_window():
    db = mongomock.MongoClient().db
    repository = ClusterRepository(db)
    repository.ensure_indexes()
    other_category = _cluster("other-category", "active", category_id="the-thao")
    too_old = _cluster("too-old", "active")
    too_old["last_activity_at"] = _SINCE - timedelta(days=1)
    db.story_clusters.insert_many([_cluster("match", "active"), other_category, too_old])

    results = repository.find_candidates_any_status("thoi-su", _SINCE, 50)

    assert [r["cluster_id"] for r in results] == ["match"]
