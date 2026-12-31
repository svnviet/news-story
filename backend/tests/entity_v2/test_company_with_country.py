"""A brand followed by a country is a company, not a person."""

import pytest

from pipeline.entity.name_filters import keep_names


def kinds(name, text):
    found = [{"type": "PERSON", "canonical": name, "methods": ["mention_pipeline"]},
             {"type": "LOCATION", "canonical": "Việt Nam", "methods": ["geo_resolver"]}]
    return {e["canonical"]: (e["type"], e.get("role")) for e in keep_names(found, text)}


@pytest.mark.parametrize("name", ["Herbalife Việt Nam", "HEINEKEN Việt Nam", "AIA Việt Nam", "Spotify Việt Nam"])
def test_a_brand_with_a_country_is_an_organisation(name):
    found = kinds(name, f"Đại diện {name} cho biết.")
    assert found[name] == ("ORGANIZATION", None)
    assert found["Việt Nam"] == ("LOCATION", "PART_OF_NAME")


def test_a_person_with_a_family_name_stays_a_person():
    assert kinds("Nguyễn Việt Nam", "Anh Nguyễn Việt Nam cho biết.")["Nguyễn Việt Nam"][0] == "PERSON"


@pytest.mark.parametrize("name", ["Bộ Công an", "Bộ Nông nghiệp", "Sở Xây dựng", "Cục Đường bộ", "Ban Chỉ đạo",
                                  "Tổng cục Thuế", "Ủy ban Chứng khoán", "Trung tâm Triển lãm Việt Nam"])
def test_a_ministry_or_body_is_an_organisation(name):
    found = [{"type": "PERSON", "canonical": name, "methods": ["mention_pipeline"]}]
    assert [e["type"] for e in keep_names(found, f"Theo {name}, việc này đã xong.")] == ["ORGANIZATION"]


@pytest.mark.parametrize("name", ["Bộ trưởng Trần Văn Bình", "Cục trưởng Lê Văn Cường", "Trần Ban Mai"])
def test_a_title_or_a_name_is_not_taken_for_a_body(name):
    found = [{"type": "PERSON", "canonical": name, "methods": ["mention_pipeline"]}]
    assert [e["type"] for e in keep_names(found, f"Theo ông {name}, việc này đã xong.")] == ["PERSON"]


def test_found_both_ways_it_is_listed_once():
    found = [{"type": "ORGANIZATION", "canonical": "Bộ Công an", "methods": ["rule_entity"]},
             {"type": "PERSON", "canonical": "Bộ Công an", "methods": ["mention_pipeline"]}]
    assert [e["type"] for e in keep_names(found, "Bộ Công an cho biết.")] == ["ORGANIZATION"]
