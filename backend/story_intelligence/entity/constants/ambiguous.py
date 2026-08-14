from story_intelligence.constants import VN_PROVINCES

from .common import Boundary, ContextRule, EntityType, Position

AMBIGUOUS_RULES = (
    ContextRule(
        rule_id="ambiguous.party-secretary-jurisdiction",
        entity_type=EntityType.LOCATION,
        patterns=("Bí thư", "Phó Bí thư"),
        position=Position.BEFORE,
        priority=130,
        score=0.98,
        boundary=Boundary(max_chars=24, max_tokens=4),
        surface_forms=tuple(VN_PROVINCES),
    ),
    ContextRule(
        rule_id="ambiguous.ho-chi-minh-person",
        entity_type=EntityType.PERSON,
        patterns=("Bác", "Chủ tịch", "lãnh tụ"),
        position=Position.BEFORE,
        priority=140,
        score=0.99,
        boundary=Boundary(max_chars=28, max_tokens=4),
        surface_forms=("Hồ Chí Minh",),
    ),
    ContextRule(
        rule_id="ambiguous.ho-chi-minh-location",
        entity_type=EntityType.LOCATION,
        patterns=("tại", "ở", "đến", "thành phố", "TP.", "TP"),
        position=Position.BEFORE,
        priority=140,
        score=0.99,
        boundary=Boundary(max_chars=28, max_tokens=4),
        surface_forms=("Hồ Chí Minh",),
    ),
)
