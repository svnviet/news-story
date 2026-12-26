"""Shared token/scoring primitives for every CLUSTER-level (not article-
level) matcher in pipeline/grouping/ -- ClusterGroupMatcher (same-event,
open clusters), FollowupMatcher (same-event, closed clusters -- a
resurfacing story), and TopicMatcher (theme-only, any status). Extracted
from cluster_matcher.py once a second consumer needed them: these were
already pure/stateless, so importing another matcher's own private names
would have been the wrong shape."""

import re
import unicodedata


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


def identity_tokens(cluster: dict) -> set[str]:
    """Like entity_tokens, but WITHOUT locations. A shared location (e.g.
    "hà nội") says nothing about whether two clusters describe the SAME
    real-world event -- nearly every same-day Hà Nội-datelined cluster
    shares it regardless of topic, which let a same_event group chain
    into completely unrelated stories through location-only overlap alone
    (confirmed live: a Tô Lâm state-visit group absorbed a BIGBANG concert
    cluster, a tax-fraud probe, etc., all via "Hà Nội" as their only
    common entity). People/organizations are the entity classes with
    enough specificity to actually signal "same event" -- used by
    cluster_matcher.py/followup_matcher.py's scoring in place of
    entity_tokens for exactly that reason."""
    entities = cluster.get("entities") or {}
    return {
        token.casefold()
        for bucket in (entities.get("people"), entities.get("organizations"))
        for token in (bucket or [])
    }


def keyword_tokens(cluster: dict) -> set[str]:
    return {token.casefold() for token in (cluster.get("candidate_tokens") or [])}


def jaccard(left: set, right: set) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def text_tokens(text: str) -> set[str]:
    """Diacritic-stripped, case-folded word tokens of a sentence -- the
    comparison form for near-duplicate/paraphrase detection (a publisher's
    "Bộ GTVT" vs "Bộ giao thông" differ by accents/case only in practice)."""
    normalized = "".join(
        ch
        for ch in unicodedata.normalize("NFD", (text or "").casefold())
        if unicodedata.category(ch) != "Mn"
    ).replace("đ", "d")
    return set(re.findall(r"[a-z0-9]+", normalized))
