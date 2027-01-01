from learning.patterns import candidates


def answer(text, parent="", answer_type="PERSON", answer_role="PART_OF_NAME", left="", right="", kind="PERSON"):
    return {"text": text, "type": kind, "parent_text": parent, "left": left, "right": right,
            "answer_type": answer_type, "answer_role": answer_role}


def pattern(**values):
    return {"left": "", "right": "", "parent_head": "", "inner_type": "PERSON", "type": "PERSON",
            "role": "PART_OF_NAME", "proposed_by": "learning-engine", **values}


def test_the_words_of_the_longer_name_that_decided_two_different_names_become_a_pattern():
    found = candidates([answer("Nguyễn Trãi", "Trường THPT Nguyễn Trãi"),
                        answer("Lê Lợi", "trường THPT Lê Lợi")])
    assert found == [pattern(parent_head="trường thpt")]


def test_one_name_answered_many_times_teaches_nothing_about_other_names():
    assert candidates([answer("Lê Lợi", "Đường Lê Lợi")] * 3) == []


def test_the_majority_is_proposed_and_a_tie_is_not():
    rows = [answer("A", "Giải A"), answer("B", "Giải B"), answer("C", "Giải C"),
            answer("D", "Giải D", answer_role="SUBJECT")]
    assert candidates(rows) == [pattern(parent_head="giải")]
    assert candidates(rows[2:]) == []


def test_without_a_longer_name_the_word_beside_decides():
    found = candidates([answer("An", left="Thưa ông", answer_role=None, kind="ORGANIZATION"),
                        answer("Bình", left="Ông", answer_role=None, kind="ORGANIZATION")])
    assert found == [pattern(left="ông", role=None, inner_type="ORGANIZATION")]


def test_a_year_is_learnt_as_any_year_and_agreement_alone_is_not_proposed():
    found = candidates([answer("An", right="2026", answer_type="NONE", answer_role=None),
                        answer("Bình", right="2027", answer_type="NONE", answer_role=None)])
    assert found == [pattern(right="_year_", type="NONE", role=None)]
    assert candidates([answer("An", left="ông", answer_role=None), answer("Bình", left="ông", answer_role=None)]) == []


def test_punctuation_keeps_the_word_before_it_and_alone_decides_nothing():
    found = candidates([answer("An", left="Ảnh:", right=",", answer_role="PHOTO_CREDIT"),
                        answer("Bình", left="(Ảnh:", right=",", answer_role="PHOTO_CREDIT")])
    assert found == [pattern(left="ảnh :", role="PHOTO_CREDIT")]


def test_cannot_tell_and_nothing_around_the_name_give_no_pattern():
    assert candidates([answer("A", left="ông", answer_type=None), answer("B", left="ông", answer_type=None)]) == []
    assert candidates([answer("A"), answer("B")]) == []
