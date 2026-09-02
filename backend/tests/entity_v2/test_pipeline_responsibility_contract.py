"""Golden contract tests for the EntityExtraction responsibility boundary.

These tests intentionally describe the desired behavior before the extractor is
changed.  EntityExtraction identifies mentions and their semantic scope; it does
not classify facts or assign story sections.
"""

import pytest
from pipeline.entity.pipeline import EntityPipeline

from .helpers import evidence


def _mention(mentions, text):
    return next(mention for mention in mentions if mention.text == text)


@pytest.mark.parametrize(
    "text",
    [
        "Bộ Công an và đại diện phát biểu",
        "Bộ Công an Trong đó, lực lượng tập trung tuyên truyền",
    ],
)
def test_organization_boundary_does_not_swallow_connector_or_clause_tail(text):
    mentions = EntityPipeline().extract(evidence(text))

    organization = _mention(mentions, "Bộ Công an")

    assert organization.entity_type == "ORGANIZATION"
    assert organization.entity_subtype == "GOVERNMENT_BODY"
    assert all(
        mention.text not in {"Bộ Công an và", "Bộ Công an Trong đó"}
        for mention in mentions
    )


@pytest.mark.parametrize(
    ("text", "organization_text", "location_text"),
    [
        (
            "Bộ Tư lệnh Thành phố Hồ Chí Minh sẽ tiếp tục mở rộng phạm vi tìm kiếm.",
            "Bộ Tư lệnh Thành phố Hồ Chí Minh",
            "Thành phố Hồ Chí Minh",
        ),
        (
            "UBND tỉnh Bắc Ninh triển khai kế hoạch mới.",
            "UBND tỉnh Bắc Ninh",
            "Bắc Ninh",
        ),
    ],
)
def test_location_inside_government_body_is_nested_not_event_location(
    text, organization_text, location_text
):
    mentions = EntityPipeline().extract(evidence(text))

    organization = _mention(mentions, organization_text)
    location = _mention(mentions, location_text)

    assert organization.entity_type == "ORGANIZATION"
    assert organization.entity_subtype == "GOVERNMENT_BODY"
    assert organization.semantic_scope == "standalone"
    assert location.entity_type == "LOCATION"
    assert location.nested_within_mention_id == organization.mention_id
    assert location.semantic_scope == "embedded_in_organization"
    assert location.eligible_for_cluster_location is False
    assert location.eligible_for_event_location is False


def test_entity_output_does_not_classify_fact_or_choose_story_section():
    text = "Bộ Tư lệnh Thành phố Hồ Chí Minh sẽ tiếp tục mở rộng phạm vi tìm kiếm."

    mentions = EntityPipeline().extract(evidence(text))

    assert mentions
    for mention in mentions:
        payload = mention.model_dump()
        assert "predicate" not in payload
        assert "temporal_status" not in payload
        assert "fact_type" not in payload
        assert "section" not in payload
