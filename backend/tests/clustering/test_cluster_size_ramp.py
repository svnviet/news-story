"""CLUSTER_SIZE_RAMP_* (settings/config.py): AUTO_MERGE_THRESHOLD rises as a
cluster grows past CLUSTER_SIZE_RAMP_START_COUNT members, so a same-day
"roundup" cluster (many articles sharing generic occasion phrasing) can't
keep absorbing unrelated members purely on shared-boilerplate similarity
once it's already large -- see the motivating case referenced in
settings/config.py (cluster 05009bf1: 50 unrelated articles, avg pairwise
0.56, all comfortably above the flat 0.52 bar)."""

from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from pipeline.clustering.cluster_service import ClusterService
from pipeline.clustering.similarity_calculator import SimilarityResult
from repositories import ClusterRepository, MembershipRepository, SourceItemRepository, ensure_indexes
from settings.config import AUTO_MERGE_THRESHOLD, CLUSTER_SIZE_RAMP_START_COUNT


def _service(db):
    return ClusterService(SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db))


def _insert_items(db, count):
    now = datetime.now(timezone.utc)
    for i in range(count):
        db.source_items.insert_one(
            {
                "_id": f"item-{i}",
                "source_item_key": f"item-{i}",
                "source_id": "vnexpress",
                "canonical_url": f"https://example.test/item-{i}",
                "title_raw": f"Bài viết số {i}",
                "summary_raw": "Nội dung tóm tắt.",
                "category_id": "thoi-su",
                "published_at": now + timedelta(minutes=i),
            }
        )


def _seed_cluster_with_members(db, service, count):
    _insert_items(db, count)
    db.story_clusters.insert_one(
        {
            "cluster_id": "cluster-1",
            "canonical_title": "Bài viết số 0",
            "status": "developing",
            "representative_item_id": "item-0",
        }
    )
    for i in range(count):
        service.add_item_to_cluster("cluster-1", f"item-{i}", 1.0, "automatic")


def _fixed_result(score):
    return SimilarityResult(
        score=score,
        title_tfidf_similarity=score,
        title_char_similarity=score,
        context_similarity=score,
        content_similarity=score,
        subject_similarity=score,
        entity_similarity=score,
        keyword_similarity=score,
        category_similarity=score,
        time_similarity=score,
        shared_topic_phrases=[],
        reason_codes=["TITLE_MATCH"],
        contradictions=[],
        auto_merge_eligible=True,
    )


def test_size_scaled_merge_threshold_flat_below_ramp_start():
    assert ClusterService._size_scaled_merge_threshold(CLUSTER_SIZE_RAMP_START_COUNT - 1) == AUTO_MERGE_THRESHOLD


def test_size_scaled_merge_threshold_rises_with_member_count():
    at_start = ClusterService._size_scaled_merge_threshold(CLUSTER_SIZE_RAMP_START_COUNT)
    ten_more = ClusterService._size_scaled_merge_threshold(CLUSTER_SIZE_RAMP_START_COUNT + 10)
    assert at_start > AUTO_MERGE_THRESHOLD
    assert ten_more > at_start


def test_size_scaled_merge_threshold_caps_at_max():
    from settings.config import CLUSTER_SIZE_RAMP_MAX

    assert ClusterService._size_scaled_merge_threshold(10_000) == CLUSTER_SIZE_RAMP_MAX


def test_evaluate_cluster_flags_unsupported_once_ramp_exceeds_a_borderline_score(monkeypatch):
    """A pairwise score of 0.55 clears the flat AUTO_MERGE_THRESHOLD (0.52)
    but not the ramped threshold once the cluster is large enough -- exactly
    the boilerplate-similarity trap the ramp exists to catch."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    service = _service(db)
    borderline_score = 0.55
    assert borderline_score >= AUTO_MERGE_THRESHOLD

    member_count = CLUSTER_SIZE_RAMP_START_COUNT + 2
    ramped_threshold = ClusterService._size_scaled_merge_threshold(member_count)
    assert borderline_score < ramped_threshold, "test fixture assumption: pick a score the ramp actually rejects"

    _seed_cluster_with_members(db, service, member_count)
    monkeypatch.setattr(service.similarity, "calculate", lambda left, right: _fixed_result(borderline_score))

    result = service.evaluate_cluster("cluster-1")

    assert result["review_required"] is True
    assert "UNSUPPORTED_CLUSTER_MEMBERS" in result["reason_codes"]
    assert len(result["unsupported_source_item_ids"]) == member_count


def test_evaluate_cluster_same_borderline_score_passes_below_ramp_start(monkeypatch):
    """The same 0.55 score is fine for a small cluster -- the ramp only
    kicks in once member_count reaches CLUSTER_SIZE_RAMP_START_COUNT."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    service = _service(db)
    borderline_score = 0.55
    member_count = CLUSTER_SIZE_RAMP_START_COUNT - 1

    _seed_cluster_with_members(db, service, member_count)
    monkeypatch.setattr(service.similarity, "calculate", lambda left, right: _fixed_result(borderline_score))

    result = service.evaluate_cluster("cluster-1")

    assert result["review_required"] is False
    assert result["unsupported_source_item_ids"] == []
