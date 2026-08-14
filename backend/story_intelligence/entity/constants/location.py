from .common import Boundary, ContextRule, EntityType, Position

LOCATION_RULES = (
    ContextRule(
        rule_id="location.preposition-before-place",
        entity_type=EntityType.LOCATION,
        patterns=("tại", "ở", "đến", "từ", "thuộc", "khu vực"),
        position=Position.BEFORE,
        priority=70,
        score=0.82,
        boundary=Boundary(max_chars=20, max_tokens=3),
    ),
    ContextRule(
        rule_id="location.administrative-prefix",
        entity_type=EntityType.LOCATION,
        patterns=("tỉnh", "thành phố", "TP.", "TP"),
        position=Position.BEFORE,
        priority=110,
        score=0.96,
        boundary=Boundary(max_chars=24, max_tokens=3),
    ),
)
