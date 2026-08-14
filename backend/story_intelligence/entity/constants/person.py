from story_intelligence.constants import PERSON_TITLE_PREFIXES

from .common import Boundary, ContextRule, EntityType, Position

PERSON_RULES = (
    ContextRule(
        rule_id="person.role-before-name",
        entity_type=EntityType.PERSON,
        patterns=tuple(PERSON_TITLE_PREFIXES),
        position=Position.BEFORE,
        priority=100,
        score=0.94,
        boundary=Boundary(max_chars=32, max_tokens=5),
    ),
)
