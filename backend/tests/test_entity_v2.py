import pytest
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


@pytest.mark.parametrize(
    ("text", "expected_name", "expected_role"),
    [
        (
            # General Secretary of the Communist Party -- Vietnam's top
            # political title, missing until now, so "Bí thư"/"Phó Bí thư"
            # (the provincial-level title) matched instead and produced no
            # PERSON mention at all.
            "Tổng Bí thư Tô Lâm chủ trì hội nghị Trung ương về công tác cán bộ",
            "Tô Lâm",
            "Tổng Bí thư",
        ),
        (
            # Contains "Bí thư" as a substring -- same truncation class as
            # "Tổng Bí thư" above, but as its own multi-word prefix rather
            # than a continuation, since it isn't "Bí thư" + a fixed tail.
            "Thường trực Ban Bí thư Trần Cẩm Tú chủ trì hội nghị",
            "Trần Cẩm Tú",
            "Thường trực Ban Bí thư",
        ),
        (
            # Highest military rank (Minister of National Defense holds
            # it) -- "Đại tá"/"Thiếu tướng"/"Trung tướng" were listed but
            # the two highest general ranks were not.
            "Đại tướng Phan Văn Giang phát biểu tại hội nghị quân đội",
            "Phan Văn Giang",
            "Đại tướng",
        ),
        (
            "Thượng tướng Trần Quốc Tỏ chủ trì cuộc họp về an ninh trật tự",
            "Trần Quốc Tỏ",
            "Thượng tướng",
        ),
        (
            "Trung tá Nguyễn Văn An được khen thưởng vì thành tích xuất sắc",
            "Nguyễn Văn An",
            "Trung tá",
        ),
        (
            "Thiếu tá Lê Thị Bình nhận nhiệm vụ mới tại đơn vị",
            "Lê Thị Bình",
            "Thiếu tá",
        ),
        (
            # Party Central Committee department head -- "Trưởng Ban" needs
            # its own continuation words (Tổ chức/Tuyên giáo/Nội chính/Dân
            # vận) since "Trung ương" alone isn't enough to bridge to the
            # capitalized name.
            "Trưởng Ban Tổ chức Trung ương Lê Minh Hưng công bố quyết định",
            "Lê Minh Hưng",
            "Trưởng Ban Tổ chức Trung ương",
        ),
        (
            "Chánh án Tòa án nhân dân tối cao Lê Minh Trí trình bày báo cáo",
            "Lê Minh Trí",
            "Chánh án Tòa án nhân dân tối cao",
        ),
        (
            "Viện trưởng Viện kiểm sát nhân dân tối cao Nguyễn Huy Tiến phát biểu",
            "Nguyễn Huy Tiến",
            "Viện trưởng Viện kiểm sát nhân dân tối cao",
        ),
        (
            "Đại sứ Nguyễn Quốc Dũng tham dự lễ ký kết hợp tác song phương",
            "Nguyễn Quốc Dũng",
            "Đại sứ",
        ),
        (
            # Long compound body name -- needs its own full-phrase
            # continuation (same convention as "Quốc hội Lào"), not just
            # "Trung ương" bare, since "Ủy ban"/"Mặt trận"/"Tổ quốc"/"Việt
            # Nam" aren't otherwise recognized continuation words.
            "Chủ tịch Ủy ban Trung ương Mặt trận Tổ quốc Việt Nam Đỗ Văn Chiến phát biểu",
            "Đỗ Văn Chiến",
            "Chủ tịch Ủy ban Trung ương Mặt trận Tổ quốc Việt Nam",
        ),
    ],
)
def test_role_is_kept_separate_from_person_name_for_senior_titles(
    text, expected_name, expected_role
):
    mentions = EntityPipeline().extract(_evidence(text))
    person = next(m for m in mentions if m.entity_type == "PERSON")
    assert person.text == expected_name
    assert expected_role not in person.text
    assert person.role_mentions and person.role_mentions[0].text == expected_role


def test_ambassador_with_an_embedded_country_clause_is_a_known_limitation():
    """"Đại sứ [nước] tại [nước]" (e.g. "Đại sứ Việt Nam tại Hoa Kỳ") inserts
    a location clause between the title and the name -- PatternProvider's
    continuation mechanism only ever chains fixed *words*, not a country name
    that varies per sentence, so this genuinely does not resolve today (see
    PatternProvider's own docstring: a curated org/country gazetteer would be
    needed, not a smarter regex). Documented here so a future attempt to
    "fix" it doesn't get re-litigated from scratch, and so this stays a
    conscious gap rather than a silent one."""
    mentions = EntityPipeline().extract(
        _evidence("Đại sứ Việt Nam tại Hoa Kỳ Nguyễn Quốc Dũng tham dự lễ ký kết")
    )
    person = next(m for m in mentions if m.entity_type == "PERSON")
    assert person.text != "Nguyễn Quốc Dũng"
