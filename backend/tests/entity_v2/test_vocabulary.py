from pipeline.entity.mining import TermMiner
from pipeline.entity.vocabulary import Vocabulary
from pipeline.preprocessing.entity_extractor import EntityExtractor


def _apply(text, records=(), **names):
    return Vocabulary(records).apply(text, {k.upper(): v for k, v in names.items()})


def test_fragment_is_replaced_by_the_whole_known_name():
    names = _apply("Theo Bộ Ngoại giao Nga ngày 26/12", organization=["Bộ", "Bộ Ngoại"])
    assert names["ORGANIZATION"] == ["Bộ Ngoại giao"]


def test_junk_generic_and_one_word_names_are_dropped():
    names = _apply(
        "VHO - Công an tỉnh", organization=["Công an", "Trường Đại"],
        person=["VHO", "Your", "Chính", "TPHCM", "Trump", "Lê Minh Hưng"],
    )
    assert names == {"ORGANIZATION": [], "PERSON": ["Trump", "Lê Minh Hưng"]}


def test_places_share_one_name_and_glued_words_are_cut():
    names = _apply(
        "Chủ tịch Quốc hội Trần Thanh Mẫn đến Hồ Chí Minh",
        organization=["Quốc hội Trần Thanh Mẫn", "Bệnh viện Bạch Mai Giữa"],
        location=["Hồ Chí Minh", "TPHCM"],
    )
    assert names["ORGANIZATION"] == ["Quốc hội", "Bệnh viện Bạch Mai"]
    assert names["LOCATION"] == ["TP.HCM"]


def test_reviewed_terms_extend_and_override_the_dictionary():
    records = [
        {"name": "Đại học Bách khoa Hà Nội", "type": "ORGANIZATION", "status": "approved"},
        {"name": "ĐH Bách khoa", "type": "ORGANIZATION", "status": "approved",
         "canonical": "Đại học Bách khoa Hà Nội"},
        {"name": "Bộ Công an", "type": "ORGANIZATION", "status": "rejected"},
    ]
    names = _apply("Sinh viên ĐH Bách khoa và Bộ Công an", records, organization=["Bộ Công an"])
    assert names["ORGANIZATION"] == ["Đại học Bách khoa Hà Nội"]


def test_extractor_uses_the_dictionary():
    found = EntityExtractor().extract("Bộ Khoa học và Công nghệ công bố kế hoạch")
    assert found.organizations == ["Bộ Khoa học và Công nghệ"]


def test_miner_proposes_the_full_name_not_its_pieces():
    miner = TermMiner()
    for verb in ("cho biết", "vừa ký", "đề xuất", "công bố", "yêu cầu", "thông tin"):
        for _ in range(2):
            miner.add(f"Sở Khoa học và Công nghệ {verb} nội dung mới. Ông Nguyễn Văn Bình {verb}.")
    found = {(r["type"], r["name"]) for r in miner.candidates(min_count=8)}
    assert ("ORGANIZATION", "Sở Khoa học và Công nghệ") in found
    assert ("PERSON", "Nguyễn Văn Bình") in found
    assert ("ORGANIZATION", "Sở Khoa") not in found
    assert ("ORGANIZATION", "Sở Khoa học") not in found
