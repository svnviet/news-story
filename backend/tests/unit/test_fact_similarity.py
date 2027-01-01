import pytest

from pipeline.entity import vocabulary
from pipeline.facts.fact_similarity import canonical_names, figures, figures_conflict, same_wording


@pytest.mark.parametrize(
    "left, right, conflict",
    [
        ("tổng số mã tăng lên 711 mã", "tổng số mã tăng lên 712 mã", True),
        ("hóa đơn hơn 665 tỷ đồng", "hóa đơn hơn 665,6 tỷ đồng", False),
        ("đạt khoảng 599 tỷ USD", "đạt khoảng 599,12 tỷ USD", False),
        ("tri ân hơn 2500 khách", "tri ân hơn 2.500 khách", False),
        ("Ngày 19/12, công an điều tra", "Công an điều tra Vinh, 46 tuổi", False),
        ("Ngày 16/4/2025 đổi tên", "doanh nghiệp đổi tên", False),
        ("thu 201 hóa đơn", "thu 201 hóa đơn trị giá 665 tỷ", False),
        ("Ngày 12/8, công an khởi tố", "Ngày 12/9, công an khởi tố", False),
        ("Tháng 8/2026 thu 5 tỷ", "Tháng 9/2027 thu 5 tỷ", False),
    ],
)
def test_only_contradicting_figures_block_a_merge(left, right, conflict):
    assert figures_conflict(figures(left), figures(right)) is conflict


def test_a_short_sentence_inside_a_longer_one_is_the_same_fact():
    short = {f"w{n}" for n in range(10)}
    long = short | {f"x{n}" for n in range(20)}
    assert same_wording(short, long)
    assert not same_wording({"w0", "w1", "w2"}, long)


def test_reviewed_aliases_are_read_as_the_canonical_name():
    vocabulary.configure(lambda: [{"name": "Bộ GDĐT", "type": "ORGANIZATION", "canonical": "Bộ Giáo dục và Đào tạo"}])
    try:
        assert canonical_names("Bộ GDĐT công bố") == "Bộ Giáo dục và Đào tạo công bố"
        assert canonical_names("Bộ Giáo dục và Đào tạo công bố") == "Bộ Giáo dục và Đào tạo công bố"
    finally:
        vocabulary.configure(None)


def test_a_law_number_is_not_read_as_a_date():
    assert "2026" in figures("Theo Luật số 53/2026/QH16")


def test_a_date_range_leaves_no_figure():
    assert figures("từ ngày 1/8-31/10 thu hút hơn 1.500 khách") == {"1500"}
