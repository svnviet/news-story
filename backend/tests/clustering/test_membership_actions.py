from datetime import datetime, timedelta, timezone

import mongomock
import pytest
from pipeline.clustering.cluster_service import ClusterService
from repositories import (
    ClusteringFeedbackRepository,
    ClusterRepository,
    MembershipRepository,
    SourceItemRepository,
    ensure_indexes,
)
from repositories.membership_repository import (
    MembershipRepository as _MembershipRepositoryDirect,
)
from settings.exceptions import SourceItemNotFound


SHARED = ("Văn phòng Chính phủ cho biết phiên họp tập trung bàn việc giải ngân vốn đầu tư công của cả nước. "
          "Các bộ ngành được yêu cầu báo cáo tiến độ từng dự án trọng điểm trước ngày cuối cùng của tháng.")


def _insert_items(db, articles):
    for identifier, source, title, published_at in articles:
        db.source_items.insert_one(
            {
                "_id": identifier,
                "source_item_key": identifier,
                "source_id": source,
                "canonical_url": f"https://example.test/{identifier}",
                "title_raw": title,
                "summary_raw": SHARED if title.startswith("Thủ tướng") else "Ngành giao thông thông tin về sân bay.",
                "category_id": "thoi-su",
                "published_at": published_at,
            }
        )


def _service(db, feedback_db=None):
    sources, clusters, memberships = (
        SourceItemRepository(db),
        ClusterRepository(db),
        MembershipRepository(db),
    )
    feedback = (
        ClusteringFeedbackRepository(feedback_db) if feedback_db is not None else None
    )
    return ClusterService(sources, clusters, memberships, clustering_feedback=feedback)


def test_idempotent_processing_refreshes_category_changed_by_news_collection():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    _insert_items(
        db,
        [("a", "dantri", "Ba nhà khoa học được TIME vinh danh", now)],
    )
    service = _service(db)
    first = service.process_source_item("a")
    db.source_items.update_one(
        {"_id": "a"}, {"$set": {"category_id": "cong-nghe"}}
    )

    second = service.process_source_item("a")

    assert second["idempotent"] is True
    assert second["cluster_id"] == first["cluster_id"]
    assert db.story_clusters.find_one({"cluster_id": first["cluster_id"]})[
        "category_id"
    ] == "cong-nghe"


def test_membership_repository_remove_deactivates_without_reassigning():
    db = mongomock.MongoClient().db
    repo = _MembershipRepositoryDirect(db)
    now = datetime.now(timezone.utc)
    db.cluster_memberships.insert_one(
        {
            "cluster_id": "c1",
            "source_item_id": "a",
            "source_id": "vnexpress",
            "similarity_score": 1.0,
            "assignment_method": "automatic",
            "assignment_status": "active",
            "active": True,
            "assigned_at": now,
            "removed_at": None,
        }
    )

    removed = repo.remove("a")

    assert removed["cluster_id"] == "c1"
    stored = db.cluster_memberships.find_one({"source_item_id": "a"})
    assert stored["active"] is False
    assert stored["removal_reason"] == "manual-removed"
    assert stored["removed_at"] is not None
    # No new membership was created -- unlike move(), remove() never reassigns.
    assert db.cluster_memberships.count_documents({}) == 1


def test_membership_repository_remove_is_noop_when_no_active_membership():
    db = mongomock.MongoClient().db
    repo = _MembershipRepositoryDirect(db)
    assert repo.remove("missing") is None


def test_remove_item_from_cluster_raises_when_item_not_in_any_cluster():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    service = _service(db)
    with pytest.raises(SourceItemNotFound):
        service.remove_item_from_cluster("missing")


def test_remove_item_from_cluster_deactivates_and_logs_negative_feedback_pair():
    db = mongomock.MongoClient().db
    feedback_db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    _insert_items(
        db,
        [
            (
                "a",
                "vnexpress",
                "Thủ tướng Phạm Minh Chính chủ trì phiên họp Chính phủ",
                now,
            ),
            (
                "b",
                "tuoitre",
                "Thủ tướng Phạm Minh Chính yêu cầu đẩy nhanh giải ngân",
                now + timedelta(minutes=45),
            ),
        ],
    )
    service = _service(db, feedback_db)
    first = service.process_source_item("a")
    second = service.process_source_item("b")
    assert first["cluster_id"] == second["cluster_id"]
    cluster_id = first["cluster_id"]

    service.remove_item_from_cluster("a")

    membership_a = db.cluster_memberships.find_one({"source_item_id": "a"})
    assert membership_a["active"] is False
    assert membership_a["removal_reason"] == "manual-removed"
    assert (
        db.cluster_memberships.count_documents(
            {"cluster_id": cluster_id, "active": True}
        )
        == 1
    )
    assert db.story_clusters.find_one({"cluster_id": cluster_id})["source_count"] == 1

    pairs = list(
        feedback_db.clustering_training_pairs.find({"action": "manual-remove"})
    )
    assert len(pairs) == 1
    assert pairs[0]["item_id"] == "a"
    assert pairs[0]["member_id"] == "b"
    assert pairs[0]["label"] is False
    assert pairs[0]["similarity_version"] == "clustering-similarity-v1"
    assert "score" in pairs[0]["features"]
    assert "title_tfidf_similarity" in pairs[0]["features"]
    # Never mixed into the operational database.
    assert db.clustering_training_pairs.count_documents({}) == 0


def test_move_item_between_clusters_logs_positive_feedback_pair():
    db = mongomock.MongoClient().db
    feedback_db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    _insert_items(
        db,
        [
            (
                "a",
                "vnexpress",
                "Thủ tướng Phạm Minh Chính chủ trì phiên họp Chính phủ",
                now,
            ),
            (
                "c",
                "dantri",
                "Bộ Giao thông công bố kế hoạch nâng cấp sân bay",
                now + timedelta(hours=2),
            ),
        ],
    )
    service = _service(db, feedback_db)
    first = service.process_source_item("a")
    other = service.process_source_item("c")
    assert other["cluster_id"] != first["cluster_id"]
    target_cluster_id = first["cluster_id"]

    service.move_item_between_clusters("c", target_cluster_id)

    membership_c = db.cluster_memberships.find_one(
        {"source_item_id": "c", "active": True}
    )
    assert membership_c["cluster_id"] == target_cluster_id
    assert membership_c["assignment_method"] == "manual-move-v3"

    pairs = list(feedback_db.clustering_training_pairs.find({"action": "manual-add"}))
    assert len(pairs) == 1
    assert pairs[0]["item_id"] == "c"
    assert pairs[0]["member_id"] == "a"
    assert pairs[0]["label"] is True


def test_manual_actions_are_safe_without_a_feedback_repository():
    """clustering_feedback defaults to None -- existing call sites/tests that
    build ClusterService without one must keep working unchanged."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    _insert_items(
        db,
        [
            (
                "a",
                "vnexpress",
                "Thủ tướng Phạm Minh Chính chủ trì phiên họp Chính phủ",
                now,
            )
        ],
    )
    service = _service(db)
    result = service.process_source_item("a")

    service.remove_item_from_cluster("a")

    assert db.cluster_memberships.find_one({"source_item_id": "a"})["active"] is False
    # recalculate_cluster_metadata() is a no-op on an empty cluster (pipeline/clustering/cluster_service.py:206-208,
    # pre-existing behavior, not something this change alters) -- the cluster doc's stale
    # source_count is not the source of truth here, active membership is.
    assert (
        db.cluster_memberships.count_documents(
            {"cluster_id": result["cluster_id"], "active": True}
        )
        == 0
    )
