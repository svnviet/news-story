"""Reduce a fact sheet's raw fact pool to a relevant, deduplicated set before
handing it to any downstream fact-selection step (rule-based scoring today,
an LLM-based selector later). Never rewrites a fact's text -- only drops or
keeps whole fact dicts, unchanged.
"""

from pipeline.preprocessing import VietnameseNormalizer

# How many non-"important" facts to keep alongside every "important" one.
# priority.level/independent_source_count are computed upstream in
# fact_sheet_service.py -- this only decides how many "supporting" facts
# are worth the extra context once every "important" fact is already kept.
SUPPORTING_FACT_CAP = 6

# Two facts are treated as near-duplicates when they share this fraction of
# their important tokens (relative to the shorter fact) -- e.g. fact_003 and
# fact_005 both stating "chung kết diễn ra tối 5/9 tại Nha Trang" in
# near-identical wording. High threshold on purpose: this only catches
# genuine restatements, not merely on-topic facts.
NEAR_DUPLICATE_TOKEN_OVERLAP = 0.85


class FactRelevanceFilter:
    def __init__(self, normalizer: VietnameseNormalizer | None = None):
        self.normalizer = normalizer or VietnameseNormalizer()

    def filter(self, facts: list[dict]) -> list[dict]:
        facts = self._drop_headline_echo(facts)
        facts = self._dedupe_near_duplicates(facts)
        facts = self._select_by_priority(facts)
        return facts

    @staticmethod
    def _drop_headline_echo(facts: list[dict]) -> list[dict]:
        # Same signal already used as a scoring penalty in
        # ScriptContextBuilder._main_event_score(): EvidenceUnitBuilder's own
        # sentence segmentation only ever splits on [.!?…], so a genuinely
        # extracted body sentence always ends with one -- a fact whose
        # sentence doesn't is the article's own headline echoed back as a
        # "fact" (see script-quality-open-issues finding #1), not real
        # content. Dropped outright here instead of merely penalized, since
        # a filtered-out fact shouldn't cost the LLM/prompt any context budget.
        return [
            fact
            for fact in facts
            if str(fact.get("sentence") or "").rstrip().endswith((".", "!", "?", "…"))
        ]

    def _dedupe_near_duplicates(self, facts: list[dict]) -> list[dict]:
        kept: list[dict] = []
        kept_tokens: list[set] = []
        # Longest sentence first so the most complete restatement of a
        # duplicated fact is the one that survives.
        for fact in sorted(
            facts, key=lambda f: len(str(f.get("sentence") or "")), reverse=True
        ):
            tokens = set(
                self.normalizer.normalize(str(fact.get("sentence") or "")).important_tokens
            )
            if tokens and any(
                self._overlap(tokens, seen) >= NEAR_DUPLICATE_TOKEN_OVERLAP
                for seen in kept_tokens
            ):
                continue
            kept.append(fact)
            kept_tokens.append(tokens)
        kept_ids = {id(fact) for fact in kept}
        # Restore original order -- the sort above was only to decide which
        # duplicate survives, callers still expect fact-sheet order.
        return [fact for fact in facts if id(fact) in kept_ids]

    @staticmethod
    def _overlap(a: set, b: set) -> float:
        if not a or not b:
            return 0.0
        return len(a & b) / min(len(a), len(b))

    @staticmethod
    def _select_by_priority(facts: list[dict]) -> list[dict]:
        important = [
            fact for fact in facts if (fact.get("priority") or {}).get("level") == "important"
        ]
        supporting = sorted(
            (
                fact
                for fact in facts
                if (fact.get("priority") or {}).get("level") != "important"
            ),
            key=lambda fact: fact.get("independent_source_count", 0),
            reverse=True,
        )
        return important + supporting[:SUPPORTING_FACT_CAP]
