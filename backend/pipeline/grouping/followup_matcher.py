"""Flags a cluster as a possible resurfacing of an earlier, already-
CLOSED cluster -- e.g. a story that gets follow-up coverage weeks/months
after its own cluster went quiet and auto-closed (see
pipeline/clustering/cluster_service.py's close_inactive_clusters).
Nothing else in the pipeline ever compares a cluster against closed ones
(ClusterRepository.find_candidates, used by both clustering and
ClusterGroupMatcher, hardcodes status in {developing, active}), so
without this a resurfacing real-world event looks brand new and can get
re-scripted/re-published as if it were never covered before.

Deliberately signal-only: FollowupMatcher.find_candidates never merges,
blocks, or rewrites anything by itself -- see
GroupProposalWorker._flag_followups, which stores its result as
`possible_followup_of` on the new cluster's own document for a human to
see and decide on via the dashboard. Same weighted entity+keyword Jaccard
as ClusterGroupMatcher (same-event identity still matters here -- this is
the SAME event, just much later), scored against FollowupMatcher's own
threshold/window since a multi-month+ gap lets entity sets drift (new
officials quoted, locations rephrased) more than same-day coverage does."""

from datetime import timedelta

from settings.config import (
    FOLLOWUP_MATCH_THRESHOLD,
    FOLLOWUP_MAX_CANDIDATES,
    FOLLOWUP_WINDOW_DAYS,
)

from .cluster_matcher import ENTITY_WEIGHT, KEYWORD_WEIGHT
from .matching_utils import identity_tokens, jaccard, keyword_tokens


class FollowupMatcher:
    def __init__(self, cluster_repository):
        self.clusters = cluster_repository

    def find_candidates(self, seed_cluster: dict) -> list[dict]:
        """Closed clusters in the same category, active within
        FOLLOWUP_WINDOW_DAYS of the seed, ranked by the same entity/
        keyword overlap ClusterGroupMatcher uses for same-event matching.
        Each result is {"cluster_id", "score", "reason_codes"}; only
        candidates clearing FOLLOWUP_MATCH_THRESHOLD are returned, highest
        score first."""
        since = seed_cluster["last_activity_at"] - timedelta(days=FOLLOWUP_WINDOW_DAYS)
        pool = self.clusters.find_closed_candidates(
            seed_cluster.get("category_id"), since, FOLLOWUP_MAX_CANDIDATES
        )
        seed_entities = identity_tokens(seed_cluster)
        seed_keywords = keyword_tokens(seed_cluster)

        matches = []
        for candidate in pool:
            if candidate["cluster_id"] == seed_cluster["cluster_id"]:
                continue
            # Same exclusion guards as ClusterGroupMatcher -- a group's own
            # synthetic cluster, or one already folded into a group, isn't
            # a meaningful "earlier occurrence" to flag against; a cluster
            # still awaiting clustering review hasn't been confirmed as a
            # real distinct event yet either.
            if candidate.get("folded_into_group_id"):
                continue
            if (candidate.get("clustering") or {}).get("review_required"):
                continue
            if candidate.get("is_group"):
                continue

            entity_score = jaccard(seed_entities, identity_tokens(candidate))
            keyword_score = jaccard(seed_keywords, keyword_tokens(candidate))
            score = round(
                ENTITY_WEIGHT * entity_score + KEYWORD_WEIGHT * keyword_score, 4
            )
            if score < FOLLOWUP_MATCH_THRESHOLD:
                continue

            reason_codes = []
            if entity_score > 0:
                reason_codes.append("ENTITY_OVERLAP")
            if keyword_score > 0:
                reason_codes.append("KEYWORD_OVERLAP")
            matches.append(
                {
                    "cluster_id": candidate["cluster_id"],
                    "score": score,
                    "reason_codes": reason_codes,
                }
            )

        matches.sort(key=lambda match: match["score"], reverse=True)
        return matches
