"""An entity is the whole phrase, not the place or the word inside it."""

import pytest
from pipeline.facts.fact_entities import FactEntityAnnotator
from pipeline.preprocessing.entity_extractor import EntityExtractor


@pytest.fixture(scope="module")
def read():
    annotator = FactEntityAnnotator()

    def run(*sentences):
        facts = [{"sentence": s} for s in sentences]
        annotator.annotate(facts)
        return [f["entities"] for f in facts]

    return run


def _pairs(entities):
    return [(e["type"], e["name"]) for e in entities]


@pytest.mark.parametrize("text,expected", [
    ("Chủ tịch Hà Nội yêu cầu các sở báo cáo.", ("PERSON", "Chủ tịch Hà Nội", "Hà Nội")),
    ("Bí thư Thành ủy Hà Nội chỉ đạo khẩn.", ("PERSON", "Bí thư Thành ủy Hà Nội", "Hà Nội")),
    ("Công an TP HCM bắt giữ nghi phạm.", ("ORGANIZATION", "Công an TP.HCM", "TP.HCM")),
    ("Sở Giáo dục và Đào tạo Đồng Nai thông báo.", ("ORGANIZATION", "Sở Giáo dục và Đào tạo Đồng Nai", "Đồng Nai")),
    ("Sở GD-ĐT TPHCM thông báo lịch nghỉ.", ("ORGANIZATION", "Sở Giáo dục và Đào tạo TP.HCM", "TP.HCM")),
    ("Đội tuyển Việt Nam thắng trận mở màn.", ("ORGANIZATION", "Đội tuyển Việt Nam", "Việt Nam")),
])
def test_place_is_folded_into_the_phrase(read, text, expected):
    entities = read(text)[0]
    entity = next(e for e in entities if e["name"] == expected[1])
    assert (entity["type"], entity["name"], entity["place"]) == expected
    assert not [e for e in entities if e["type"] == "LOCATION"]


def test_office_before_a_name_becomes_the_role(read):
    entity = read("Chủ tịch Hà Nội Vũ Đại Thắng chủ trì cuộc họp.")[0][0]
    assert entity["name"] == "Vũ Đại Thắng" and entity["role"] == "Chủ tịch Hà Nội"


def test_office_alone_links_to_the_one_holder_in_the_sheet(read):
    first, second = read(
        "Chủ tịch Hà Nội Vũ Đại Thắng chủ trì cuộc họp.",
        "Chủ tịch Hà Nội yêu cầu báo cáo trước ngày 25/12.",
    )
    assert second[0]["name"] == "Vũ Đại Thắng" and second[0]["text"] == "Chủ tịch Hà Nội"


@pytest.mark.parametrize("text,name", [
    ("Bộ Khoa học và Công nghệ vận hành hệ thống mới.", "Bộ Khoa học và Công nghệ"),
    ("Bệnh viện Chấn thương Chỉnh hình TP.HCM tiếp nhận ca bệnh.", "Bệnh viện Chấn thương Chỉnh hình TP.HCM"),
    ("Bệnh viện Quân y 175 cứu sống người bệnh.", "Bệnh viện Quân y"),
    ("Công ty cổ phần Tập đoàn FLC bán dự án.", "Công ty cổ phần Tập đoàn FLC"),
    ("Cơ quan CSĐT Công an tỉnh Hưng Yên khởi tố vụ án.", "Cơ quan Cảnh sát điều tra Công an Hưng Yên"),
])
def test_body_names_are_not_cut_short(read, text, name):
    assert ("ORGANIZATION", name) in _pairs(read(text)[0])


@pytest.mark.parametrize("text", [
    "Học sinh lớp 5 kiểm tra học kỳ 1 môn tiếng Việt.",
    "Khởi tố bị can và bắt tạm giam trong 4 tháng.",
    "Bộ phim khiến khán giả bật khóc.",
    "Sở hữu kênh có hàng triệu người theo dõi.",
    "Doanh nghiệp dùng AI và UAV trị giá 5 triệu USD.",
    "Không khí Tết Đinh Mùi rộn ràng khắp nơi.",
])
def test_ordinary_words_and_letters_are_not_entities(read, text):
    assert read(text)[0] == []


@pytest.mark.parametrize("text", [
    "Lễ Giáng sinh năm 2026 diễn ra trong không khí ấm áp.",
    "Kỳ thủ Đà Nẵng 50 tuổi giành giải nhất.",
    "Cô gái Hà Nội, 25 tuổi, kể lại sự việc.",
    "Nữ giáo sư Việt Nam sinh năm 1974 nhận giải.",
])
def test_birth_rule_does_not_invent_people(read, text):
    assert not [e for e in read(text)[0] if e["type"] == "PERSON"]


@pytest.mark.parametrize("text,name", [
    ("HLV Kim Sang Sik (48 tuổi) cho biết đội đã sẵn sàng.", "Kim Sang Sik"),
    ("NSND Trịnh Kim Chi, 54 tuổi, chia sẻ.", "Trịnh Kim Chi"),
    ("Theo Nguyễn Văn Bình (45 tuổi), sự việc xảy ra nhanh.", "Nguyễn Văn Bình"),
    ("TS Lê Văn Cường nhận định thị trường.", "Lê Văn Cường"),
])
def test_titles_and_opening_words_are_left_out_of_the_name(read, text, name):
    assert [e["name"] for e in read(text)[0] if e["type"] == "PERSON"] == [name]


@pytest.mark.parametrize("text,people", [
    ("Chủ tịch Trung Quốc Tập Cận Bình thăm Hà Nội.", ["Tập Cận Bình"]),
    ("Thủ tướng Israel Gadi Eisenkot phát biểu.", ["Gadi Eisenkot"]),
    ("Chủ tịch Gia Lai kiểm tra dự án.", []),
    ("Chủ tịch Hồ Chí Minh đọc Tuyên ngôn.", ["Hồ Chí Minh"]),
])
def test_legacy_extractor_drops_the_governed_place(text, people):
    assert EntityExtractor().extract(text).people == people


# -- findings of the QA on 33 unseen fact sheets (2026-12-23) ---------------


def test_relation_to_an_office_holder_is_another_person(read):
    _, second = read(
        "Thủ tướng Thái Lan Anutin Charnvirakul thăm Hà Nội.",
        "Phu nhân Thủ tướng Thái Lan dự tiệc chiêu đãi.",
    )
    assert second[0]["name"] == "Phu nhân Thủ tướng Thái Lan"


def test_a_namesake_the_extractor_missed_still_blocks_the_link():
    from pipeline.facts.fact_entities import _People

    people = _People({"Bùi Thanh Bình"}, "Nhân chứng Nguyễn Văn Bình có mặt. Bùi Thanh Bình khai.")
    assert people.full_name("Bình") == "Bình"
    assert _People({"Bùi Thanh Bình"}, "Bùi Thanh Bình khai.").full_name("Bình") == "Bùi Thanh Bình"


@pytest.mark.parametrize("text,name", [
    ("Quốc hội Mỹ thông qua dự luật.", "Quốc hội Mỹ"),
    ("Chính phủ Hungary phản đối đề xuất.", "Chính phủ Hungary"),
    ("Trung tâm Dữ liệu quốc gia đi vào vận hành.", "Trung tâm Dữ liệu quốc gia"),
    ("Theo Cục Văn thư và Lưu trữ nhà nước, tài liệu đã số hóa.", "Cục Văn thư và Lưu trữ nhà nước"),
    ("Sở Di trú và Nhập tịch Mỹ công bố quy định.", "Sở Di trú và Nhập tịch Mỹ"),
    ("CSGT Đà Nẵng xử phạt tài xế.", "Cảnh sát giao thông Đà Nẵng"),
])
def test_bodies_are_read_to_the_end(read, text, name):
    assert ("ORGANIZATION", name) in _pairs(read(text)[0])


def test_segmenter_does_not_swallow_the_verb(read):
    assert ("ORGANIZATION", "Công ty Việt Trung") in _pairs(
        read("Công ty Việt Trung thành lập năm 2006.")[0]
    )


@pytest.mark.parametrize("text", [
    "UBND xã Đức Minh thông báo.",
    "Ca sĩ Mỹ Tâm ra album mới.",
    "Cao tốc Pháp Vân ùn tắc kéo dài.",
])
def test_country_inside_a_longer_name_is_not_a_place(read, text):
    entities = read(text)[0]
    assert not [e for e in entities if e["type"] == "LOCATION"]
    assert not [e for e in entities if e.get("place") in ("Đức", "Mỹ", "Pháp")]


@pytest.mark.parametrize("text,name", [
    ("Đặng Thúc Kháng bị khởi tố về tội nhận hối lộ.", "Đặng Thúc Kháng"),
    ("Tổng thống Zelensky phát biểu tối qua.", "Zelensky"),
    ("Ca sĩ Shayne Ward biểu diễn tại sự kiện.", "Shayne Ward"),
    ("Ca sĩ Anh Tú ra MV mới.", "Anh Tú"),
    ("Thứ trưởng Cao Anh Tuấn cho rằng cần sửa luật.", "Cao Anh Tuấn"),
    ("CEO Nvidia Jensen Huang thừa nhận sai lầm.", "Jensen Huang"),
    ("Tuyển thủ Pháp Lassana Diarra kiện FIFA.", "Lassana Diarra"),
])
def test_named_people_are_found_whole(read, text, name):
    assert [e["name"] for e in read(text)[0] if e["type"] == "PERSON"] == [name]


@pytest.mark.parametrize("text", [
    "Quần đảo Trường Sa và Hoàng Sa thuộc chủ quyền Việt Nam.",
    "Du khách đến Hội An tăng mạnh.",
])
def test_truong_sa_and_hoi_an_are_places(read, text):
    entities = read(text)[0]
    assert not [e for e in entities if e["type"] == "ORGANIZATION"]
    assert {"Trường Sa", "Hoàng Sa", "Hội An"} & {e["name"] for e in entities}


def test_newspaper_name_has_no_place(read):
    entity = read("Theo New York Times, dự luật sẽ được bỏ phiếu.")[0][0]
    assert entity["type"] == "ORGANIZATION" and "place" not in entity


@pytest.mark.parametrize("text", [
    "Đại sứ Văn hóa đọc năm 2026 được công bố.",
    "Bà Rịa có mưa lớn vào chiều tối.",
    "Có 64 chiến sĩ Hải quân hy sinh.",
])
def test_no_person_from_ordinary_words(read, text):
    assert not [e for e in read(text)[0] if e["type"] == "PERSON"]


def test_field_law_and_board_are_not_bodies_or_people(read):
    assert read("Giải ngân vốn KH-CN ngay từ đầu năm.")[0] == []
    assert not [e for e in read("Theo Điều 290 Bộ luật Hình sự, mức phạt tăng.")[0] if e["type"] == "ORGANIZATION"]
    entities = read("Ban Giám đốc Công an tỉnh Sơn La chỉ đạo phá án.")[0]
    assert not [e for e in entities if e["type"] == "PERSON"]


def test_minister_name_is_not_part_of_the_ministry(read):
    pairs = _pairs(read("Thứ trưởng Bộ KH-CN Lê Xuân Định cho biết kế hoạch.")[0])
    assert ("ORGANIZATION", "Bộ Khoa học và Công nghệ") in pairs
    assert ("PERSON", "Lê Xuân Định") in pairs
