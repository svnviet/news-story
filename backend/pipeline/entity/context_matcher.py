import re
from dataclasses import asdict, dataclass, replace
from typing import Protocol

from .constants import DEFAULT_CONTEXT_RULES, ContextRule, Position
from .constants.common import normalize


@dataclass(frozen=True, slots=True)
class RuleMatch:
    rule_id: str
    entity_type: str
    matched_pattern: str
    start: int
    end: int
    distance_chars: int
    priority: int
    score: float


class RuleStore(Protocol):
    """Persistence boundary implemented later by MongoDB or another backend."""

    def list_published(self) -> list[ContextRule]:
        raise NotImplementedError

    def publish(self, rule: ContextRule) -> ContextRule:
        raise NotImplementedError


class InMemoryRuleStore:
    def __init__(self, rules=()):
        self._rules = {rule.rule_id: rule for rule in rules}

    def list_published(self) -> list[ContextRule]:
        return list(self._rules.values())

    def publish(self, rule: ContextRule) -> ContextRule:
        current = self._rules.get(rule.rule_id)
        if current and rule.revision <= current.revision:
            rule = replace(rule, revision=current.revision + 1)
        self._rules[rule.rule_id] = rule
        return rule


class ContextMatcher:
    def __init__(
        self, default_rules=DEFAULT_CONTEXT_RULES, store: RuleStore | None = None
    ):
        self.default_rules = tuple(default_rules)
        self.store = store

    def list_rules(self, include_disabled: bool = False) -> list[ContextRule]:
        # Code constants are immutable authority. Dynamic rules are additive;
        # even a corrupted/external store entry with the same id cannot replace
        # or disable a built-in rule.
        merged = {}
        if self.store:
            merged.update({rule.rule_id: rule for rule in self.store.list_published()})
        merged.update({rule.rule_id: rule for rule in self.default_rules})
        rules = [rule for rule in merged.values() if include_disabled or rule.enabled]
        return sorted(rules, key=lambda rule: (-rule.priority, rule.rule_id))

    def match(self, text: str, start: int, end: int, rules=None) -> list[RuleMatch]:
        self._validate_span(text, start, end)
        surface = text[start:end]
        matches = []
        for rule in rules if rules is not None else self.list_rules():
            if not rule.enabled or not rule.applies_to_surface(surface):
                continue
            matches.extend(self._match_rule(text, start, end, rule))
        return sorted(
            matches,
            key=lambda item: (
                -item.priority,
                -item.score,
                item.distance_chars,
                item.rule_id,
            ),
        )

    def _match_rule(
        self, text: str, start: int, end: int, rule: ContextRule
    ) -> list[RuleMatch]:
        surface = text[start:end]
        if rule.position == Position.EXACT:
            return [
                self._result(rule, pattern, start, start + len(pattern), 0)
                for pattern in rule.patterns
                if self._surface_starts_with(surface, pattern)
            ]

        results = []
        if rule.position in {Position.BEFORE, Position.AROUND}:
            window_start = max(0, start - rule.boundary.max_chars)
            window = text[window_start:start]
            if rule.boundary.stop_at_punctuation:
                window_start, window = self._after_last_punctuation(
                    window_start, window
                )
            for pattern in rule.patterns:
                for match in self._pattern_matches(window, pattern):
                    absolute_start, absolute_end = (
                        window_start + match.start(),
                        window_start + match.end(),
                    )
                    if self._within_token_boundary(
                        text[absolute_end:start], rule.boundary.max_tokens
                    ):
                        results.append(
                            self._result(
                                rule,
                                text[absolute_start:absolute_end],
                                absolute_start,
                                absolute_end,
                                start - absolute_end,
                            )
                        )

        if rule.position in {Position.AFTER, Position.AROUND}:
            window_end = min(len(text), end + rule.boundary.max_chars)
            window = text[end:window_end]
            if rule.boundary.stop_at_punctuation:
                window = self._before_first_punctuation(window)
            for pattern in rule.patterns:
                for match in self._pattern_matches(window, pattern):
                    absolute_start, absolute_end = (
                        end + match.start(),
                        end + match.end(),
                    )
                    if self._within_token_boundary(
                        text[end:absolute_start], rule.boundary.max_tokens
                    ):
                        results.append(
                            self._result(
                                rule,
                                text[absolute_start:absolute_end],
                                absolute_start,
                                absolute_end,
                                absolute_start - end,
                            )
                        )
        return results

    @staticmethod
    def _pattern_matches(text: str, pattern: str):
        return re.finditer(rf"(?<!\w){re.escape(pattern)}(?!\w)", text, re.I)

    @staticmethod
    def _surface_starts_with(surface: str, pattern: str) -> bool:
        return (
            re.match(
                rf"^{re.escape(normalize(pattern))}(?:\W|$)", normalize(surface), re.I
            )
            is not None
        )

    @staticmethod
    def _within_token_boundary(text: str, max_tokens: int) -> bool:
        return len(re.findall(r"\w+", text, re.UNICODE)) <= max_tokens

    @staticmethod
    def _after_last_punctuation(offset: int, text: str) -> tuple[int, str]:
        matches = list(re.finditer(r"[.!?;:\n]", text))
        if not matches:
            return offset, text
        boundary = matches[-1].end()
        return offset + boundary, text[boundary:]

    @staticmethod
    def _before_first_punctuation(text: str) -> str:
        match = re.search(r"[.!?;:\n]", text)
        return text[: match.start()] if match else text

    @staticmethod
    def _result(
        rule: ContextRule, pattern: str, start: int, end: int, distance: int
    ) -> RuleMatch:
        return RuleMatch(
            rule_id=rule.rule_id,
            entity_type=rule.entity_type.value,
            matched_pattern=pattern,
            start=start,
            end=end,
            distance_chars=distance,
            priority=rule.priority,
            score=rule.score,
        )

    @staticmethod
    def _validate_span(text: str, start: int, end: int) -> None:
        if start < 0 or end <= start or end > len(text):
            raise ValueError("invalid entity span")


class ContextRuleManager:
    """Application interface for a future rule-management UI/API."""

    def __init__(self, matcher: ContextMatcher, store: RuleStore):
        self.matcher = matcher
        self.store = store
        self.matcher.store = store

    def list_rules(self, include_disabled: bool = True) -> list[dict]:
        return [
            rule.to_dict()
            for rule in self.matcher.list_rules(include_disabled=include_disabled)
        ]

    @staticmethod
    def validate_rule(payload: dict) -> dict:
        try:
            rule = ContextRule.from_dict(payload)
        except (KeyError, TypeError, ValueError) as exc:
            return {"valid": False, "errors": [str(exc)]}
        return {"valid": True, "errors": [], "rule": rule.to_dict()}

    def preview_rule(self, payload: dict, text: str, start: int, end: int) -> dict:
        validation = self.validate_rule(payload)
        if not validation["valid"]:
            return validation
        rule = ContextRule.from_dict(validation["rule"])
        try:
            matches = self.matcher.match(text, start, end, rules=(rule,))
        except ValueError as exc:
            return {"valid": False, "errors": [str(exc)], "matches": []}
        return {
            "valid": True,
            "errors": [],
            "matches": [asdict(match) for match in matches],
        }

    def publish_rule(self, payload: dict) -> dict:
        validation = self.validate_rule(payload)
        if not validation["valid"]:
            return validation
        data = validation["rule"]
        constant_ids = {rule.rule_id for rule in self.matcher.default_rules}
        if data["rule_id"] in constant_ids:
            return {
                "valid": False,
                "errors": ["constant rule ids are reserved and cannot be overridden"],
            }
        data["source"] = "dynamic"
        published = self.store.publish(ContextRule.from_dict(data))
        return {"valid": True, "errors": [], "rule": published.to_dict()}
