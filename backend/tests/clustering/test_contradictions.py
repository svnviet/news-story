import pytest

from pipeline.clustering.similarity_calculator import SimilarityCalculator


def contradictions(left, right):
    return SimilarityCalculator._contradictions(left, right, None, None)


@pytest.mark.parametrize(
    "left, right",
    [
        ("Mở rộng điều tra vụ hóa đơn khống", "Đường dây hóa đơn hơn 665 tỷ đồng"),
        ("Giá vàng tăng mạnh", "Giám đốc công ty vàng nói gì"),
        ("Đội tuyển thắng lớn", "Lịch thi đấu tháng 12"),
    ],
)
def test_words_that_differ_only_in_accents_do_not_contradict(left, right):
    assert contradictions(left, right) == []


@pytest.mark.parametrize(
    "left, right, code",
    [
        ("Giá vàng TĂNG, mạnh", "Giá vàng giảm sâu", "ACTION_INCREASE_DECREASE"),
        ("Việt Nam thắng Thái Lan", "Việt Nam thua Thái Lan", "ACTION_WIN_LOSE"),
        ("Hà Nội mở: cầu mới", "Hà Nội đóng cầu mới", "ACTION_OPEN_CLOSE"),
    ],
)
def test_opposite_actions_contradict(left, right, code):
    assert contradictions(left, right) == [code]
