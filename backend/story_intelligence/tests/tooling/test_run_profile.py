import pytest

from story_intelligence.tests.tooling.run_profile import marker_expression


@pytest.mark.test_id("DET-PROFILE-001")
@pytest.mark.parametrize("profile", ["pr-fast", "stage-development", "stage-closure"])
def test_stage_profiles_require_and_include_an_implemented_stage(profile):
    expression = marker_expression(profile, "fact_relationships")
    assert "fact_relationships" in expression and "diagnostic" in marker_expression("nightly", None)


@pytest.mark.test_id("DET-PROFILE-002")
def test_invalid_or_missing_profile_inputs_fail_closed():
    with pytest.raises(ValueError):
        marker_expression("pr-fast", None)
    with pytest.raises(ValueError):
        marker_expression("unknown", None)


@pytest.mark.test_id("DET-PROFILE-003")
def test_nightly_and_release_profiles_are_explicit():
    assert marker_expression("nightly", None) == "determinism or diagnostic or slow"
    assert marker_expression("release", None) == "not diagnostic"
