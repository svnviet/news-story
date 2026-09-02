from pipeline.preprocessing import VietnameseNormalizer, normalize_url


def test_normalizer_preserves_raw_entities_and_numbers():
    raw = "<b>Ông Nguyễn Văn A</b> đến Hà Nội ngày 20/7 với 10 người."
    result = VietnameseNormalizer().normalize(raw)
    assert result.original == raw
    assert result.normalized.startswith("ông nguyễn")
    assert "Nguyễn Văn A" in result.entities.people
    assert result.entities.person_honorifics["nguyễn văn a"] == "Ông"
    assert "Hà Nội" in result.entities.locations
    assert "10" in result.entities.numbers


def test_url_normalizer_removes_tracking():
    assert (
        normalize_url("HTTPS://Example.COM/a/?utm_source=x&b=2")
        == "https://example.com/a?b=2"
    )


def test_political_organization_and_person_are_classified_separately():
    result = VietnameseNormalizer().normalize(
        "Ban Chấp hành Trung ương Đảng vào Lăng viếng Chủ tịch Hồ Chí Minh"
    )
    assert "Ban Chấp hành Trung ương Đảng" in result.entities.organizations
    assert "Hồ Chí Minh" in result.entities.people
    assert "Hồ Chí Minh" not in result.entities.locations


def test_temporal_suffix_and_incomplete_official_title_are_not_person_names():
    result = VietnameseNormalizer().normalize(
        "Chủ tịch Hồ Chí Minh Sáng 20/7, Bí thư Trung ương dự hội nghị"
    )
    assert result.entities.people == ["Hồ Chí Minh"]


def test_jurisdiction_after_official_title_is_location_not_person():
    result = VietnameseNormalizer().normalize(
        "Bí thư Hà Nội thăm, tặng quà thương binh tiêu biểu"
    )
    assert "Hà Nội" not in result.entities.people
    assert "Hà Nội" in result.entities.locations


def test_organization_with_lowercase_linking_word_is_not_truncated():
    result = VietnameseNormalizer().normalize(
        "Chính phủ thông qua hồ sơ theo đề nghị của Bộ Nội vụ. "
        "Trước đó, Ủy ban Thường vụ Quốc hội đã cho ý kiến."
    )
    assert "Bộ Nội vụ" in result.entities.organizations
    assert "Ủy ban Thường vụ Quốc hội" in result.entities.organizations
    assert "Bộ Nội" not in result.entities.organizations


def test_bare_organization_keyword_is_captured_without_trailing_qualifier():
    result = VietnameseNormalizer().normalize(
        "Chính phủ thông qua hồ sơ. Quốc hội sẽ xem xét sau."
    )
    assert "Chính phủ" in result.entities.organizations
    assert "Quốc hội" in result.entities.organizations


def test_organization_match_does_not_bleed_across_sentence_boundary():
    result = VietnameseNormalizer().normalize(
        "Chính phủ ban hành nghị quyết. Ngày 1/8, các bộ triển khai."
    )
    assert "Chính phủ Ngày" not in result.entities.organizations
    assert all(not org.endswith("Ngày") for org in result.entities.organizations)


def test_legal_document_reference_is_extracted():
    result = VietnameseNormalizer().normalize(
        "Chính phủ ban hành Nghị quyết 205/NQ-CP ngày 1/8/2026 về Đề án 576/ĐA-UBND."
    )
    assert "Nghị quyết 205/NQ-CP" in result.entities.documents
    assert "Đề án 576/ĐA-UBND" in result.entities.documents
