from datetime import datetime, timezone

import mongomock
from repositories import ClusterGroupRepository

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _group(group_id, status, group_type, member_cluster_ids):
    return {
        "group_id": group_id,
        "status": status,
        "group_type": group_type,
        "member_cluster_ids": member_cluster_ids,
        "created_at": _NOW,
    }


def test_list_filters_by_group_type():
    db = mongomock.MongoClient().db
    repository = ClusterGroupRepository(db)
    repository.ensure_indexes()
    db.cluster_groups.insert_many(
        [
            _group("same", "proposed", "same_event", ["a"]),
            _group("topic", "proposed", "topic_series", ["b"]),
        ]
    )

    assert [g["group_id"] for g in repository.list(group_type="topic_series")] == ["topic"]


def test_list_with_group_type_same_event_also_matches_a_document_missing_the_field():
    db = mongomock.MongoClient().db
    repository = ClusterGroupRepository(db)
    repository.ensure_indexes()
    legacy = {
        "group_id": "legacy",
        "status": "proposed",
        "member_cluster_ids": ["a"],
        "created_at": _NOW,
    }  # no group_type -- created before this field existed
    db.cluster_groups.insert_many([legacy, _group("topic", "proposed", "topic_series", ["b"])])

    results = repository.list(group_type="same_event")

    assert [g["group_id"] for g in results] == ["legacy"]


def test_list_with_no_group_type_returns_every_type():
    db = mongomock.MongoClient().db
    repository = ClusterGroupRepository(db)
    repository.ensure_indexes()
    db.cluster_groups.insert_many(
        [
            _group("same", "proposed", "same_event", ["a"]),
            _group("topic", "proposed", "topic_series", ["b"]),
        ]
    )

    results = repository.list()

    assert sorted(g["group_id"] for g in results) == ["same", "topic"]


def test_find_active_for_cluster_scopes_the_lock_to_one_group_type():
    db = mongomock.MongoClient().db
    repository = ClusterGroupRepository(db)
    repository.ensure_indexes()
    db.cluster_groups.insert_one(_group("same", "proposed", "same_event", ["shared"]))

    # A cluster already a same_event member is still free for topic_series.
    assert repository.find_active_for_cluster("shared", group_type="topic_series") is None
    assert repository.find_active_for_cluster("shared", group_type="same_event") is not None


def test_find_active_for_cluster_with_no_group_type_checks_every_type():
    db = mongomock.MongoClient().db
    repository = ClusterGroupRepository(db)
    repository.ensure_indexes()
    db.cluster_groups.insert_one(_group("topic", "proposed", "topic_series", ["x"]))

    assert repository.find_active_for_cluster("x") is not None


def test_find_active_for_cluster_ignores_a_rejected_group():
    db = mongomock.MongoClient().db
    repository = ClusterGroupRepository(db)
    repository.ensure_indexes()
    db.cluster_groups.insert_one(_group("rejected", "rejected", "topic_series", ["x"]))

    assert repository.find_active_for_cluster("x", group_type="topic_series") is None
