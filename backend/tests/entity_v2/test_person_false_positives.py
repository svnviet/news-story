"""Cases taken from real phap-luat articles (2026-12-23)."""

import pytest
from pipeline.entity.pipeline import EntityPipeline
from pipeline.entity.providers import PatternProvider
from pipeline.preprocessing.entity_extractor import EntityExtractor

from .helpers import evidence


@pytest.fixture(scope="module")
def pipeline():
    return EntityPipeline()


def _of(pipeline, text, entity_type):
    return [m.text for m in pipeline.extract(evidence(text)) if m.entity_type == entity_type]


@pytest.mark.parametrize(
    "text,not_people",
    [
        ("Mai Thị Tuyết (sinh năm 1987), Giám đốc Công ty Hưng Thịnh, bị bắt.", {"Công"}),
        ("Phó Chủ tịch UBND tỉnh Lào Cai phát biểu tại hội nghị.", {"UBND"}),
        ("Bí thư Tỉnh ủy Thanh Hóa chủ trì cuộc họp sáng nay.", {"Tỉnh"}),
        ("Bộ trưởng Quốc phòng Thái Lan đến thăm Việt Nam.", {"Quốc"}),
        ("Chủ tịch Hội Nhà báo Việt Nam trao giải thưởng.", {"Hội", "Hội Nhà"}),
    ],
)
def test_institution_after_office_title_is_not_a_person(pipeline, text, not_people):
    assert not not_people & set(_of(pipeline, text, "PERSON"))
    assert not not_people & set(EntityExtractor().extract(text).people)


def test_company_is_recovered_once_the_false_person_is_gone(pipeline):
    text = "Mai Thị Tuyết (sinh năm 1987), Giám đốc Công ty Hưng Thịnh, bị bắt."
    assert "Công ty Hưng Thịnh" in _of(pipeline, text, "ORGANIZATION")


@pytest.mark.parametrize("text,name", [
    ("Ông Công cho biết sẽ kháng cáo bản án.", "Công"),
    ("Giám đốc Nguyễn Văn Công cho biết sẽ kháng cáo.", "Nguyễn Văn Công"),
    ("Chủ tịch Hồ Chí Minh đọc bản Tuyên ngôn Độc lập.", "Hồ Chí Minh"),
])
def test_real_names_after_titles_survive(pipeline, text, name):
    assert name in _of(pipeline, text, "PERSON")
    assert name in EntityExtractor().extract(text).people


@pytest.mark.parametrize("text,name", [
    ("Nguyễn Đăng Đức SN 2002 là đối tượng truy nã về tội lừa đảo.", "Nguyễn Đăng Đức"),
    ("Khởi tố Đinh Công Nam (SN 2001, trú tỉnh Hưng Yên).", "Đinh Công Nam"),
    ("Bắt tạm giam Phạm Hồng Phong (sinh năm 1979, trú Tây Ninh).", "Phạm Hồng Phong"),
    ("Nạn nhân là bà Trần Thị Dung, 57 tuổi, ngụ Đồng Nai.", "Trần Thị Dung"),
    ("Ông Trần Văn Bình (50 tuổi) bị thương nặng.", "Trần Văn Bình"),
])
def test_birth_year_or_age_marks_the_full_name(pipeline, text, name):
    people = _of(pipeline, text, "PERSON")
    assert name in people
    assert not any("SN" in person.split() for person in people)


def test_nationality_before_an_age_is_not_proposed_as_a_person():
    text = "Rajesh, công dân Ấn Độ 36 tuổi, bị bắt giữ."
    assert PatternProvider()._people_with_birth(text) == []


def test_province_after_office_title_is_not_a_person(pipeline):
    assert "Thanh Hóa" not in _of(pipeline, "Cựu Phó Chủ tịch Thanh Hóa đầu thú sáng nay.", "PERSON")


def test_ward_is_a_location(pipeline):
    text = "Các bị can cư trú tại Phường Rạch Dừa, Phường Tam Thắng."
    assert not {"Phường Rạch Dừa", "Phường Tam Thắng"} & set(_of(pipeline, text, "PERSON"))


def test_province_name_is_not_cut_from_its_government_body(pipeline):
    assert "UBND tỉnh Bắc Ninh" in _of(pipeline, "UBND tỉnh Bắc Ninh triển khai kế hoạch.", "ORGANIZATION")
    found = _of(pipeline, "Chủ tịch UBND tỉnh Thanh Hóa Nguyễn Văn Thi bị khởi tố.", "ORGANIZATION")
    assert "UBND tỉnh Thanh Hóa" in found
