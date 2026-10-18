"""Shared token/scoring primitives for every CLUSTER-level (not article-
level) matcher in pipeline/grouping/ -- ClusterGroupMatcher (same-event,
open clusters), FollowupMatcher (same-event, closed clusters -- a
resurfacing story), and TopicMatcher (theme-only, any status). Extracted
from cluster_matcher.py once a second consumer needed them: these were
already pure/stateless, so importing another matcher's own private names
would have been the wrong shape."""


def entity_tokens(cluster: dict) -> set[str]:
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


def keyword_tokens(cluster: dict) -> set[str]:
    return {token.casefold() for token in (cluster.get("candidate_tokens") or [])}


def jaccard(left: set, right: set) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)
