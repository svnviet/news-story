"""Finds other open clusters that likely describe the same real-world event
as a given seed cluster -- candidates for ClusterGroupingService to propose
as a group, whose merged fact sheet (see group_materializer.py) can support
a long-form video that the seed cluster alone doesn't have enough material
for (e.g. a multi-day developing story split across several clusters
because each day's coverage didn't clear clustering's own similarity bar
against the earlier days).

Deliberately NOT the same algorithm as
pipeline/clustering/similarity_calculator.py: that scores one new ARTICLE
against a cluster's member articles (title/content/entity/time, see
ClusterService.find_matching_cluster). By the time two clusters already
exist, there is no longer a single article to compare -- only each
cluster's own recomputed rollup (ClusterService.recalculate_cluster_metadata).
This scores those rollups against each other instead: entity overlap
(people/organizations/locations) and keyword/candidate_tokens overlap,
each a plain Jaccard index.

False positives are expected and intentional to allow here (e.g. two
unrelated stories that happen to mention the same minister) -- that's why
ClusterGroupingService treats this as a human-reviewed proposal, never an
automatic merge."""

from datetime import timedelta

from settings.config import (
    GROUP_MATCH_THRESHOLD,
    GROUP_MAX_CANDIDATES,
    GROUP_WINDOW_DAYS,
)

ENTITY_WEIGHT = 0.6
KEYWORD_WEIGHT = 0.4


def _entity_tokens(cluster: dict) -> set[str]:
    entities = cluster.get("entities") or {}
    return {
        token.casefold()
        for bucket in (
            entities.get("people"),
            entities.get("organizations"),
            entities.get("locations"),
        )
        for token in (bucket or [])
    }


def _keyword_tokens(cluster: dict) -> set[str]:
    return {token.casefold() for token in (cluster.get("candidate_tokens") or [])}


def _jaccard(left: set, right: set) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


class ClusterGroupMatcher:
    def __init__(self, cluster_repository):
        self.clusters = cluster_repository

    def find_candidates(self, seed_cluster: dict) -> list[dict]:
        """Other open, reviewed clusters in the same category, active
        within GROUP_WINDOW_DAYS of the seed, ranked by entity/keyword
        overlap with it. Each result is
        {"cluster_id", "score", "reason_codes"}; only candidates clearing
        GROUP_MATCH_THRESHOLD are returned, highest score first."""
        since = seed_cluster["last_activity_at"] - timedelta(days=GROUP_WINDOW_DAYS)
        pool = self.clusters.find_candidates(
            seed_cluster.get("category_id"), since, GROUP_MAX_CANDIDATES
        )
        seed_entities = _entity_tokens(seed_cluster)
        seed_keywords = _keyword_tokens(seed_cluster)

        matches = []
        for candidate in pool:
            if candidate["cluster_id"] == seed_cluster["cluster_id"]:
                continue
            # Already folded into a video group, or not yet past clustering
            # review -- neither is a safe source of facts to merge in.
            if candidate.get("folded_into_group_id"):
                continue
            if (candidate.get("clustering") or {}).get("review_required"):
                continue

            entity_score = _jaccard(seed_entities, _entity_tokens(candidate))
            keyword_score = _jaccard(seed_keywords, _keyword_tokens(candidate))
            score = round(
                ENTITY_WEIGHT * entity_score + KEYWORD_WEIGHT * keyword_score, 4
            )
            if score < GROUP_MATCH_THRESHOLD:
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
