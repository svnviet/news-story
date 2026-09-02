from domain.evidence import EvidenceUnit
from pipeline.entity.pipeline import EntityPipeline
from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder


def _evidence(text: str, source_item_id="item-1") -> EvidenceUnit:
    [unit] = EvidenceUnitBuilder().build(
        source_item_id=source_item_id,
        sections=[("title", text), ("summary", ""), ("body", "")],
    )
    return unit


def test_mention_text_always_matches_evidence_slice():
    evidence = _evidence(
        "Bộ trưởng Bộ Nội vụ Phạm Thị Thanh Trà công bố kế hoạch cải cách hành chính quốc gia"
    )
    mentions = EntityPipeline().extract(evidence)
    assert mentions
    for mention in mentions:
        assert evidence.text[mention.start : mention.end] == mention.text
        assert mention.article_start == evidence.start_offset + mention.start
        assert mention.article_end == evidence.start_offset + mention.end


def test_role_is_kept_separate_from_person_name():
    evidence = _evidence(
        "Bộ trưởng Phạm Thị Thanh Trà công bố kế hoạch cải cách hành chính quốc gia"
    )
    mentions = EntityPipeline().extract(evidence)
    person = next(m for m in mentions if m.entity_type == "PERSON")
    assert person.text == "Phạm Thị Thanh Trà"
    assert "Bộ trưởng" not in person.text
    assert person.role_mentions and person.role_mentions[0].text == "Bộ trưởng"


def test_organization_bridges_va_connector_between_capitalized_fragments():
    # "và" only bridges two *capitalized* org fragments -- it does not solve
    # compound names with unlisted lowercase interior syllables (documented
    # limitation in PatternProvider's docstring).
    evidence = _evidence(
        "Bộ Tài chính và Ngân hàng Nhà nước công bố báo cáo hợp tác mới"
    )
    mentions = EntityPipeline().extract(evidence)
    org = next((m for m in mentions if m.entity_type == "ORGANIZATION"), None)
    assert org is not None
    assert org.text == "Bộ Tài chính và Ngân"
    assert "hàng" not in org.text


def test_government_body_boundary_keeps_lowercase_ngoai_giao_suffix():
    evidence = _evidence("Bộ Ngoại giao đã tổ chức Hội nghị Ngoại vụ toàn quốc.")

    mentions = EntityPipeline().extract(evidence)

    assert any(
        value.text == "Bộ Ngoại giao" and value.entity_type == "ORGANIZATION"
        for value in mentions
    )
    assert not any(value.text == "Bộ Ngoại" for value in mentions)


def test_jurisdiction_after_title_resolves_as_location_not_person():
    evidence = _evidence(
        "Bí thư Hà Nội thăm và tặng quà thương binh tiêu biểu nhân dịp lễ lớn"
    )
    mentions = EntityPipeline().extract(evidence)
    ha_noi = [m for m in mentions if m.text == "Hà Nội"]
    assert ha_noi
    assert ha_noi[0].entity_type == "LOCATION"
    assert ha_noi[0].type_status == "resolved"


def test_location_inside_organization_is_kept_as_nested_mention():
    evidence = _evidence(
        "Ngân hàng Hà Nội thông báo tăng lãi suất huy động kỳ hạn dài cho khách hàng"
    )
    mentions = EntityPipeline().extract(evidence)
    org = next(m for m in mentions if m.entity_type == "ORGANIZATION")
    location = next(m for m in mentions if m.entity_type == "LOCATION")
    assert org.text == "Ngân hàng Hà Nội"
    assert location.text == "Hà Nội"
    assert location.nested_within_mention_id == org.mention_id
    assert location.semantic_scope == "embedded_in_organization"
    assert location.eligible_for_cluster_location is False
    assert location.eligible_for_event_location is False
    assert org.semantic_scope == "standalone"


def test_overlap_resolution_is_independent_of_provider_order():
    evidence = _evidence(
        "Ngân hàng Hà Nội thông báo tăng lãi suất huy động kỳ hạn dài cho khách hàng"
    )
    pipeline = EntityPipeline()
    forward = pipeline.extract(evidence)
    reverse = EntityPipeline(providers=list(reversed(pipeline.providers))).extract(
        evidence
    )

    def contract(mentions):
        return [
            (
                mention.text,
                mention.entity_type,
                mention.boundary_status,
                mention.semantic_scope,
                mention.eligible_for_cluster_location,
            )
            for mention in mentions
        ]

    assert contract(forward) == contract(reverse)


def test_international_location_is_found_via_geo_resolver():
    evidence = _evidence(
        "Chính sách thương mại mới giữa Việt Nam và Hoa Kỳ được công bố hôm nay tại hội nghị"
    )
    mentions = EntityPipeline().extract(evidence)
    texts = {m.text for m in mentions if m.entity_type == "LOCATION"}
    assert "Hoa Kỳ" in texts


def test_no_mentions_get_entity_id_or_link_status_resolved_yet():
    evidence = _evidence(
        "Thủ tướng Phạm Minh Chính chủ trì hội nghị quan trọng của chính phủ"
    )
    mentions = EntityPipeline().extract(evidence)
    assert mentions
    assert all(m.entity_id is None and m.link_status == "unresolved" for m in mentions)
