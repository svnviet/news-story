"""Finds OTHER, genuinely DIFFERENT real-world events that share a common
theme with a seed cluster (e.g. several distinct workplace-accident
stories, several distinct corruption cases) -- unlike ClusterMatcher
(same event, entity+keyword Jaccard) or FollowupMatcher (same event,
later era), this deliberately drops the entity component: two different
events sharing a theme should NOT be expected to share people/
organizations/locations, only recurring keyword/candidate_tokens
vocabulary. Lower threshold than same-event matching, and expected to be
noisier by design -- see GroupProposalWorker._propose_topic_groups, which
proposes a "topic_series" cluster_groups doc from a match here but never
auto-resolves it the way qna-news.yaml's content-sufficiency gate
auto-resolves a same-event proposal. A human must Approve/Reject it via
the existing /cluster-groups review UI before anything materializes."""

from datetime import timedelta

from settings.config import (
    TOPIC_MATCH_THRESHOLD,
    TOPIC_MAX_CANDIDATES,
    TOPIC_WINDOW_DAYS,
)

from .matching_utils import jaccard, keyword_tokens


class TopicMatcher:
    def __init__(self, cluster_repository):
        self.clusters = cluster_repository

    def find_candidates(self, seed_cluster: dict) -> list[dict]:
        """Clusters of any status in the same category, active within
        TOPIC_WINDOW_DAYS of the seed, ranked by keyword/candidate_tokens
        overlap alone. Each result is
        {"cluster_id", "score", "reason_codes"}; only candidates clearing
        TOPIC_MATCH_THRESHOLD are returned, highest score first."""
        since = seed_cluster["last_activity_at"] - timedelta(days=TOPIC_WINDOW_DAYS)
        pool = self.clusters.find_candidates_any_status(
            seed_cluster.get("category_id"), since, TOPIC_MAX_CANDIDATES
        )
        seed_keywords = keyword_tokens(seed_cluster)

        matches = []
        for candidate in pool:
            if candidate["cluster_id"] == seed_cluster["cluster_id"]:
                continue
            if candidate.get("folded_into_group_id"):
                continue
            if (candidate.get("clustering") or {}).get("review_required"):
                continue
            if candidate.get("is_group"):
                continue

            keyword_score = jaccard(seed_keywords, keyword_tokens(candidate))
            if keyword_score < TOPIC_MATCH_THRESHOLD:
                continue

            matches.append(
                {
                    "cluster_id": candidate["cluster_id"],
                    "score": round(keyword_score, 4),
                    "reason_codes": ["KEYWORD_OVERLAP"],
                }
            )

        matches.sort(key=lambda match: match["score"], reverse=True)
        return matches
