from pipeline.entity.name_filters import keep_names, strip_degrees
from pipeline.preprocessing.entity_extractor import EntityExtractor


def entity(kind, name, method="rule_entity"):
    return {"type": kind, "canonical": name, "methods": [method]}


def names(entities, text, approved=()):
    return [e["canonical"] for e in keep_names(entities, text, approved)]


def roles(entities, text):
    return {e["canonical"]: e.get("role") for e in keep_names(entities, text)}


def test_a_picture_credit_stays_a_person_with_that_role():
    found = [entity("PERSON", "Trần Mai"), entity("PERSON", "Đức Tâm")]
    text = "Ông Đức Tâm phát biểu - Ảnh: TRẦN MAI"
    assert roles(found, text) == {"Trần Mai": "PHOTO_CREDIT", "Đức Tâm": None}
    assert roles(found, text + "\nBà Trần Mai cho biết.") == {"Trần Mai": None, "Đức Tâm": None}


def test_single_word_read_as_a_person():
    found = [entity("PERSON", "Bằng"), entity("PERSON", "DHL"), entity("PERSON", "Hường")]
    text = "Bằng cách này, hãng DHL cùng bà Hường ký kết."
    assert names(found, text) == ["Hường"]
    assert names(found, text, approved={"DHL"}) == ["DHL", "Hường"]


def test_organisation_written_only_inside_a_longer_one():
    found = [entity("ORGANIZATION", "Quốc hội"), entity("ORGANIZATION", "Văn phòng Quốc hội")]
    assert names(found, "Văn phòng Quốc hội họp.") == ["Văn phòng Quốc hội"]
    assert names(found, "Văn phòng Quốc hội trình Quốc hội.") == ["Quốc hội", "Văn phòng Quốc hội"]


def test_name_glued_from_two_lines_is_dropped():
    assert names([entity("ORGANIZATION", "Chính phủ Bộ Nội vụ")], "Chính phủ\nBộ Nội vụ") == []


def test_an_office_of_an_institution_is_not_a_person():
    assert names([entity("PERSON", "Chủ tịch UBND tỉnh Quảng Ngãi")], "Chủ tịch UBND tỉnh Quảng Ngãi nói.") == []


def test_a_place_that_is_only_part_of_a_persons_name():
    found = [entity("PERSON", "Nguyễn Đức Tâm"), entity("LOCATION", "Đức")]
    assert names(found, "Ông Nguyễn Đức Tâm nói.") == ["Nguyễn Đức Tâm"]
    assert names(found, "Ông Nguyễn Đức Tâm thăm Đức.") == ["Nguyễn Đức Tâm", "Đức"]


def test_a_place_inside_a_wrong_person_is_kept():
    found = [entity("PERSON", "Chủ tịch UBND tỉnh Quảng Ngãi"), entity("LOCATION", "Quảng Ngãi")]
    assert names(found, "Chủ tịch UBND tỉnh Quảng Ngãi nói.") == ["Quảng Ngãi"]


def test_places_are_left_alone():
    assert names([entity("LOCATION", "Thành phố Hồ Chí Minh")], "Tại TPHCM.") == ["Thành phố Hồ Chí Minh"]


def test_degrees_before_a_name():
    assert strip_degrees("PGS.TS Nguyễn Xuân Hoàn") == "Nguyễn Xuân Hoàn"
    assert strip_degrees("ThS.BS CKII Nguyễn Phương Thảo") == "Nguyễn Phương Thảo"
    assert strip_degrees("Tsai Ing-wen") == "Tsai Ing-wen"


def test_rules_do_not_read_a_name_across_a_line_break():
    found = EntityExtractor().extract("Lịch làm việc của Chính phủ\nBộ Nội vụ công bố.")
    assert "Chính phủ Bộ Nội vụ" not in found.organizations
