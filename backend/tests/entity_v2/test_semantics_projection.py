import pytest
from pipeline.entity import EntitySemanticResolver
from pipeline.entity.pipeline import EntityPipeline

from .helpers import StaticProvider, evidence, organization_candidate


@pytest.mark.parametrize(
    ("text", "entity_type", "expected_subtype"),
    [
        ("Bộ Công an", "ORGANIZATION", "GOVERNMENT_BODY"),
        ("Cục Đường bộ Việt Nam", "ORGANIZATION", "GOVERNMENT_BODY"),
        ("UBND tỉnh Bắc Ninh", "ORGANIZATION", "GOVERNMENT_BODY"),
        ("Trường Đại học Y Hà Nội", "ORGANIZATION", "UNIVERSITY"),
        ("Học viện Báo chí và Tuyên truyền", "ORGANIZATION", "UNIVERSITY"),
        ("Công ty Sao Mai", "ORGANIZATION", "COMPANY"),
        ("Tập đoàn Điện lực Việt Nam", "ORGANIZATION", "COMPANY"),
        ("Ban Chấp hành Đảng bộ", "ORGANIZATION", None),
        ("Bộ Công an", "PERSON", None),
    ],
)
def test_subtype_requires_clear_structure(text, entity_type, expected_subtype):
    assert (
        EntitySemanticResolver().resolve_subtype(text, entity_type) == expected_subtype
    )


def test_pipeline_emits_subtype_without_changing_base_type():
    text = "Bộ Công an công bố kế hoạch mới"
    value = organization_candidate(text, "Bộ Công an")
    value.source = "org_pattern"

    [mention] = EntityPipeline(providers=[StaticProvider(value)]).extract(
        evidence(text)
    )

    assert mention.entity_type == "ORGANIZATION"
    assert mention.entity_subtype == "GOVERNMENT_BODY"


def test_location_embedded_in_organization_is_not_event_location_eligible():
    # REG-EE-NESTED-001: a LOCATION mention nested inside an ORGANIZATION span
    # (e.g. "...Thành phố Hồ Chí Minh" inside "Bộ Tư lệnh Thành phố Hồ Chí
    # Minh") must not become eligible as the event's location.
    unit = evidence("Ngân hàng Hà Nội thông báo tăng lãi suất huy động kỳ hạn dài")
    mentions = EntityPipeline().extract(unit)
    location = next(
        mention for mention in mentions if mention.entity_type == "LOCATION"
    )

    assert location.eligible_for_event_location is False
