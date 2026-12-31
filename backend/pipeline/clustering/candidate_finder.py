import math
from datetime import timedelta

from domain.source_item import SourceItem
from settings.config import (
    CANDIDATE_WINDOW_HOURS_DEFAULT,
    CANDIDATE_WINDOW_HOURS_EXTENDED,
    EXTENDED_WINDOW_CATEGORIES,
    INDEX_MAX_CANDIDATES,
    INDEX_MIN_SHARED_TOKENS,
    INDEX_SCAN_LIMIT,
    INDEX_WINDOW_HOURS_DEFAULT,
    INDEX_WINDOW_HOURS_LONG,
    LONG_WINDOW_CATEGORIES,
    MAX_CANDIDATES,
)
from pipeline.clustering.similarity_calculator import numeric_anchors

UNSPECIFIED_CATEGORIES = (None, "", "chua-xac-dinh")


def index_window_hours(category_id) -> int:
    return (
        INDEX_WINDOW_HOURS_LONG
        if category_id in LONG_WINDOW_CATEGORIES
        else INDEX_WINDOW_HOURS_DEFAULT
    )


class CandidateFinder:
    """Three candidate sources, merged:

    1. recency: the MAX_CANDIDATES most recently active clusters of the same
       category (catches synonym headlines that share no token);
    2. keyword index: clusters from any category sharing title tokens with the
       article inside a per-category window (a month for legal/policy, a week
       otherwise). Cross-category hits are flagged ``_cross_category`` so the
       matcher only accepts them for near-identical titles;
    3. article keys: clusters sharing a rare name or a copied sentence.
    """

    def __init__(self, cluster_repository):
        self.clusters = cluster_repository

    def find(self, item: SourceItem, exclude_cluster_ids=(), include_later=False, keys=()) -> list[dict]:
        excluded = set(exclude_cluster_ids)
        hours = (
            CANDIDATE_WINDOW_HOURS_EXTENDED
            if item.category_id in EXTENDED_WINDOW_CATEGORIES
            else CANDIDATE_WINDOW_HOURS_DEFAULT
        )
        # Do not require an exact token intersection on this path. Cross-publisher
        # headlines frequently use synonyms or a different angle for the same
        # event; the similarity stage is the correct place to rank them.
        found = {}
        for cluster in self.clusters.find_candidates(
            item.category_id, item.published_at - timedelta(hours=hours), MAX_CANDIDATES
        ):
            if cluster["cluster_id"] not in excluded:
                found[cluster["cluster_id"]] = cluster
        if hasattr(self.clusters, "find_token_candidates"):
            for cluster in self._index_candidates(item, excluded, include_later):
                found.setdefault(cluster["cluster_id"], cluster)
        if keys and hasattr(self.clusters, "find_key_candidates"):
            window = timedelta(hours=index_window_hours(item.category_id))
            for cluster in self.clusters.find_key_candidates(
                list(keys), item.published_at - window,
                until=(item.published_at + window) if include_later else None, limit=INDEX_MAX_CANDIDATES,
            ):
                if cluster["cluster_id"] not in excluded:
                    found.setdefault(cluster["cluster_id"], cluster)
        return list(found.values())

    def _index_candidates(self, item: SourceItem, excluded, include_later) -> list[dict]:
        tokens = sorted(
            {
                t.casefold()
                for t in (item.title_enriched.important_tokens if item.title_enriched else [])
            }
        )
        if not tokens:
            return []
        window = timedelta(hours=index_window_hours(item.category_id))
        light = self.clusters.find_token_candidates(
            tokens,
            item.published_at - window,
            until=(item.published_at + window) if include_later else None,
            limit=INDEX_SCAN_LIMIT,
        )
        light = [c for c in light if c["cluster_id"] not in excluded]
        if not light:
            return []
        # Rarity weights from the scanned set: a token in most hits (e.g.
        # "viet", "nam") says little, a rare one says a lot.
        total = len(light)
        df = {t: 0 for t in tokens}
        for cluster in light:
            for token in set(cluster.get("candidate_tokens") or []):
                if token in df:
                    df[token] += 1
        weight = {t: math.log((total + 1) / (n + 0.5)) for t, n in df.items() if n}
        item_anchors = numeric_anchors(tokens)
        ranked = []
        for cluster in light:
            shared = set(cluster.get("candidate_tokens") or []) & weight.keys()
            anchor = bool(shared & item_anchors)
            if len(shared) < INDEX_MIN_SHARED_TOKENS and not anchor:
                continue
            ranked.append((sum(weight[t] for t in shared), cluster))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        ids = [c["cluster_id"] for _, c in ranked[:INDEX_MAX_CANDIDATES]]
        full = self.clusters.get_many_list(ids)
        for cluster in full:
            category = cluster.get("category_id")
            if (
                item.category_id not in UNSPECIFIED_CATEGORIES
                and category not in UNSPECIFIED_CATEGORIES
                and category != item.category_id
            ):
                cluster["_cross_category"] = True
        return full
