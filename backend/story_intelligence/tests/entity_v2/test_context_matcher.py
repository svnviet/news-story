from story_intelligence.entity import ContextMatcher


def test_person_role_context_matches_with_normalized_boundary():
    text = "Bộ trưởng Phạm Thị Thanh Trà công bố kế hoạch"
    start = text.index("Phạm")
    end = start + len("Phạm Thị Thanh Trà")

    matches = ContextMatcher().match(text, start, end)

    assert matches[0].rule_id == "person.role-before-name"
    assert matches[0].entity_type == "PERSON"
    assert matches[0].matched_pattern == "Bộ trưởng"


def test_context_does_not_cross_sentence_punctuation():
    text = "Bộ trưởng phát biểu. Phạm Thị Thanh Trà công bố kế hoạch"
    start = text.index("Phạm")
    end = start + len("Phạm Thị Thanh Trà")

    matches = ContextMatcher().match(text, start, end)

    assert "person.role-before-name" not in {match.rule_id for match in matches}
