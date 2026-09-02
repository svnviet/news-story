"""Small labeled regression benchmark built from observed production errors."""

from pipeline.clustering.similarity_calculator import SimilarityCalculator

from .test_similarity import content_item, item

NEGATIVE_PAIRS = [
    (
        "Hà Nội, Thể Công Viettel vào bán kết U21 Quốc gia 2026",
        "Nhà vô địch Tây Ban Nha về nước như người hùng: Hoàng gia chiêu đãi",
        "the-thao",
    ),
    (
        "Người dân vùng lũ quét Mường Than khóc nức nở khi về nhà",
        "Phường Bình Tân treo thưởng 100 triệu cho khu phố mời người dân khám sức khỏe",
        "thoi-su",
    ),
    (
        "Người dân đào hố trồng cây phát hiện lò nung hàng nghìn năm tuổi",
        "Đi bẫy chim ở TPHCM, người đàn ông phát hiện thi thể trong đám lục bình",
        "thoi-su",
    ),
    (
        "Bí thư Hà Nội thăm, tặng quà thương binh tiêu biểu",
        "Lãnh đạo Thành ủy TP.HCM thăm, tri ân gia đình chính sách tiêu biểu",
        "thoi-su",
    ),
]


def test_observed_false_positive_pairs_are_not_auto_mergeable():
    calculator = SimilarityCalculator()
    for index, (left_title, right_title, category) in enumerate(NEGATIVE_PAIRS):
        result = calculator.calculate(
            item(f"l{index}", left_title, category),
            item(f"r{index}", right_title, category),
        )
        assert not result.auto_merge_eligible, (
            left_title,
            right_title,
            result.model_dump(),
        )


def test_different_headline_angles_with_same_article_evidence_are_mergeable():
    calculator = SimilarityCalculator()
    evidence = (
        "Lũ quét xảy ra tại Mường Than sau mưa lớn. Lực lượng cứu hộ tìm người mất tích, "
        "hỗ trợ người dân trở về nhà và thống kê thiệt hại tại khu vực bị cô lập."
    )
    left = content_item("a", "Đội cứu hộ tiếp cận bản bị cô lập", evidence)
    right = content_item("b", "Người dân Mường Than trở về nhà sau thiên tai", evidence)
    result = calculator.calculate(left, right)
    assert result.auto_merge_eligible
    assert "HIGH_CONTENT_SIMILARITY" in result.reason_codes
