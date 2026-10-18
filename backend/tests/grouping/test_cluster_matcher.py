from datetime import datetime, timezone

from pipeline.grouping.cluster_matcher import ClusterGroupMatcher, group_fit_score


def _cluster(cluster_id, **overrides):
    base = {
        "cluster_id": cluster_id,
        "category_id": "thoi-su",
        "last_activity_at": datetime(2026, 9, 20, tzinfo=timezone.utc),
        "entities": {
            "people": ["Nguyễn Tiến Thảo"],
            "organizations": ["Bộ Giáo dục và Đào tạo"],
            "locations": [],
        },
        "candidate_tokens": ["tuyen", "sinh", "dai", "hoc", "2027"],
        "clustering": {"review_required": False},
    }
    base.update(overrides)
    return base


class FakeClusterRepository:
    def __init__(self, clusters):
        self._clusters = clusters

    def find_candidates(self, category_id, since, limit):
        return [c for c in self._clusters if c.get("category_id") == category_id]


def test_finds_high_overlap_cluster_above_threshold():
    seed = _cluster("seed")
    good_match = _cluster(
        "match", candidate_tokens=["tuyen", "sinh", "dai", "hoc", "2028"]
    )
    matcher = ClusterGroupMatcher(FakeClusterRepository([seed, good_match]))

    results = matcher.find_candidates(seed)

    assert [r["cluster_id"] for r in results] == ["match"]
    assert results[0]["score"] > 0
    assert "ENTITY_OVERLAP" in results[0]["reason_codes"]
    assert "KEYWORD_OVERLAP" in results[0]["reason_codes"]


def test_excludes_itself_from_candidates():
    seed = _cluster("seed")
    matcher = ClusterGroupMatcher(FakeClusterRepository([seed]))

    assert matcher.find_candidates(seed) == []


def test_excludes_clusters_already_folded_into_another_group():
    seed = _cluster("seed")
    folded = _cluster("folded", folded_into_group_id="group_other")
    matcher = ClusterGroupMatcher(FakeClusterRepository([seed, folded]))

    assert matcher.find_candidates(seed) == []


def test_excludes_clusters_still_needing_review():
    seed = _cluster("seed")
    unreviewed = _cluster("unreviewed", clustering={"review_required": True})
    matcher = ClusterGroupMatcher(FakeClusterRepository([seed, unreviewed]))

    assert matcher.find_candidates(seed) == []


def test_excludes_another_groups_own_synthetic_cluster():
    seed = _cluster("seed")
    synthetic = _cluster("group_other", is_group=True)
    matcher = ClusterGroupMatcher(FakeClusterRepository([seed, synthetic]))

    assert matcher.find_candidates(seed) == []


def test_excludes_low_overlap_candidates_below_threshold():
    seed = _cluster("seed")
    unrelated = _cluster(
        "unrelated",
        entities={"people": ["Người Khác"], "organizations": [], "locations": []},
        candidate_tokens=["bong", "da", "world", "cup"],
    )
    matcher = ClusterGroupMatcher(FakeClusterRepository([seed, unrelated]))

    assert matcher.find_candidates(seed) == []


def test_results_are_sorted_by_score_descending():
    seed = _cluster("seed")
    # Same entities as seed (full entity overlap) but no keyword overlap at
    # all -- scores lower than strong_match (full entity + partial keyword
    # overlap) while still clearing GROUP_MATCH_THRESHOLD on entity alone.
    weak_match = _cluster("weak", candidate_tokens=["khac", "hoan", "toan", "abc", "xyz"])
    strong_match = _cluster(
        "strong", candidate_tokens=["tuyen", "sinh", "dai", "hoc", "2028"]
    )
    matcher = ClusterGroupMatcher(FakeClusterRepository([seed, weak_match, strong_match]))

    results = matcher.find_candidates(seed)

    assert [r["cluster_id"] for r in results] == ["strong", "weak"]


def test_group_fit_score_is_high_when_member_overlaps_the_rest_of_the_group():
    member = _cluster("a")
    other_members = [_cluster("b"), _cluster("c", entities={"people": [], "organizations": [], "locations": []})]

    assert group_fit_score(member, other_members) > 0


def test_group_fit_score_is_zero_for_an_unrelated_member():
    member = _cluster(
        "outlier",
        entities={"people": ["Người Khác"], "organizations": [], "locations": []},
        candidate_tokens=["bong", "da", "world", "cup"],
    )
    other_members = [_cluster("b"), _cluster("c")]

    assert group_fit_score(member, other_members) == 0.0


def test_group_fit_score_is_perfect_for_a_lone_member():
    assert group_fit_score(_cluster("solo"), []) == 1.0
