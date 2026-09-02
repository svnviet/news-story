import pytest
from pipeline.entity.pipeline import EntityPipeline
from pipeline.entity.providers import RawCandidate
from tests.fixtures.contracts import evidence_unit


class FixedProvider:
    def __init__(self, candidates):
        self.candidates = candidates

    def find(self, evidence):
        return list(self.candidates)


@pytest.mark.test_id("CI-EE-001-A")
def test_exact_evidence_span_becomes_provenance_preserving_mention():
    unit = evidence_unit(
        fixture_id="ci_ee", text="Bộ Công an xác nhận kế hoạch.", start_offset=50
    )
    raw = RawCandidate("Bộ Công an", 0, 11, "ORGANIZATION", "org_pattern", 0.9)
    [mention] = EntityPipeline(providers=[FixedProvider([raw])]).extract(unit)
    assert mention.evidence_id == unit.evidence_id
    assert unit.text[mention.start : mention.end] == mention.text
    assert (mention.article_start, mention.article_end) == (50, 60)


@pytest.mark.test_id("CI-EE-001-B")
def test_empty_candidate_collection_is_valid_and_input_is_immutable():
    unit = evidence_unit(
        fixture_id="ci_ee_empty", text="Không có tên riêng trong bằng chứng này."
    )
    before = unit.model_copy(deep=True)
    assert EntityPipeline(providers=[FixedProvider([])]).extract(unit) == []
    assert unit == before


@pytest.mark.test_id("CI-EE-001-C")
@pytest.mark.parametrize("start,end", [(-1, 4), (5, 5), (0, 999)])
def test_malformed_producer_candidate_is_rejected_with_error_contract(start, end):
    unit = evidence_unit(fixture_id="ci_ee_bad", text="Bộ Công an xác nhận kế hoạch.")
    raw = RawCandidate("bad", start, end, "ORGANIZATION", "org_pattern", 0.9)
    diagnostics = []
    assert (
        EntityPipeline(providers=[FixedProvider([raw])]).extract(unit, diagnostics)
        == []
    )
    assert diagnostics[0]["code"] == "INVALID_ENTITY_SPAN"


@pytest.mark.test_id("CI-EE-001-D")
def test_duplicate_candidates_deduplicate_deterministically():
    unit = evidence_unit(fixture_id="ci_ee_dup", text="Bộ Công an xác nhận kế hoạch.")
    raw = RawCandidate("Bộ Công an", 0, 11, "ORGANIZATION", "org_pattern", 0.9)
    first = EntityPipeline(providers=[FixedProvider([raw, raw])]).extract(unit)
    second = EntityPipeline(providers=[FixedProvider([raw, raw])]).extract(unit)
    assert first == second and len(first) == 1
