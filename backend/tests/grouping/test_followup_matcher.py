from datetime import datetime, timezone

from pipeline.grouping.followup_matcher import FollowupMatcher


def _cluster(cluster_id, **overrides):
    base = {
        "cluster_id": cluster_id,
        "category_id": "xa-hoi",
        "status": "closed",
        "last_activity_at": datetime(2026, 9, 20, tzinfo=timezone.utc),
        "entities": {
            "people": [],
            "organizations": ["Công viên Lê Thị Riêng"],
            "locations": ["Quận 10"],
        },
        "candidate_tokens": ["hai", "cot", "liet", "si", "764"],
        "clustering": {"review_required": False},
    }
    base.update(overrides)
    return base


class FakeClusterRepository:
    def __init__(self, clusters):
        self._clusters = clusters

    def find_closed_candidates(self, category_id, since, limit):
        return [
            c
            for c in self._clusters
            if c.get("category_id") == category_id and c.get("status") == "closed"
        ]


def test_flags_a_closed_cluster_above_threshold_as_a_possible_earlier_occurrence():
    seed = _cluster("new", status="developing")
    old = _cluster("old")
    matcher = FollowupMatcher(FakeClusterRepository([seed, old]))

    results = matcher.find_candidates(seed)

    assert [r["cluster_id"] for r in results] == ["old"]
    assert results[0]["score"] > 0
    assert "ENTITY_OVERLAP" in results[0]["reason_codes"]
    assert "KEYWORD_OVERLAP" in results[0]["reason_codes"]


def test_excludes_itself_even_when_the_seed_is_itself_closed():
    # A closed seed would otherwise be returned by find_closed_candidates
    # (same category, status="closed") -- the matcher must still drop it
    # via its own cluster_id check.
    seed = _cluster("seed", status="closed")
    matcher = FollowupMatcher(FakeClusterRepository([seed]))

    assert matcher.find_candidates(seed) == []


def test_excludes_candidates_already_folded_into_a_group():
    seed = _cluster("seed", status="developing")
    folded = _cluster("folded", folded_into_group_id="group_other")
    matcher = FollowupMatcher(FakeClusterRepository([seed, folded]))

    assert matcher.find_candidates(seed) == []


def test_excludes_candidates_still_needing_review():
    seed = _cluster("seed", status="developing")
    unreviewed = _cluster("unreviewed", clustering={"review_required": True})
    matcher = FollowupMatcher(FakeClusterRepository([seed, unreviewed]))

    assert matcher.find_candidates(seed) == []


def test_excludes_synthetic_group_clusters():
    seed = _cluster("seed", status="developing")
    synthetic = _cluster("group_other", is_group=True)
    matcher = FollowupMatcher(FakeClusterRepository([seed, synthetic]))

    assert matcher.find_candidates(seed) == []


def test_excludes_low_overlap_candidates_below_threshold():
    seed = _cluster("seed", status="developing")
    unrelated = _cluster(
        "unrelated",
        entities={"people": [], "organizations": ["Người Khác"], "locations": []},
        candidate_tokens=["bong", "da", "world", "cup"],
    )
    matcher = FollowupMatcher(FakeClusterRepository([seed, unrelated]))

    assert matcher.find_candidates(seed) == []
