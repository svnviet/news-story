import pytest
from pipeline.entity import ContextMatcher, EntityTypeResolver
from pipeline.entity.pipeline import EntityPipeline

from .helpers import StaticProvider, evidence, organization_candidate


@pytest.mark.parametrize(
    ("text", "candidate_surface", "expected_surface"),
    [
        (
            "Cục Đường bộ Việt Nam công bố kế hoạch bảo trì quốc lộ",
            "Đường bộ Việt Nam",
            "Cục Đường bộ Việt Nam",
        ),
        (
            "Bộ Nông nghiệp và Phát triển Nông thôn công bố kế hoạch mới",
            "Nông nghiệp",
            "Bộ Nông nghiệp và Phát triển Nông thôn",
        ),
        (
            "Cục Nghiên cứu và Phát triển về Hạ tầng công bố kế hoạch mới",
            "Nghiên cứu",
            "Cục Nghiên cứu và Phát triển về Hạ tầng",
        ),
        (
            "Cục Quản lý của Nhà nước công bố kế hoạch mới",
            "Quản lý",
            "Cục Quản lý của Nhà nước",
        ),
        (
            "Cục Đường bộ Việt Nam, đơn vị này công bố kế hoạch mới",
            "Đường bộ Việt Nam",
            "Cục Đường bộ Việt Nam",
        ),
        (
            "Bộ Nông nghiệp. Chính phủ công bố kế hoạch mới",
            "Nông nghiệp",
            "Bộ Nông nghiệp",
        ),
    ],
)
def test_consume_marker_expands_boundary_without_swallowing_clause(
    text, candidate_surface, expected_surface
):
    candidate = organization_candidate(text, candidate_surface)

    result = EntityTypeResolver().expand_boundaries(text, [candidate])[0]

    expected_start = text.index(expected_surface)
    expected_end = expected_start + len(expected_surface)
    assert result.source == "boundary_expansion"
    assert result.start == expected_start
    assert result.end == expected_end
    assert result.text == expected_surface
    assert text[result.start : result.end] == result.text


def test_pipeline_emits_expanded_evidence_and_article_offsets():
    text = "Bộ Nông nghiệp và Phát triển Nông thôn công bố kế hoạch mới"
    value = organization_candidate(text, "Nông nghiệp")
    unit = evidence(text)

    mentions = EntityPipeline(providers=[StaticProvider(value)]).extract(unit)

    assert len(mentions) == 1
    mention = mentions[0]
    expected = "Bộ Nông nghiệp và Phát triển Nông thôn"
    assert mention.text == expected
    assert mention.start == 0
    assert mention.end == len(expected)
    assert mention.article_start == unit.start_offset
    assert mention.article_end == unit.start_offset + len(expected)
    assert unit.text[mention.start : mention.end] == mention.text
    assert "boundary_expansion" in mention.candidate_sources


def test_consume_marker_is_exposed_by_rule_contract():
    rule = next(
        rule
        for rule in ContextMatcher().list_rules()
        if rule.rule_id == "organization.consume-leading-marker"
    )

    payload = rule.to_dict()

    assert payload["consume_marker"] is True
    assert payload["expand_right"] is True


@pytest.mark.parametrize(
    ("text", "candidate_surface", "expected_surface"),
    [
        (
            "Quan hệ giữa Bộ Công an Việt Nam và các cơ quan Brazil đang phát triển",
            "Công an Việt Nam",
            "Bộ Công an Việt Nam",
        ),
        (
            "Ảnh: Bộ Công an Trong đó, lực lượng tập trung tuyên truyền",
            "Công an",
            "Bộ Công an",
        ),
        (
            "Trường Đại học Phòng cháy chữa cháy sẽ trở thành Học viện",
            "Đại học Phòng",
            "Trường Đại học Phòng cháy chữa cháy",
        ),
        (
            "Viện Sở hữu trí tuệ quốc gia - Bộ Khoa học và Công nghệ",
            "Sở",
            "Viện Sở hữu trí tuệ quốc gia",
        ),
        (
            "Trường Đại học Y khoa Phạm Ngọc Thạch 3 năm gần đây",
            "Đại học Y",
            "Trường Đại học Y khoa Phạm Ngọc Thạch",
        ),
    ],
)
def test_real_data_expansion_stops_at_clause_time_or_next_organization(
    text, candidate_surface, expected_surface
):
    value = organization_candidate(text, candidate_surface)

    result = EntityTypeResolver().expand_boundaries(text, [value])[0]

    assert result.text == expected_surface
    assert text[result.start : result.end] == result.text


def test_pipeline_trims_trailing_punctuation_and_organization_connector():
    text = "Bộ Công an và đại diện phát biểu"
    value = organization_candidate(text, "Bộ Công an và")
    value.source = "org_pattern"
    value.end += 1
    value.text = text[value.start : value.end]

    mentions = EntityPipeline(providers=[StaticProvider(value)]).extract(evidence(text))

    assert [mention.text for mention in mentions] == ["Bộ Công an"]


def test_pipeline_shrinks_clause_tail_already_swallowed_by_provider():
    text = "Ảnh: Bộ Công an Trong đó, lực lượng tập trung tuyên truyền"
    value = organization_candidate(text, "Bộ Công an Trong đó")
    value.source = "org_pattern"

    mentions = EntityPipeline(providers=[StaticProvider(value)]).extract(evidence(text))

    assert [mention.text for mention in mentions] == ["Bộ Công an"]


@pytest.mark.parametrize(
    "text",
    [
        "Bộ trưởng Bộ Công an yêu cầu bảo đảm an toàn",
        "Ông A là Ủy viên Ban Chấp hành Đảng bộ TPHCM, Chánh Văn phòng Thành ủy",
        "Bộ trưởng phát biểu tại Trường Đại học Khoa học Tự nhiên",
    ],
)
def test_structural_organization_is_not_resolved_as_person(text):
    markers = (
        "Bộ Công an",
        "Ban Chấp hành Đảng bộ TPHCM",
        "Trường Đại học Khoa học Tự nhiên",
    )
    surface = next(marker for marker in markers if marker in text)
    value = organization_candidate(text, surface)
    value.source = "org_pattern"

    mentions = EntityPipeline(providers=[StaticProvider(value)]).extract(evidence(text))

    assert len(mentions) == 1
    assert mentions[0].text == surface
    assert mentions[0].entity_type == "ORGANIZATION"
