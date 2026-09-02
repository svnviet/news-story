import pytest
from pipeline.entity import (
    ContextMatcher,
    ContextRule,
    EntityTypeResolver,
    InMemoryRuleStore,
)
from pipeline.entity.providers import RawCandidate

from .helpers import candidate


def _ambiguous_candidates(text, start, end):
    surface = text[start:end]
    return [
        RawCandidate(surface, start, end, "LOCATION", "dictionary", 0.85),
        RawCandidate(surface, start, end, "PERSON", "ner", 0.55),
    ]


@pytest.mark.parametrize(
    ("text", "expected_type", "expected_rule"),
    [
        (
            "Chủ tịch Hồ Chí Minh đọc Tuyên ngôn Độc lập",
            "PERSON",
            "ambiguous.ho-chi-minh-person",
        ),
        (
            "Hội nghị diễn ra tại Hồ Chí Minh trong hai ngày",
            "LOCATION",
            "ambiguous.ho-chi-minh-location",
        ),
    ],
)
def test_ho_chi_minh_resolves_from_context(text, expected_type, expected_rule):
    start = text.index("Hồ")
    end = start + len("Hồ Chí Minh")

    result = EntityTypeResolver().resolve(
        text, (start, end), _ambiguous_candidates(text, start, end)
    )

    assert result["entity_type"] == expected_type
    assert expected_rule in result["context_rule_ids"]


@pytest.mark.parametrize(
    (
        "text",
        "constant_rule_id",
        "override_type",
        "override_pattern",
        "expected_type",
        "expected_rules",
    ),
    [
        (
            "Chủ tịch Hồ Chí Minh đọc Tuyên ngôn Độc lập tại Hà Nội",
            "ambiguous.ho-chi-minh-person",
            "LOCATION",
            "Chủ tịch",
            "PERSON",
            {"ambiguous.ho-chi-minh-person", "person.role-before-name"},
        ),
        (
            "Bác Hồ Chí Minh là biểu tượng của phong trào độc lập dân tộc",
            "ambiguous.ho-chi-minh-person",
            "LOCATION",
            "Bác",
            "PERSON",
            {"ambiguous.ho-chi-minh-person", "person.role-before-name"},
        ),
        (
            "Những tư liệu về Chủ tịch Hồ Chí Minh được công bố tại triển lãm",
            "ambiguous.ho-chi-minh-person",
            "LOCATION",
            "Chủ tịch",
            "PERSON",
            {"ambiguous.ho-chi-minh-person", "person.role-before-name"},
        ),
        (
            "Hội nghị diễn ra tại Hồ Chí Minh trong hai ngày",
            "ambiguous.ho-chi-minh-location",
            "PERSON",
            "tại",
            "LOCATION",
            {"ambiguous.ho-chi-minh-location", "location.preposition-before-place"},
        ),
        (
            "Đoàn công tác đến thành phố Hồ Chí Minh vào sáng nay",
            "ambiguous.ho-chi-minh-location",
            "PERSON",
            "thành phố",
            "LOCATION",
            {"ambiguous.ho-chi-minh-location", "location.administrative-prefix"},
        ),
        (
            "Doanh nghiệp mở văn phòng mới ở Hồ Chí Minh để mở rộng thị trường",
            "ambiguous.ho-chi-minh-location",
            "PERSON",
            "ở",
            "LOCATION",
            {"ambiguous.ho-chi-minh-location", "location.preposition-before-place"},
        ),
    ],
)
def test_constant_rule_wins_on_real_text_when_store_attempts_override(
    text,
    constant_rule_id,
    override_type,
    override_pattern,
    expected_type,
    expected_rules,
):
    start = text.index("Hồ")
    end = start + len("Hồ Chí Minh")
    attempted_override = ContextRule.from_dict(
        {
            "rule_id": constant_rule_id,
            "entity_type": override_type,
            "patterns": [override_pattern],
            "position": "before",
            "priority": 999,
            "score": 1.0,
            "source": "dynamic",
        }
    )
    matcher = ContextMatcher(store=InMemoryRuleStore((attempted_override,)))

    result = EntityTypeResolver(matcher).resolve(
        text, (start, end), _ambiguous_candidates(text, start, end)
    )

    assert result["entity_type"] == expected_type
    assert result["type_status"] == "resolved"
    assert expected_rules <= set(result["context_rule_ids"])


@pytest.mark.parametrize(
    ("text", "surface", "expected_type", "expected_rule"),
    [
        (
            "Ông Nguyễn Văn An phát biểu tại hội nghị sáng nay",
            "Nguyễn Văn An",
            "PERSON",
            "person.role-before-name",
        ),
        (
            "Hội thảo được tổ chức tại Đông Anh trong hai ngày",
            "Đông Anh",
            "LOCATION",
            "location.preposition-before-place",
        ),
        (
            "Công ty Sao Mai công bố kế hoạch đầu tư mới",
            "Công ty Sao Mai",
            "ORGANIZATION",
            "organization.structural-prefix",
        ),
    ],
)
def test_generic_context_resolves_surfaces_not_listed_in_constants(
    text, surface, expected_type, expected_rule
):
    start = text.index(surface)
    end = start + len(surface)
    candidates = [
        RawCandidate(surface, start, end, "PERSON", "ner", 0.55),
        RawCandidate(surface, start, end, "LOCATION", "ner", 0.55),
        RawCandidate(surface, start, end, "ORGANIZATION", "ner", 0.55),
    ]

    result = EntityTypeResolver().resolve(text, (start, end), candidates)

    assert result["entity_type"] == expected_type
    assert result["type_status"] == "resolved"
    assert expected_rule in result["context_rule_ids"]


def test_unknown_surface_without_context_remains_ambiguous():
    surface = "Minh Châu"
    candidates = [
        candidate(surface, "PERSON"),
        candidate(surface, "LOCATION"),
        candidate(surface, "ORGANIZATION"),
    ]

    result = EntityTypeResolver().resolve(surface, (0, len(surface)), candidates)

    assert result["entity_type"] is None
    assert result["type_status"] == "ambiguous"
    assert result["context_rule_ids"] == []


def test_dynamic_rule_resolves_unknown_surface_without_overriding_constants():
    dynamic_rule = ContextRule.from_dict(
        {
            "rule_id": "organization.brand-prefix",
            "entity_type": "ORGANIZATION",
            "patterns": ["thương hiệu"],
            "position": "before",
            "priority": 120,
            "score": 0.96,
            "source": "dynamic",
        }
    )
    matcher = ContextMatcher(store=InMemoryRuleStore((dynamic_rule,)))
    text = "Thương hiệu Minh Châu công bố bộ nhận diện mới"
    surface = "Minh Châu"
    start = text.index(surface)
    end = start + len(surface)
    candidates = [
        RawCandidate(surface, start, end, "PERSON", "ner", 0.55),
        RawCandidate(surface, start, end, "ORGANIZATION", "ner", 0.55),
    ]

    result = EntityTypeResolver(matcher).resolve(text, (start, end), candidates)

    assert result["entity_type"] == "ORGANIZATION"
    assert result["type_status"] == "resolved"
    assert result["context_rule_ids"] == ["organization.brand-prefix"]
