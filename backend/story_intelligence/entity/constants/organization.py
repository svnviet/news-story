from story_intelligence.constants import ORGANIZATION_KEYWORDS

from .common import Boundary, ContextRule, EntityType, Position

ORGANIZATION_RULES = (
    ContextRule(
        rule_id="organization.consume-leading-marker",
        entity_type=EntityType.ORGANIZATION,
        patterns=tuple(ORGANIZATION_KEYWORDS),
        position=Position.BEFORE,
        priority=95,
        score=0.97,
        boundary=Boundary(
            max_chars=24,
            max_tokens=3,
            max_expansion_chars=120,
            max_expansion_tokens=12,
        ),
        consume_marker=True,
        expand_right=True,
    ),
    ContextRule(
        rule_id="organization.structural-prefix",
        entity_type=EntityType.ORGANIZATION,
        patterns=tuple(ORGANIZATION_KEYWORDS),
        position=Position.EXACT,
        priority=130,
        score=0.90,
        boundary=Boundary(max_chars=0, max_tokens=0),
    ),
)
