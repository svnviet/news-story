"""A country inside another name is still that country, with the role ``PART_OF_NAME``.

Labels of 2026-12-30 (by the model, at the user's request). The sentences are written for the
test, following the patterns seen in articles.
"""

import pytest

from pipeline.entity.name_filters import keep_names

PLACE = "Việt Nam"


def role_of_place(text, organisation=None):
    found = [{"type": "LOCATION", "canonical": PLACE, "methods": ["geo_resolver"]}]
    if organisation:
        found.append({"type": "ORGANIZATION", "canonical": organisation, "methods": ["rule_entity"]})
    kept = [e for e in keep_names(found, text) if e["type"] == "LOCATION"]
    assert kept, "the place must not disappear"
    return kept[0].get("role")


@pytest.mark.parametrize("text", [
    "Trận đấu diễn ra lúc 23h (giờ Việt Nam).",            # 1
    "Bốn mươi năm đổi mới của Việt Nam.",                  # 2
    "Doanh số tại thị trường Việt Nam tăng.",              # 3
    "Du khách khen tay nghề của thợ may Việt Nam.",        # 4
    "Công dân Việt Nam từ đủ 14 tuổi phải làm thẻ.",       # 5
])
def test_a_place_the_story_speaks_of(text):
    assert role_of_place(text) is None


@pytest.mark.parametrize("text, organisation", [
    ("Đài Truyền hình Việt Nam phát sóng.", "Đài Truyền hình Việt Nam"),                        # 6
    ("Tập đoàn Công nghiệp Cao su Việt Nam báo lãi.", "Tập đoàn Công nghiệp Cao su Việt Nam"),  # 7
    ("Viện Đại học Sydney Việt Nam mở hội thảo.", "Viện Đại học Sydney Việt Nam"),              # 8
    ("Công ty CP Phát triển Đô thị Việt Nam bị điều tra.", "Công ty CP Phát triển Đô thị Việt Nam"),  # 9
    ("Theo Tạp chí Kinh tế Việt Nam.", "Tạp chí Kinh tế Việt Nam"),                             # 10
    ("Mạng lưới đại học về chuỗi cung ứng Việt Nam ra mắt.",
     "Mạng lưới đại học về chuỗi cung ứng Việt Nam"),                                           # 12
])
def test_a_place_that_is_part_of_an_organisations_name(text, organisation):
    assert role_of_place(text, organisation) == "PART_OF_NAME"


def test_a_place_that_is_part_of_a_programmes_name():                                           # 11
    # The programme is not an entity we extract: only its capitalised words show it is one name.
    assert role_of_place("Sản phẩm vào Chương trình Tin Dùng Việt Nam 2026.") == "PART_OF_NAME"


def test_written_also_on_its_own_it_is_a_place_of_the_story():
    text = "Đài Truyền hình Việt Nam đưa tin bão vào Việt Nam."
    assert role_of_place(text, "Đài Truyền hình Việt Nam") is None


def test_places_listed_one_after_another_are_not_one_name():
    found = [{"type": "LOCATION", "canonical": "Bắc Ninh", "methods": ["geo_resolver"]}]
    assert "role" not in keep_names(found, "Cháy quán karaoke ở Tuyên Quang Bắc Ninh.")[0]
