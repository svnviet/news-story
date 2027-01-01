"""Any name inside another name, at any depth; what is not certain is marked, what was
learnt from reviews is applied. The sentences are written for the test."""

from types import SimpleNamespace

from clients.kie_client import KieClient
from pipeline.entity import mention_patterns
from pipeline.entity.mention_rows import mention_rows


def unit(text):
    return SimpleNamespace(text=text, section="body", sentence_index=0)


def entity(kind, name, role=None):
    return {"type": kind, "canonical": name, "text": name, **({"role": role} if role else {})}


def rows_of(entities, text, **knowledge):
    return mention_rows(entities, [unit(text)], **knowledge)


def tree(rows):
    """``{text: (type, text of the parent)}``."""
    return {r["text"]: (r["type"], None if r["parent"] is None else rows[r["parent"]]["text"]) for r in rows}


def test_names_are_nested_to_any_depth_under_the_nearest_one():
    found = [entity("LOCATION", "Hà Nội"), entity("ORGANIZATION", "Đại học Quốc gia Hà Nội"),
             entity("ORGANIZATION", "Trường Luật Đại học Quốc gia Hà Nội")]
    rows = rows_of(found, "Trường Luật Đại học Quốc gia Hà Nội khai giảng.")
    assert tree(rows) == {
        "Trường Luật Đại học Quốc gia Hà Nội": ("ORGANIZATION", None),
        "Đại học Quốc gia Hà Nội": ("ORGANIZATION", "Trường Luật Đại học Quốc gia Hà Nội"),
        "Hà Nội": ("LOCATION", "Đại học Quốc gia Hà Nội")}
    assert [r["role"] for r in rows] == ["SUBJECT", "PART_OF_NAME", "PART_OF_NAME"]
    assert all(r["parent"] is None or r["parent"] < i for i, r in enumerate(rows))


def test_a_word_of_a_persons_name_is_kept_as_a_word_not_as_a_country():
    rows = rows_of([entity("PERSON", "Nguyễn Đức Tâm")], "Ông Nguyễn Đức Tâm nói.")
    assert tree(rows)["Đức"] == ("NONE", "Nguyễn Đức Tâm")
    assert rows[1]["role"] == "PART_OF_NAME" and rows[1]["uncertain"] is None


def test_a_person_in_a_schools_name_is_found_and_asked_about():
    rows = rows_of([entity("ORGANIZATION", "Trường THPT Nguyễn Trãi")], "Trường THPT Nguyễn Trãi khai giảng.")
    assert tree(rows)["Nguyễn Trãi"] == ("PERSON", "Trường THPT Nguyễn Trãi")
    assert rows[1]["uncertain"] == "INNER_NAME"


def test_a_province_is_not_taken_for_a_person():
    rows = rows_of([entity("ORGANIZATION", "Đại học Quốc gia Hà Nội")], "Đại học Quốc gia Hà Nội họp.")
    assert "Hà Nội" not in tree(rows)


def test_a_reviewed_name_is_found_inside_a_longer_one():
    rows = rows_of([entity("ORGANIZATION", "Ủy ban Đối ngoại Quốc hội")], "Ủy ban Đối ngoại Quốc hội họp.",
                   approved={"Quốc hội": ("ORGANIZATION", "Quốc hội")})
    assert tree(rows)["Quốc hội"] == ("ORGANIZATION", "Ủy ban Đối ngoại Quốc hội")


def test_capitals_alone_do_not_make_it_certain():
    rows = rows_of([entity("LOCATION", "Việt Nam", "PART_OF_NAME")], "Chương trình Tin Dùng Việt Nam 2026.")
    assert (rows[0]["role"], rows[0]["uncertain"]) == ("PART_OF_NAME", "CAPITALS_ONLY")


def test_one_span_read_as_two_types_is_not_certain():
    rows = rows_of([entity("PERSON", "Hồng Hà"), entity("ORGANIZATION", "Hồng Hà")], "Hồng Hà công bố.")
    assert [r["uncertain"] for r in rows] == ["TWO_TYPES", "TWO_TYPES"]


def pattern(**values):
    return {"left": "", "right": "", "parent_head": "", "inner_type": "", "type": None, "role": None, **values}


def test_each_row_carries_the_words_around_it_with_their_punctuation():
    rows = rows_of([entity("LOCATION", "Huế")], "Đoàn công tác đã đến Huế vào sáng nay.")
    assert (rows[0]["left"], rows[0]["right"]) == ("tác đã đến", "vào sáng nay")
    rows = rows_of([entity("PERSON", "Trần Mai")], "Ảnh: Trần Mai")
    assert (rows[0]["left"], rows[0]["right"]) == ("Ảnh:", "")


def test_a_learnt_pattern_answers_and_settles_the_doubt():
    learnt = pattern(parent_head="trường thpt", inner_type="PERSON", type="PERSON")
    rows = rows_of([entity("ORGANIZATION", "Trường THPT Nguyễn Trãi")], "Trường THPT Nguyễn Trãi khai giảng.",
                   patterns=[learnt])
    assert (rows[1]["uncertain"], rows[1]["role"]) == (None, "PART_OF_NAME")


def test_a_learnt_head_finds_a_name_no_list_holds():
    learnt = pattern(parent_head="giải thưởng", type="PERSON")
    rows = rows_of([entity("ORGANIZATION", "Giải thưởng Kovalevskaia")], "Giải thưởng Kovalevskaia được trao.",
                   patterns=[learnt])
    assert tree(rows)["Kovalevskaia"] == ("PERSON", "Giải thưởng Kovalevskaia")


def test_punctuation_before_a_name_is_part_of_the_condition():
    learnt = pattern(left="ảnh :", type="PERSON", role="PHOTO_CREDIT")
    who = [entity("PERSON", "Trần Mai")]
    assert rows_of(who, "Ảnh: Trần Mai", patterns=[learnt])[0]["role"] == "PHOTO_CREDIT"
    assert rows_of(who, "Xem hình ảnh Trần Mai.", patterns=[learnt])[0]["role"] == "SUBJECT"


def test_the_more_specific_pattern_wins_and_equals_that_disagree_are_asked_about():
    text = "Toàn cảnh, nguồn Huế cung cấp."
    place = [entity("LOCATION", "Huế")]
    wide = pattern(left="nguồn", type="LOCATION", role="PHOTO_CREDIT")
    narrow = pattern(left="nguồn", right="cung", type="LOCATION", role="SUBJECT")
    assert rows_of(place, text, patterns=[wide])[0]["role"] == "PHOTO_CREDIT"
    assert rows_of(place, text, patterns=[wide, narrow])[0]["role"] == "SUBJECT"
    other = pattern(right="cung", type="LOCATION", role="SUBJECT")
    assert rows_of(place, text, patterns=[wide, other])[0]["uncertain"] == "PATTERNS_DISAGREE"


def test_the_bridge_reads_only_active_patterns_from_kie():
    client = KieClient("http://kie", "key")
    asked = []
    client._call = lambda path, body=None: asked.append(path) or []
    assert client.mention_patterns() == [] and asked == ["/v1/mention-patterns?status=active"]


def test_patterns_that_cannot_be_read_keep_the_last_ones():
    answers = [[pattern(left="nguồn")], OSError()]

    def load():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    mention_patterns.configure(load)
    try:
        first = mention_patterns.get_patterns()
        mention_patterns._expires = 0.0
        assert mention_patterns.get_patterns() == first == [pattern(left="nguồn")]
    finally:
        mention_patterns.configure(None)


def test_a_person_listed_inside_an_organisation_is_asked_about_unless_reviewed():
    found = [entity("PERSON", "Hồng Thịnh"), entity("ORGANIZATION", "Công ty Phú Hồng Thịnh")]
    text = "Công ty Phú Hồng Thịnh khai trương."
    assert rows_of(found, text)[1]["uncertain"] == "INNER_NAME"
    assert rows_of(found, text, approved={"Hồng Thịnh": ("PERSON", "Hồng Thịnh")})[1]["uncertain"] is None


def test_the_words_of_a_word_of_a_name_are_not_names_either():
    found = [entity("PERSON", "Lê Hà Nam"), entity("LOCATION", "Hà Nam"), entity("LOCATION", "Nam")]
    assert [r["type"] for r in rows_of(found, "Ông Lê Hà Nam nói.")] == ["PERSON", "NONE", "NONE"]


def test_a_name_inside_a_titled_person_is_not_taken_for_a_mere_word():
    found = [entity("PERSON", "Tổng thống Volodymyr Zelensky"), entity("PERSON", "Volodymyr Zelensky")]
    inner = rows_of(found, "Tổng thống Volodymyr Zelensky đến.")[1]
    assert (inner["type"], inner["uncertain"]) == ("PERSON", "INNER_NAME")
    found = [entity("PERSON", "Chủ tịch tỉnh Cà Mau"), entity("LOCATION", "Cà Mau")]
    inner = rows_of(found, "Chủ tịch tỉnh Cà Mau nói.")[1]
    assert (inner["type"], inner["uncertain"]) == ("LOCATION", "INNER_NAME")


def test_one_word_of_a_persons_name_listed_again_is_only_a_word():
    found = [entity("PERSON", "Liam Draper"), entity("PERSON", "Draper")]
    assert rows_of(found, "Liam Draper ghi bàn.")[1]["type"] == "NONE"
