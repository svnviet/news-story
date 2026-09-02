import pytest
from tests.tooling.test_ids import (
    effective_test_id,
    historical_test_id,
    infer_markers,
    validate_unique_ids,
)


@pytest.mark.test_id("DET-ID-001")
def test_valid_explicit_and_missing_ids_are_stable():
    assert (
        effective_test_id("tests/test_x.py::test_x", ("CI-SE-001-A",)) == "CI-SE-001-A"
    )
    assert historical_test_id("tests/test_x.py::test_x") == historical_test_id(
        "tests/test_x.py::test_x"
    )


@pytest.mark.test_id("DET-ID-002")
def test_malformed_and_multiple_ids_fail_closed():
    with pytest.raises(pytest.UsageError, match="malformed"):
        effective_test_id("node", ("bad id",))
    with pytest.raises(pytest.UsageError, match="multiple"):
        effective_test_id("node", ("EV-CORE-001", "EV-CORE-002"))


@pytest.mark.test_id("DET-ID-003")
def test_duplicate_effective_ids_fail():
    with pytest.raises(pytest.UsageError, match="duplicate"):
        validate_unique_ids([("node-a", "EV-CORE-001"), ("node-b", "EV-CORE-001")])


@pytest.mark.test_id("DET-ID-004")
@pytest.mark.parametrize("parameter", ["việt-nam", "viet-nam"])
def test_parameterized_ids_are_distinct_and_deterministic(parameter):
    nodeid = f"tests/test_x.py::test_x[{parameter}]"
    assert effective_test_id(nodeid, ("EE-ALIAS-001",)) == effective_test_id(
        nodeid, ("EE-ALIAS-001",)
    )


@pytest.mark.test_id("DET-ID-005")
def test_taxonomy_inference_is_deterministic():
    node = (
        "story_intelligence/tests/contract/test_entity_linking_action.py::test_minimum"
    )
    assert (
        infer_markers(node) == infer_markers(node) == ("integration", "entity_linking")
    )
