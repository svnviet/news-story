"""Offline corpus extracted from the 1,000-record diagnostic baseline.

The negative cases are recurring NER-only patterns, while positive controls
guard against solving them with an overly broad LOCATION rejection.
"""

import pytest
from pipeline.entity.pipeline import EntityPipeline
from pipeline.entity.providers import RawCandidate

from .helpers import StaticProvider, evidence

KNOWN_FALSE_POSITIVES = (
    pytest.param(
        "Bản tin được công bố vào ngày 4/8 tại Hà Nội", "ngày 4/8", id="temporal-date"
    ),
    pytest.param(
        "Kế hoạch dự kiến hoàn thành đầu năm 2026 theo tiến độ",
        "đầu năm 2026",
        id="temporal-period",
    ),
    pytest.param(
        "Cô thay đổi quan điểm sau tuổi 30 trong cuộc phỏng vấn",
        "tuổi 30",
        id="temporal-age",
    ),
    pytest.param(
        "Trận đấu kết thúc hiệp 1 mà chưa có bàn thắng",
        "hiệp 1",
        id="temporal-match-period",
    ),
    pytest.param(
        "Hội đồng đã ban hành nghị quyết số 310 trong tháng này",
        "số 310",
        id="generic-number",
    ),
    pytest.param(
        "Bị cáo khai đã vay khoản nợ 350 triệu đồng",
        "khoản nợ 350",
        id="generic-amount",
    ),
    pytest.param(
        "Bộ đang lấy ý kiến cho dự án Luật sửa đổi", "dự án Luật", id="generic-project"
    ),
    pytest.param(
        "Lực lượng kiểm tra trên địa bàn trong nhiều ngày",
        "địa bàn",
        id="generic-area-word",
    ),
    pytest.param(
        "Cơ quan chức năng đã triệu tập N.V.H để làm rõ",
        "triệu tập N.V.H",
        id="action-plus-person",
    ),
    pytest.param(
        "Cảnh sát xác định tài xế N.V.P điều khiển phương tiện",
        "tài xế N.V.P",
        id="role-plus-person",
    ),
    pytest.param(
        "Bản tin phát lúc 17h ngày 2.8 trên truyền hình",
        "h ngày 2.8",
        id="truncated-time",
    ),
    pytest.param(
        "Đội tuyển chưa ghi bàn trong H1 của trận đấu", "H1", id="match-half-short"
    ),
    pytest.param(
        "Nhiệt độ phổ biến ở mức 30-33 độ C trong ngày",
        "30-33 độ C",
        id="temperature-range",
    ),
    pytest.param(
        "Hãng tiếp tục kiểm tra dòng máy bay 737 MAX trên toàn cầu",
        "737 MAX",
        id="aircraft-model",
    ),
    pytest.param(
        "Dự án cần tổng vốn khoảng 9.300 tỷ đồng", "9.300 tỷ", id="money-amount"
    ),
    pytest.param(
        "Lưu lượng đo được đạt 1.541 m3 mỗi ngày", "1.541 m3", id="measurement"
    ),
    pytest.param(
        "Tỷ lệ hoàn thành hiện đạt 60,1% theo báo cáo", "60,1%", id="percentage"
    ),
)


def _extract_static_ner_location(text, surface):
    start = text.index(surface)
    value = RawCandidate(surface, start, start + len(surface), "LOCATION", "ner", 0.55)
    return EntityPipeline(providers=[StaticProvider(value)]).extract(evidence(text))


@pytest.mark.parametrize(("text", "surface"), KNOWN_FALSE_POSITIVES)
def test_known_ner_only_false_positive_is_rejected(text, surface):
    mentions = _extract_static_ner_location(text, surface)

    assert not any(
        mention.entity_type == "LOCATION" and mention.text == surface
        for mention in mentions
    )


@pytest.mark.parametrize(
    ("text", "surface"),
    [
        ("Hội nghị được tổ chức tại Hà Nội trong hai ngày", "Hà Nội"),
        ("Đoàn công tác làm việc tại xã Nhân Hòa vào buổi sáng", "xã Nhân Hòa"),
        ("Tàu hàng di chuyển qua eo biển Hormuz an toàn", "eo biển Hormuz"),
    ],
)
def test_ner_only_location_positive_controls_are_preserved(text, surface):
    mentions = _extract_static_ner_location(text, surface)

    assert any(
        mention.entity_type == "LOCATION" and mention.text == surface
        for mention in mentions
    )


def test_leading_connector_is_trimmed_with_offset_preserved():
    text = "Zalo Và Google hợp tác ra mắt trung tâm an toàn số"
    surface = "Và Google"
    start = text.index(surface)
    value = RawCandidate(surface, start, start + len(surface), "PERSON", "ner", 0.55)

    mentions = EntityPipeline(providers=[StaticProvider(value)]).extract(evidence(text))

    assert len(mentions) == 1
    assert mentions[0].text == "Google"
    assert text[mentions[0].start : mentions[0].end] == mentions[0].text
