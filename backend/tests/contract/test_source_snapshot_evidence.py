import pytest
from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder
from tests.fixtures.contracts import source_snapshot


def build(snapshot):
    return EvidenceUnitBuilder().build(
        source_item_id=snapshot.id,
        sections=[
            ("title", snapshot.title_raw),
            ("summary", snapshot.summary_raw),
            ("body", snapshot.content_text),
        ],
    )


@pytest.mark.test_id("CI-SE-001-A")
def test_minimum_snapshot_preserves_identity_offsets_and_provenance():
    snapshot = source_snapshot(
        fixture_id="ci_se_min", title="Bộ Công an xác nhận kế hoạch mới hôm nay."
    )
    [unit] = build(snapshot)
    assert unit.source_item_id == snapshot.id
    assert snapshot.title_raw[unit.start_offset : unit.end_offset] == unit.text


@pytest.mark.test_id("CI-SE-001-B")
def test_full_snapshot_orders_sections_and_does_not_mutate_input():
    snapshot = source_snapshot(
        fixture_id="ci_se_full",
        title="Tiêu đề có đủ nội dung để tạo evidence hợp lệ.",
        summary="Tóm tắt có đủ nội dung để tạo evidence hợp lệ.",
        body="Nội dung có đủ thông tin để tạo evidence hợp lệ.",
    )
    before = snapshot.model_copy(deep=True)
    units = build(snapshot)
    assert [unit.section for unit in units] == ["title", "summary", "body"]
    assert snapshot == before


@pytest.mark.test_id("CI-SE-001-C")
def test_optional_and_empty_sections_fail_closed_to_empty_output():
    snapshot = source_snapshot(fixture_id="ci_se_empty", title="", summary="", body="")
    assert build(snapshot) == []


@pytest.mark.test_id("CI-SE-001-D")
def test_evidence_serialization_round_trip_and_repeated_order_are_stable():
    snapshot = source_snapshot(
        fixture_id="ci_se_roundtrip",
        title="Việt Nam công bố một kế hoạch quan trọng mới.",
    )
    first, second = build(snapshot), build(snapshot)
    assert [item.model_dump_json() for item in first] == [
        item.model_dump_json() for item in second
    ]
    assert [
        type(item).model_validate_json(item.model_dump_json()) for item in first
    ] == first
