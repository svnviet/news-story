import hashlib

import pytest

from story_intelligence.domain.evidence import EvidenceUnit
from story_intelligence.entity import EntityPipeline


def unit(text: str) -> EvidenceUnit:
    return EvidenceUnit(
        evidence_id="ev_stage5_6_false_location",
        source_item_id="source-stage5-6",
        section="summary",
        paragraph_index=0,
        sentence_index=0,
        text=text,
        start_offset=0,
        end_offset=len(text),
        content_hash=hashlib.sha256(text.encode()).hexdigest(),
        extractor_version="fixture-v1",
    )


@pytest.mark.parametrize(
    ("text", "false_location"),
    [
        ("Thành phố thực hiện ngay từ quý III.", "quý III"),
        ("Thí sinh xác nhận nhập học lớp 10.", "lớp 10"),
        ("Hoạt động này tuân thủ quy định pháp lý.", "pháp"),
        ("Nghệ sĩ không nhận thù lao biểu diễn.", "lao"),
        ("Hài cốt được nhận dạng qua giám định ADN.", "ADN"),
        ("Đội tuyển tham dự World Cup năm nay.", "World Cup"),
    ],
)
def test_review_confirmed_false_locations_are_not_emitted(text, false_location):
    mentions = EntityPipeline().extract(unit(text))

    assert not any(mention.text == false_location and mention.entity_type == "LOCATION" for mention in mentions)
