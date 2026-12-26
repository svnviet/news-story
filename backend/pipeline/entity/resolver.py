import re
from collections import defaultdict
from dataclasses import replace

from settings.constants import FACT_PREDICATE_KEYWORDS

from .constants import Position
from .context_matcher import ContextMatcher

TYPE_CONFLICT_MARGIN = 0.10

_PROVIDER_PRIORITY = {
    "dictionary": 80,
    "phrase": 200,
    "person_birth_pattern": 150,
    "person_cue": 115,
    "person_pattern": 60,
    "org_pattern": 60,
    "boundary_expansion": 110,
    "ner": 20,
}


class EntityTypeResolver:
    """Resolve candidate type with provider evidence plus context rules."""

    def __init__(self, matcher: ContextMatcher | None = None):
        self.matcher = matcher or ContextMatcher()

    def expand_boundaries(self, text: str, candidates):
        rules_by_id = {rule.rule_id: rule for rule in self.matcher.list_rules()}
        expanded = []
        for candidate in candidates:
            if candidate.source == "phrase":  # already the complete span
                expanded.append(candidate)
                continue
            matches = self.matcher.match(text, candidate.start, candidate.end)
            consuming = [
                (match, rules_by_id[match.rule_id])
                for match in matches
                if match.rule_id in rules_by_id
                and rules_by_id[match.rule_id].consume_marker
                and match.entity_type == candidate.entity_type
                and not text[match.end : candidate.start].strip()
            ]
            if not consuming:
                expanded.append(candidate)
                continue
            match, rule = consuming[0]
            start = match.start if rule.position == Position.BEFORE else candidate.start
            end = candidate.end
            if rule.expand_right:
                end = self._expand_right(text, start, end, rule.boundary)
            surface = text[start:end]
            if not surface or text[start:end] != surface:
                expanded.append(candidate)
                continue
            expanded.append(
                replace(
                    candidate,
                    text=surface,
                    start=start,
                    end=end,
                    source="boundary_expansion",
                    score=max(candidate.score, rule.score),
                )
            )
        return expanded

    @staticmethod
    def _expand_right(text: str, start: int, current_end: int, boundary) -> int:
        limit = min(len(text), current_end + boundary.max_expansion_chars)
        tail = text[current_end:limit]
        stops = []
        if boundary.stop_at_punctuation:
            punctuation = re.search(r"[,.;:!?\n]", tail)
            if punctuation:
                stops.append(current_end + punctuation.start())
        for phrase in sorted(FACT_PREDICATE_KEYWORDS, key=len, reverse=True):
            match = re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", tail, re.I)
            if match:
                stops.append(current_end + match.start())
        clause_stop = re.search(
            r"(?<!\w)(?:đang|đã|sẽ|vừa|nay|hiện nay|trong đó|"
            r"phối hợp|thực hiện|đầu thú|tham gia|tổ chức|tiến hành|trở thành|"
            r"phát biểu|gửi|qua các thời kỳ|những năm|\d+\s+(?:năm|tháng|ngày)|"
            r"và\s+(?:các|người|đại diện|Bộ|Cục|Sở|Ban|Trường|Viện))(?=\W|$)",
            tail,
            re.I,
        )
        if clause_stop:
            stops.append(current_end + clause_stop.start())
        dash = re.search(r"\s[-–—]\s", tail)
        if dash:
            stops.append(current_end + dash.start())
        proposed_end = min(stops) if stops else limit
        proposed = text[start:proposed_end].rstrip()
        if (
            len(re.findall(r"\w+", proposed, re.UNICODE))
            > boundary.max_expansion_tokens
        ):
            return current_end
        return start + len(proposed)

    def resolve(self, text: str, span: tuple[int, int], candidates) -> dict:
        if not candidates:
            raise ValueError("at least one entity candidate is required")
        start, end = span
        by_type = defaultdict(list)
        for candidate in candidates:
            by_type[candidate.entity_type].append(candidate)

        rules_by_id = {rule.rule_id: rule for rule in self.matcher.list_rules()}
        context_matches = [
            match
            for match in self.matcher.match(text, start, end)
            if not rules_by_id.get(match.rule_id)
            or not rules_by_id[match.rule_id].consume_marker
        ]
        ranked = []
        for entity_type, typed_candidates in by_type.items():
            provider_priority = max(
                (
                    _PROVIDER_PRIORITY.get(candidate.source, 10)
                    for candidate in typed_candidates
                ),
                default=0,
            )
            provider_score = max(
                (candidate.score for candidate in typed_candidates), default=0.0
            )
            typed_context = [
                match for match in context_matches if match.entity_type == entity_type
            ]
            context_priority = max(
                (match.priority for match in typed_context), default=0
            )
            context_score = max((match.score for match in typed_context), default=0.0)
            ranked.append(
                {
                    "entity_type": entity_type,
                    "priority": max(provider_priority, context_priority),
                    "score": max(provider_score, context_score),
                    "context_rule_ids": sorted(
                        {match.rule_id for match in typed_context}
                    ),
                }
            )
        ranked.sort(
            key=lambda item: (-item["priority"], -item["score"], item["entity_type"])
        )
        winner = ranked[0]
        runner_up = ranked[1] if len(ranked) > 1 else None
        ambiguous = bool(
            runner_up
            and winner["priority"] == runner_up["priority"]
            and winner["score"] - runner_up["score"] < TYPE_CONFLICT_MARGIN
        )

        # The fullest reading of the office wins: "Thủ tướng Anh" over "Anh".
        role = max(
            (candidate.role_span for candidate in candidates if candidate.role_span),
            key=lambda span: span[2] - span[1],
            default=None,
        )
        geo = next((candidate.geo for candidate in candidates if candidate.geo), None)
        return {
            "start": start,
            "end": end,
            "entity_type": None if ambiguous else winner["entity_type"],
            "type_status": "ambiguous" if ambiguous else "resolved",
            "score": winner["score"],
            "sources": sorted({candidate.source for candidate in candidates}),
            "context_rule_ids": winner["context_rule_ids"],
            "role_span": role,
            "geo": geo,
            "boundary_status": "resolved",
            "nested_within": None,
            "semantic_scope": "standalone",
            "eligible_for_cluster_location": True,
            "eligible_for_event_location": True,
        }
