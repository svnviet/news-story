"""Finds the other clusters covering the same legal case as a seed cluster.

Deliberately wider than pipeline/grouping/ClusterGroupMatcher: that merges
facts into ONE synthetic cluster, so it is strict, same-category and
entity-driven (and finds nothing when people/organizations were not
extracted -- seen live for a case whose actors were all actors' stage names).
A case dossier only needs the facts, from any category (news, profile,
legal-commentary and precedent clusters of one case sit in different
categories), so this scores title-token overlap alone.

Cluster tokens are single syllables, so most are generic ("công", "người",
"vụ" sit in hundreds of clusters a week) and a long unrelated cluster can
share dozens of them. Two guards: the candidate pool is built from the
seed's RARE tokens only (the case's names and terms, measured as real
document frequency in the time window), and a candidate must share several
of them; the score then weights every shared token by rarity."""

import math
import re
from datetime import timedelta

from pipeline.grouping.matching_utils import keyword_tokens
from settings.config import (
    LEGAL_CASE_MAX_RELATED,
    LEGAL_CASE_MIN_OVERLAP,
    LEGAL_CASE_MIN_SCORE,
    LEGAL_CASE_WINDOW_DAYS,
)
from .identity_tokens import identifying_tokens, identity_phrases, normalize

POOL_LIMIT = 3000
# A seed token is "rare" when at most this share of the live clusters in the
# window carry it (a fixed count would not scale with a busy news week); if fewer than MIN_RARE_TOKENS qualify, the lowest-frequency
# MIN_RARE_TOKENS are used instead.
RARE_DF_SHARE = 0.012
MIN_RARE_TOKENS = 6


# Category -> what a cluster of that category is to the case.
_RELATION_BY_CATEGORY = {
    "giai-tri": "profile",
    "tam-su": "profile",
    "y-kien": "commentary",
}


def relation_for(seed_category, category) -> str:
    if category == seed_category or not category:
        return "same_case_news"
    return _RELATION_BY_CATEGORY.get(category, "same_case_news")


class LegalCaseRelatedFinder:
    def __init__(self, cluster_repository):
        self.clusters = cluster_repository

    def find(self, seed: dict, **options) -> list[dict]:
        return self.find_with_tokens(seed, **options)[0]

    def find_with_tokens(self, seed: dict, **options) -> tuple[list[dict], set[str]]:
        """Strong links only, plus the seed's rare tokens (kept for callers
        that predate confidence levels)."""
        found = self.find_links(seed, **options)
        strong = [row for row in found["links"] if row["confidence"] == "strong"]
        return strong, found["rare"]

    def find_links(
        self,
        seed: dict,
        *,
        window_days: int = LEGAL_CASE_WINDOW_DAYS,
        min_score: float = LEGAL_CASE_MIN_SCORE,
        min_overlap: int = LEGAL_CASE_MIN_OVERLAP,
        limit: int = LEGAL_CASE_MAX_RELATED,
    ) -> dict:
        """{"links": [{cluster_id, score, overlap, shared_tokens,
        identity_overlap, relation, confidence, category_id, reason}] best
        first, "rare": the seed's rare tokens, "identifying": the subset
        that names the case, "phrases": whole names a strong link's title
        must contain, "reason": why nothing was linked (or None)}.

        `confidence`: "strong" = the cluster's title contains a whole name
        of the seed (identity_phrases) and >= 2 identifying tokens match;
        "weak" = shares identifying tokens
        only. Only strong links
        may contribute facts; weak ones are stored for a person to review."""
        empty = {"links": [], "rare": set(), "identifying": set(), "phrases": [], "reason": None}
        seed_tokens = keyword_tokens(seed)
        activity = seed.get("last_activity_at")
        if not seed_tokens or activity is None:
            return {**empty, "reason": "seed_has_no_tokens"}
        # A trial runs for weeks: look back before the seed's first sighting
        # and forward past its last activity (later hearings, verdicts).
        first = (
            seed.get("first_activity_at")
            or seed.get("created_at")
            or seed.get("started_at")
            or activity
        )
        since = min(first, activity) - timedelta(days=7)
        since = min(since, activity - timedelta(days=window_days))
        until = activity + timedelta(days=30)

        frequencies = self.clusters.token_document_frequencies(seed_tokens, since, until)
        total = max(frequencies.pop(None), 1)
        rare = {t for t, df in frequencies.items() if 0 < df <= RARE_DF_SHARE * total}
        if len(rare) < MIN_RARE_TOKENS:
            rare = set(
                sorted(
                    (t for t in seed_tokens if frequencies[t] > 0),
                    key=lambda t: (frequencies[t], t),
                )[:MIN_RARE_TOKENS]
            )
        identifying = identifying_tokens(seed, rare)
        result = {**empty, "rare": rare, "identifying": identifying}
        if not identifying:
            # Frequency alone is not identity (see identity_tokens.py).
            return {**result, "reason": "no_identifying_tokens"}
        phrases = identity_phrases(seed, identifying)
        result["phrases"] = phrases
        if not phrases:
            # Only loose syllables / numbers: nothing safe to match a whole
            # name against. (45 kg of drugs is shared by many cases.)
            return {**result, "reason": "no_identity_phrase"}

        weights = {
            t: math.log((total + 1) / (frequencies[t] + 1)) + 0.1 for t in seed_tokens
        }
        # Mass of the RARE tokens only: a short on-topic cluster (a legal
        # commentary carrying just the names) must be able to score as high
        # as a long one.
        mass = sum(weights[t] for t in rare) or 1.0

        pool = [
            c
            for c in self.clusters.find_token_candidates(rare, since, until, POOL_LIMIT)
            if c["cluster_id"] != seed["cluster_id"]
        ]
        scored = []
        for candidate in pool:
            tokens = keyword_tokens(candidate)
            shared = rare & tokens
            rare_overlap = len(shared)
            if rare_overlap < min(min_overlap, len(rare)):
                continue
            identity_overlap = len(identifying & tokens)
            if identity_overlap == 0:
                continue
            score = round(sum(weights[t] for t in shared) / mass, 4)
            if score < min_score:
                continue
            scored.append(
                {
                    "cluster_id": candidate["cluster_id"],
                    "score": score,
                    "overlap": rare_overlap,
                    "identity_overlap": identity_overlap,
                    "shared_tokens": sorted(shared),
                    "category_id": candidate.get("category_id"),
                }
            )
        scored.sort(key=lambda row: row["score"], reverse=True)
        scored = scored[: limit * 3]
        # find_token_candidates returns light documents; drop synthetic group
        # clusters (their facts duplicate their members') on the full doc.
        full = self.clusters.get_many([row["cluster_id"] for row in scored])
        kept = []
        for row in scored:
            doc = full.get(row["cluster_id"])
            if not doc or doc.get("is_group"):
                continue
            # A digest/roundup cluster can carry the case's tokens from one
            # of its articles while being about something else; its title
            # must name the case too (two rare tokens, so one shared name
            # such as an agency does not suffice).
            title_words = set(re.findall(r"\w+", (doc.get("canonical_title") or "").casefold()))
            if len(title_words & rare) < min(2, len(rare)):
                continue
            # Strong = the title carries a whole name of the seed; sharing
            # only loose syllables / numbers is weak (review only).
            padded = f" {normalize(doc.get('canonical_title'))} "
            named = [p for p in phrases if f" {p} " in padded]
            # ... AND at least two identifying tokens: one name alone can be a
            # homonym ("Bệnh viện Thanh Nhàn" vs the person Thanh Nhàn).
            strong = bool(named) and row["identity_overlap"] >= 2
            row["confidence"] = "strong" if strong else "weak"
            row["relation"] = relation_for(seed.get("category_id"), row["category_id"])
            row["reason"] = (
                "title names: " + ", ".join(named)
                if strong
                else "shares tokens: " + ", ".join(sorted(identifying & keyword_tokens(doc)))
            )
            kept.append(row)
        kept.sort(key=lambda row: (row["confidence"] == "strong", row["score"]), reverse=True)
        kept = kept[:limit]
        return {**result, "links": kept, "reason": None if kept else "no_related_cluster"}
