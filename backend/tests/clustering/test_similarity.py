from datetime import datetime, timezone

from domain.source_item import SourceItem
from pipeline.clustering.similarity_calculator import SimilarityCalculator
from pipeline.preprocessing import VietnameseNormalizer, normalize_title_for_match


def item(identifier, title, category="thoi-su"):
    model = SourceItem(
        _id=identifier,
        source_id="x",
        canonical_url="https://x",
        title_raw=title,
        category_id=category,
        published_at=datetime.now(timezone.utc),
    )
    model.title_enriched = VietnameseNormalizer().normalize(title)
    return model


def content_item(identifier, title, content, category="thoi-su"):
    model = item(identifier, title, category)
    model.content_text = content
    return model


def test_same_event_scores_higher_than_same_category_only():
    calculator = SimilarityCalculator()
    anchor = item("1", "Hà Nội tạm đóng tuyến đường X từ ngày 20/7")
    same = item("2", "Tuyến đường X tại Hà Nội tạm đóng từ 20/7")
    other = item("3", "Bệnh viện mới bắt đầu hoạt động tại Đà Nẵng")
    assert (
        calculator.calculate(anchor, same).score
        > calculator.calculate(anchor, other).score
    )
    assert calculator.calculate(anchor, same).score >= 0.62


def test_missing_entity_and_category_do_not_zero_out_similarity_evidence():
    calculator = SimilarityCalculator()
    left = item("1", "Tây Ban Nha vô địch World Cup 2026", category="the-thao")
    right = item(
        "2",
        "Tây Ban Nha vô địch World Cup 2026 với chiến thắng trước Argentina",
        category=None,
    )
    assert calculator.calculate(left, right).score >= 0.58


def test_title_match_normalization_removes_editorial_labels_and_accents():
    assert (
        normalize_title_for_match("NÓNG - Cập nhật: Hà Nội đóng đường!")
        == "ha noi dong duong"
    )


def test_character_vector_handles_cross_publisher_title_variants():
    calculator = SimilarityCalculator()
    left = item("1", "NÓNG: Hà Nội tạm đóng tuyến đường X từ ngày 20/7")
    right = item("2", "Ha Noi tam dong tuyen duong X trong ngay 20-7")
    result = calculator.calculate(left, right)
    assert result.title_char_similarity > 0.65
    assert result.score >= 0.52


def test_same_named_person_in_same_news_cycle_is_mergeable():
    calculator = SimilarityCalculator()
    now = datetime.now(timezone.utc)
    left = item("1", "Thủ tướng Phạm Minh Chính chủ trì phiên họp Chính phủ")
    right = item("2", "Thủ tướng Phạm Minh Chính yêu cầu đẩy nhanh giải ngân")
    left.published_at = now
    right.published_at = now
    result = calculator.calculate(left, right)
    # "Chính phủ" is a real organization mention only in the left title, so it
    # dilutes the raw people+orgs jaccard; the shared person still drives merge
    # eligibility via the dedicated shared_person boost below.
    assert result.subject_similarity >= 0.5
    assert result.score >= 0.52


def test_same_location_alone_does_not_force_event_merge():
    calculator = SimilarityCalculator()
    left = item("1", "Hà Nội mở thêm tuyến xe buýt mới")
    right = item("2", "Hà Nội xử lý một vụ cháy nhà dân")
    assert calculator.calculate(left, right).score < 0.52


def test_shared_topic_phrase_is_supporting_evidence_not_an_auto_merge_floor():
    calculator = SimilarityCalculator()
    left = item("1", "Giá vàng SJC tăng mạnh lên mức kỷ lục", category="kinh-doanh")
    right = item("2", "Người mua xếp hàng khi vàng SJC tăng cao", category="kinh-doanh")
    result = calculator.calculate(left, right)
    assert "SHARED_TOPIC_PHRASE" in result.reason_codes
    assert result.score < 0.52
    assert not result.auto_merge_eligible


def test_accent_folding_does_not_merge_ban_ket_with_tay_ban_nha():
    calculator = SimilarityCalculator()
    left = item(
        "1",
        "Hà Nội, Thể Công Viettel vào bán kết U21 Quốc gia 2026",
        category="the-thao",
    )
    right = item(
        "2",
        "Nhà vô địch Tây Ban Nha về nước như người hùng: Hoàng gia chiêu đãi, uống rượu vang đắt đỏ",
        category="the-thao",
    )
    assert calculator.calculate(left, right).score < 0.42


def test_generic_people_words_do_not_create_chain_cluster():
    calculator = SimilarityCalculator()
    health = item(
        "1",
        "Phường Bình Tân treo thưởng 100 triệu cho khu phố mời người dân khám sức khỏe",
    )
    flood = item("2", "Người dân vùng lũ quét Mường Than khóc nức nở khi về nhà")
    discovery = item(
        "3", "Người dân đào hố trồng cây phát hiện lò nung hàng nghìn năm tuổi"
    )
    body = item("4", "Người đàn ông phát hiện thi thể trong đám lục bình")
    assert calculator.calculate(health, flood).score < 0.42
    assert calculator.calculate(flood, discovery).score < 0.42
    assert calculator.calculate(discovery, body).score < 0.42


def test_generic_tieu_bieu_phrase_does_not_merge_different_city_events():
    calculator = SimilarityCalculator()
    hanoi = item("1", "Bí thư Hà Nội thăm, tặng quà thương binh tiêu biểu")
    tphcm = item(
        "2", "Lãnh đạo Thành ủy TP.HCM thăm, tri ân gia đình chính sách tiêu biểu"
    )
    assert calculator.calculate(hanoi, tphcm).score < 0.42


def test_full_content_vector_recovers_same_event_with_different_headline_angles():
    calculator = SimilarityCalculator()
    shared_event = (
        "Lũ quét xảy ra tại Mường Than sau mưa lớn. Lực lượng cứu hộ đang tìm người mất tích "
        "và hỗ trợ các gia đình trở về khu vực bị thiệt hại."
    )
    left = content_item("1", "Đội cứu hộ tiếp cận bản bị cô lập", shared_event)
    right = content_item(
        "2", "Người dân Mường Than trở về nhà sau thiên tai", shared_event
    )
    result = calculator.calculate(left, right)
    assert result.content_similarity > 0.9
    assert result.score >= 0.52


def test_different_matches_in_same_competition_never_auto_merge():
    calculator = SimilarityCalculator()
    titles = [
        "Nhận định bóng đá Parma vs Cremonese tại Coppa Italy",
        "Nhận định bóng đá Torino vs Monza tại Coppa Italy",
        "Nhận định bóng đá Udinese vs Venezia tại Coppa Italy",
    ]
    items = [
        item(str(index), title, category="the-thao")
        for index, title in enumerate(titles)
    ]
    for left_index, left in enumerate(items):
        for right in items[left_index + 1 :]:
            result = calculator.calculate(left, right)
            assert "SPORTS_MATCHUP_CONFLICT" in result.contradictions
            assert not result.auto_merge_eligible


def test_reversed_team_order_is_the_same_matchup():
    calculator = SimilarityCalculator()
    left = item(
        "1",
        "Nhận định bóng đá Torino vs Monza tại Coppa Italy",
        category="the-thao",
    )
    right = item("2", "Soi kèo Monza vs Torino tại Coppa Italy", category="the-thao")
    result = calculator.calculate(left, right)
    assert "SPORTS_MATCHUP_CONFLICT" not in result.contradictions
