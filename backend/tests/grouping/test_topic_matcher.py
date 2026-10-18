from datetime import datetime, timezone

from pipeline.grouping.topic_matcher import TopicMatcher


def _cluster(cluster_id, **overrides):
    base = {
        "cluster_id": cluster_id,
        "category_id": "xa-hoi",
        "status": "closed",
        "last_activity_at": datetime(2026, 9, 20, tzinfo=timezone.utc),
        "entities": {
            "people": ["Nạn nhân A"],
            "organizations": ["Công ty A"],
            "locations": ["Bình Dương"],
        },
        "candidate_tokens": ["tai", "nan", "lao", "dong"],
        "clustering": {"review_required": False},
    }
    base.update(overrides)
    return base


class FakeClusterRepository:
    def __init__(self, clusters):
        self._clusters = clusters

    def find_candidates_any_status(self, category_id, since, limit):
        return [
            c
            for c in self._clusters
            if c.get("category_id") == category_id and c.get("status") != "merged"
        ]


def test_matches_on_keyword_overlap_alone_even_with_disjoint_entities():
    seed = _cluster("seed", status="active")
    # A totally different workplace-accident event -- disjoint entities
    # (different victim/company/province) but the same theme keywords.
    other_event = _cluster(
        "other",
        status="closed",
        entities={
            "people": ["Nạn nhân B"],
            "organizations": ["Công ty B"],
            "locations": ["Đồng Nai"],
        },
    )
    matcher = TopicMatcher(FakeClusterRepository([seed, other_event]))

    results = matcher.find_candidates(seed)

    assert [r["cluster_id"] for r in results] == ["other"]
    assert results[0]["reason_codes"] == ["KEYWORD_OVERLAP"]


def test_excludes_candidates_with_entity_overlap_but_zero_keyword_overlap():
    seed = _cluster("seed", status="active")
    same_people_different_theme = _cluster(
        "different_theme",
        status="closed",
        candidate_tokens=["bong", "da", "world", "cup"],
    )
    matcher = TopicMatcher(FakeClusterRepository([seed, same_people_different_theme]))

    assert matcher.find_candidates(seed) == []


def test_excludes_itself():
    seed = _cluster("seed", status="active")
    matcher = TopicMatcher(FakeClusterRepository([seed]))

    assert matcher.find_candidates(seed) == []


def test_excludes_candidates_already_folded_into_a_group():
    seed = _cluster("seed", status="active")
    folded = _cluster("folded", folded_into_group_id="group_other")
    matcher = TopicMatcher(FakeClusterRepository([seed, folded]))

    assert matcher.find_candidates(seed) == []


def test_excludes_candidates_still_needing_review():
    seed = _cluster("seed", status="active")
    unreviewed = _cluster("unreviewed", clustering={"review_required": True})
    matcher = TopicMatcher(FakeClusterRepository([seed, unreviewed]))

    assert matcher.find_candidates(seed) == []


def test_excludes_synthetic_group_clusters():
    seed = _cluster("seed", status="active")
    synthetic = _cluster("group_other", is_group=True)
    matcher = TopicMatcher(FakeClusterRepository([seed, synthetic]))

    assert matcher.find_candidates(seed) == []


def test_excludes_low_overlap_candidates_below_threshold():
    seed = _cluster("seed", status="active")
    weak = _cluster("weak", candidate_tokens=["tai", "xyz", "abc", "def"])
    matcher = TopicMatcher(FakeClusterRepository([seed, weak]))

    # "tai" alone out of 4+4-1=7 union tokens is well below
    # TOPIC_MATCH_THRESHOLD's default 0.20.
    assert matcher.find_candidates(seed) == []
