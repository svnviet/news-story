import unicodedata
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class EntityType(StrEnum):
    PERSON = "PERSON"
    LOCATION = "LOCATION"
    ORGANIZATION = "ORGANIZATION"


class Position(StrEnum):
    BEFORE = "before"
    AFTER = "after"
    AROUND = "around"
    EXACT = "exact"


@dataclass(frozen=True, slots=True)
class Boundary:
    max_chars: int = 48
    max_tokens: int = 8
    max_expansion_chars: int = 120
    max_expansion_tokens: int = 12
    stop_at_punctuation: bool = True

    def __post_init__(self):
        if (
            min(
                self.max_chars,
                self.max_tokens,
                self.max_expansion_chars,
                self.max_expansion_tokens,
            )
            < 0
        ):
            raise ValueError("boundary distances must be non-negative")


@dataclass(frozen=True, slots=True)
class ContextRule:
    rule_id: str
    entity_type: EntityType
    patterns: tuple[str, ...]
    position: Position
    priority: int
    score: float
    boundary: Boundary = field(default_factory=Boundary)
    surface_forms: tuple[str, ...] = ()
    consume_marker: bool = False
    expand_right: bool = False
    enabled: bool = True
    source: str = "code_default"
    revision: int = 1

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id.strip():
            raise ValueError("rule_id is required")
        if not self.patterns or any(
            not isinstance(pattern, str) or not pattern.strip()
            for pattern in self.patterns
        ):
            raise ValueError("at least one pattern is required")
        if not 0 <= self.priority <= 1000:
            raise ValueError("priority must be between 0 and 1000")
        if not 0 <= self.score <= 1:
            raise ValueError("score must be between 0 and 1")
        if self.revision < 1:
            raise ValueError("revision must be positive")

    def applies_to_surface(self, surface: str) -> bool:
        if not self.surface_forms:
            return True
        normalized = normalize(surface)
        return normalized in {normalize(value) for value in self.surface_forms}

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["entity_type"] = self.entity_type.value
        payload["position"] = self.position.value
        return payload

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ContextRule":
        boundary = payload.get("boundary") or {}
        patterns = payload["patterns"]
        surface_forms = payload.get("surface_forms", ())
        if isinstance(patterns, str) or isinstance(surface_forms, str):
            raise ValueError("patterns and surface_forms must be lists")
        return cls(
            rule_id=payload["rule_id"],
            entity_type=EntityType(payload["entity_type"]),
            patterns=tuple(patterns),
            position=Position(payload["position"]),
            priority=int(payload["priority"]),
            score=float(payload["score"]),
            boundary=(
                boundary if isinstance(boundary, Boundary) else Boundary(**boundary)
            ),
            surface_forms=tuple(surface_forms),
            consume_marker=bool(payload.get("consume_marker", False)),
            expand_right=bool(payload.get("expand_right", False)),
            enabled=bool(payload.get("enabled", True)),
            source=payload.get("source", "dynamic"),
            revision=int(payload.get("revision", 1)),
        )


def normalize(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold().strip()
