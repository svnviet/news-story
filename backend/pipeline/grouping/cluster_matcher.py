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
(people/organizations ONLY -- see matching_utils.identity_tokens; a
shared location like "hà nội" is excluded, confirmed live to chain
unrelated same-day clusters into one group through location overlap
alone) and keyword/candidate_tokens overlap, each a plain Jaccard index.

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

from .matching_utils import identity_tokens, jaccard, keyword_tokens

ENTITY_WEIGHT = 0.6
KEYWORD_WEIGHT = 0.4


def group_fit_score(member: dict, other_members: list[dict]) -> float:
    """Same weighted entity/keyword Jaccard as find_candidates, but scored
    against the UNION of entity/keyword tokens across every OTHER current
    member of `member`'s own group, not a single seed. Lets
    GroupProposalWorker periodically re-check whether a member still
    belongs: either it was always a borderline/false-positive match
    (find_candidates' own docstring: false positives are expected and
    intentional at propose time) or the rest of the group has since grown
    in a different direction as new members were added. A lone member
    (empty other_members, e.g. right before a group dissolves down to
    one) always "fits" -- nothing left to compare it against."""
    if not other_members:
        return 1.0
    other_entities = {token for other in other_members for token in identity_tokens(other)}
    other_keywords = {token for other in other_members for token in keyword_tokens(other)}
    entity_score = jaccard(identity_tokens(member), other_entities)
    keyword_score = jaccard(keyword_tokens(member), other_keywords)
    return round(ENTITY_WEIGHT * entity_score + KEYWORD_WEIGHT * keyword_score, 4)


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
        seed_entities = identity_tokens(seed_cluster)
        seed_keywords = keyword_tokens(seed_cluster)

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
            # A synthetic cluster GroupMaterializer already built FOR
            # another group (or, when find_candidates is called per-member
            # by GroupProposalWorker's own growth step, for *this* group
            # itself) is never valid raw member material for a group --
            # nesting one group's merge inside another's has no sane
            # semantics (which members, which facts actually belong to the
            # inner one?) and self-matching would let a group "grow" by
            # folding in its own synthetic cluster.
            if candidate.get("is_group"):
                continue

            entity_score = jaccard(seed_entities, identity_tokens(candidate))
            keyword_score = jaccard(seed_keywords, keyword_tokens(candidate))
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
