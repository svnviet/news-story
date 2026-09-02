import pytest
from pydantic import ValidationError
from tests.fixtures.contracts import entity_mention, evidence_unit, source_snapshot


@pytest.mark.test_id("EV-FIXTURE-001")
def test_source_and_evidence_fixtures_are_fixed_and_unicode_exact():
    source = source_snapshot(
        fixture_id="snapshot_min", title="Việt Nam xác nhận thông tin mới."
    )
    evidence = evidence_unit(
        fixture_id="evidence_min", text=source.title_raw, section="title"
    )
    assert source.published_at.isoformat() == "2026-08-07T07:00:00+00:00"
    assert evidence.text[evidence.start_offset : evidence.end_offset] == evidence.text


@pytest.mark.test_id("EE-FIXTURE-001")
def test_mention_fixture_keeps_exact_span_and_optional_link_absent():
    evidence = evidence_unit(
        fixture_id="mention", text="Bộ Công an xác nhận thông tin."
    )
    mention = entity_mention(
        evidence, fixture_id="bca", surface="Bộ Công an", entity_type="ORGANIZATION"
    )
    assert evidence.text[mention.start : mention.end] == mention.text
    assert mention.entity_id is None and mention.link_status == "unresolved"


@pytest.mark.test_id("EV-FIXTURE-002")
def test_invalid_contract_variant_is_explicit():
    with pytest.raises(ValidationError):
        evidence_unit(fixture_id="invalid", text="valid").model_copy(
            update={"start_offset": "bad"}
        ).__class__.model_validate(
            {
                **evidence_unit(fixture_id="invalid", text="valid").model_dump(),
                "start_offset": "bad",
            }
        )
