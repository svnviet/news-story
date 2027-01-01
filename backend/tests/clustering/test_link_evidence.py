"""The rule that says two articles tell one story: two shared fact sentences or two rare names."""

from types import SimpleNamespace

import pytest

from pipeline.clustering import link_evidence as le

LONG = "Cơ quan điều tra cho biết vụ việc được phát hiện sau nhiều tuần theo dõi tại địa bàn tỉnh"
OTHER = "Doanh nghiệp đã xuất hơn hai nghìn hoá đơn khống cho nhiều đơn vị ở các địa phương lân cận"


def keys(names=(), sentences=()):
    return le.ArticleKeys(frozenset(names), tuple(le.words(s) for s in sentences))


def test_two_copied_sentences_link_and_one_does_not():
    assert le.link(keys(sentences=[LONG, OTHER]), keys(sentences=[OTHER, LONG])) == ["SHARED_SENTENCES"]
    assert le.link(keys(sentences=[LONG, OTHER]), keys(sentences=[LONG])) == []


def test_two_shared_names_link_and_one_does_not():
    assert le.link(keys(["Nguyễn Văn A", "Công ty B"]), keys(["Nguyễn Văn A", "Công ty B"])) == ["SHARED_NAMES"]
    assert le.link(keys(["Nguyễn Văn A"]), keys(["Nguyễn Văn A"])) == []


def test_common_names_are_not_evidence():
    le.configure(lambda: {"Bộ Công an", "Chính phủ"})
    try:
        item = SimpleNamespace(title_raw="Bộ Công an báo cáo Chính phủ", summary_raw="", content_text="")
        entities = SimpleNamespace(people=[], organizations=["Bộ Công an", "Chính phủ", "Công ty Hoa Sen"])
        normalizer = SimpleNamespace(normalize=lambda text: SimpleNamespace(entities=entities))
        assert le.article_keys(item, normalizer).names == {"Công ty Hoa Sen"}
    finally:
        le.configure(None)


def test_search_keys_cover_names_and_copied_sentences():
    found = le.search_keys(keys(["Công ty Hoa Sen"], [LONG]))
    assert "n:Công ty Hoa Sen" in found and len([k for k in found if k.startswith("s:")]) == 1
    assert le.search_keys(keys(sentences=[LONG.lower()])) == [k for k in found if k.startswith("s:")]


@pytest.mark.parametrize("linked, compared, joins", [(1, 3, True), (1, 4, False), (0, 1, False), (1, 1, True)])
def test_a_cluster_is_joined_when_enough_of_its_members_are_linked(linked, compared, joins):
    assert le.enough(linked, compared) is joins
