"""Reduce a fact sheet's raw fact pool to a relevant, deduplicated set before
handing it to any downstream fact-selection step (rule-based scoring today,
an LLM-based selector later). Never rewrites a fact's text -- only drops or
keeps whole fact dicts, unchanged.
"""

from pipeline.facts.place_guard import places_conflict
from pipeline.preprocessing import VietnameseNormalizer

# priority.level has three values (fact_resolution_service.py's _priority():
# score>=0.7 "primary", >=0.5 "important", else "supporting") -- only
# "supporting" is capped here. A fact_sheet's confirmed_facts pool skews
# primary/important since it takes real corroboration to score that high,
# so this mostly trims single_source_facts' long tail.
SUPPORTING_FACT_CAP = 6

# Two facts are treated as near-duplicates when they share this fraction of
# their important tokens (relative to the shorter fact) -- e.g. two articles
# both stating "CA TPHCM tiếp nhận tin báo ngày 4/9..." in near-identical
# wording, one landing in confirmed_facts and the other in
# single_source_facts (independent extraction per source, no cross-list
# dedup upstream). Calibrated against a real cluster's confirmed duplicates
# (0.79-0.96 overlap, same event paraphrased by different outlets) vs. its
# closest non-duplicate pair (0.68, related but distinct facts) -- 0.85 was
# too strict to catch the real duplicates.
NEAR_DUPLICATE_TOKEN_OVERLAP = 0.75

# Below this many important_tokens, overlap ratio is unreliable -- e.g. two
# 1-token sentences sharing that one token score a meaningless 100%.
# VN_STOPWORDS strips common words (including plain number words like "một"/
# "hai"), so even a short *source* sentence can normalize down to just 1-2
# important tokens.
MIN_IMPORTANT_TOKENS_FOR_DEDUPE = 4


class FactRelevanceFilter:
    def __init__(self, normalizer: VietnameseNormalizer | None = None):
        self.normalizer = normalizer or VietnameseNormalizer()

    def filter(
        self, confirmed: list[dict], single: list[dict], cap_supporting: bool = True
    ) -> tuple[list[dict], list[dict]]:
        """Filters confirmed_facts/single_source_facts together (a fact can
        be duplicated across both pools) but returns them still split, since
        callers -- ScriptContextBuilder.build() in particular -- depend on
        which pool a surviving fact came from."""
        tagged = [(fact, True) for fact in confirmed] + [
            (fact, False) for fact in single
        ]
        tagged = self._drop_headline_echo(tagged)
        tagged = self._dedupe_near_duplicates(tagged)
        if cap_supporting:
            tagged = self._select_by_priority(tagged)
        return (
            [fact for fact, is_confirmed in tagged if is_confirmed],
            [fact for fact, is_confirmed in tagged if not is_confirmed],
        )

    @staticmethod
    def _drop_headline_echo(
        tagged: list[tuple[dict, bool]]
    ) -> list[tuple[dict, bool]]:
        # Same signal already used as a scoring penalty in
        # ScriptContextBuilder._main_event_score(): EvidenceUnitBuilder's own
        # sentence segmentation only ever splits on [.!?…], so a genuinely
        # extracted body sentence always ends with one -- a fact whose
        # sentence doesn't is the article's own headline echoed back as a
        # "fact" (see script-quality-open-issues finding #1), not real
        # content. Dropped outright here instead of merely penalized, since
        # a filtered-out fact shouldn't cost the LLM/prompt any context budget.
        return [
            (fact, is_confirmed)
            for fact, is_confirmed in tagged
            if str(fact.get("sentence") or "").rstrip().endswith((".", "!", "?", "…"))
        ]

    def _dedupe_near_duplicates(
        self, tagged: list[tuple[dict, bool]]
    ) -> list[tuple[dict, bool]]:
        kept: list[tuple[dict, bool]] = []
        kept_tokens: list[tuple[set, str]] = []
        # confirmed first (more trustworthy -- corroborated by multiple
        # sources), then SHORTER sentence first, so among near-duplicates
        # the more concise restatement survives -- same duration-budget
        # reasoning as ScriptContextBuilder._main_event_score()'s own
        # length penalty: a verbatim sentence padded with titles/appositions
        # ("Ngày 3/9, tại trụ sở..., Phó Bí thư Thường trực Đảng ủy...")
        # says the same thing as a concise one but costs more of the
        # (precious, unrecoverable for main_event) duration budget.
        for fact, is_confirmed in sorted(
            tagged,
            key=lambda pair: (pair[1], -len(str(pair[0].get("sentence") or ""))),
            reverse=True,
        ):
            sentence = str(fact.get("sentence") or "")
            tokens = set(self.normalizer.normalize(sentence).important_tokens)
            if len(tokens) >= MIN_IMPORTANT_TOKENS_FOR_DEDUPE and any(
                len(seen) >= MIN_IMPORTANT_TOKENS_FOR_DEDUPE
                and self._overlap(tokens, seen) >= NEAR_DUPLICATE_TOKEN_OVERLAP
                and not places_conflict(sentence, seen_sentence)
                for seen, seen_sentence in kept_tokens
            ):
                continue
            kept.append((fact, is_confirmed))
            kept_tokens.append((tokens, sentence))
        kept_ids = {id(fact) for fact, _ in kept}
        # Restore original order -- the sort above was only to decide which
        # duplicate survives, callers still expect fact-sheet order.
        return [(fact, is_confirmed) for fact, is_confirmed in tagged if id(fact) in kept_ids]

    @staticmethod
    def _overlap(a: set, b: set) -> float:
        if not a or not b:
            return 0.0
        return len(a & b) / min(len(a), len(b))

    @staticmethod
    def _select_by_priority(
        tagged: list[tuple[dict, bool]]
    ) -> list[tuple[dict, bool]]:
        # Cap only facts explicitly marked "supporting" -- a fact with no
        # priority.level at all (fact_resolution_service.py always sets one
        # in production; only hand-built test fixtures omit it) stays
        # uncapped rather than being silently treated as low-value.
        uncapped = [
            pair
            for pair in tagged
            if (pair[0].get("priority") or {}).get("level") != "supporting"
        ]
        supporting = sorted(
            (
                pair
                for pair in tagged
                if (pair[0].get("priority") or {}).get("level") == "supporting"
            ),
            key=lambda pair: pair[0].get("independent_source_count", 0),
            reverse=True,
        )
        return uncapped + supporting[:SUPPORTING_FACT_CAP]
