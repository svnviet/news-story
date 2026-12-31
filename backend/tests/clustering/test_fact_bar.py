from pipeline.clustering.cluster_service import ClusterService


def test_a_member_scoring_exactly_the_fact_bar_keeps_its_facts():
    threshold = ClusterService._size_scaled_merge_threshold(6)
    scores = {"a": 0.9, "b": 0.8, "c": 0.75, "d": 0.6}
    disabled, bar, _ = ClusterService.select_fact_members(scores, 6, threshold)
    assert (threshold, bar) == (0.55, 0.6)
    assert "d" not in disabled
