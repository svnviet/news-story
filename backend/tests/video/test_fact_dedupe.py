import pytest

from pipeline.video.fact_condenser import _absorb, condense_facts
from pipeline.video.fact_dedupe import drop_subsumed_facts


def _f(fid, text, certainty="confirmed"):
    return {"fact_id": fid, "statement": text, "certainty": certainty, "source_ids": [fid]}


def _run(*pairs):
    facts = [_f(f"f{i}", t) if isinstance(t, str) else _f(f"f{i}", *t) for i, t in enumerate(pairs)]
    merged = {}
    out = drop_subsumed_facts(facts, merged, _absorb)
    return [f["fact_id"] for f in out], merged, out


def test_drops_fact_fully_contained_in_a_longer_one():
    ids, merged, out = _run(
        "Ngày 12/5/2026, Nguyễn Văn An bị bắt giữ vì lừa đảo 2 tỷ đồng.",
        "Nguyễn Văn An bị bắt giữ vì lừa đảo 2 tỷ đồng.",
    )
    assert ids == ["f0"] and merged == {"f1": "f0"}
    assert out[0]["statement"].startswith("Ngày 12/5/2026")  # never rewritten
    assert out[0]["source_ids"] == ["f0", "f1"]


def test_exact_duplicate_keeps_first_only():
    ids, _, _ = _run("Công an đã bắt giữ ba đối tượng tại Hà Nội.", "Công an đã bắt giữ ba đối tượng tại Hà Nội.")
    assert ids == ["f0"]


def test_certainty_is_the_lower():
    _, _, out = _run(
        ("Ngày 12/5/2026, Nguyễn Văn An bị bắt giữ vì lừa đảo 2 tỷ đồng.", "confirmed"),
        ("Nguyễn Văn An bị bắt giữ vì lừa đảo 2 tỷ đồng.", "probable"),
    )
    assert out[0]["certainty"] == "probable"


@pytest.mark.parametrize(
    "a,b",
    [
        ("Bị cáo đã nộp đủ 4 tỷ đồng khắc phục hậu quả vụ án.", "Bị cáo chưa nộp 4 tỷ đồng khắc phục hậu quả vụ án."),
        ("Bị cáo đã nộp đủ 4 tỷ đồng khắc phục hậu quả vụ án.", "Bị cáo không nộp 4 tỷ đồng khắc phục hậu quả vụ án."),
        ("Tòa tuyên bị cáo có tội theo cáo buộc của viện kiểm sát.", "Tòa tuyên bị cáo vô tội theo cáo buộc của viện kiểm sát."),
        ("Công an tăng cường kiểm tra các điểm nóng giao thông.", "Công an giảm kiểm tra các điểm nóng giao thông."),
    ],
)
def test_opposite_statements_are_kept(a, b):
    ids, _, _ = _run(a, b)
    assert ids == ["f0", "f1"]


def test_extra_negation_in_the_longer_fact_blocks_the_drop():
    ids, _, _ = _run(
        "Bị cáo Nam khai nhận hành vi, còn bị cáo Phong không nhận hành vi lừa đảo tại tòa.",
        "Bị cáo Nam khai nhận hành vi lừa đảo tại tòa.",
    )
    assert ids == ["f0", "f1"]


def test_different_number_or_date_is_kept():
    assert _run(
        "Ngày 12/5/2026, An bị bắt giữ vì lừa đảo 2 tỷ đồng tại Hà Nội.",
        "Ngày 13/5/2026, An bị bắt giữ vì lừa đảo 2 tỷ đồng tại Hà Nội.",
    )[0] == ["f0", "f1"]


def test_same_date_different_people_are_kept():
    assert _run(
        "Ngày 12/5, Nguyễn Văn An bị bắt vì lừa đảo 2 tỷ đồng.",
        "Ngày 12/5, Trần Thị Bình bị khởi tố vì đánh bạc 500 triệu đồng.",
    )[0] == ["f0", "f1"]


def test_two_provinces_sharing_a_year_are_kept():
    assert _run(
        "Năm 2027, Công an tỉnh Hưng Yên sẽ tăng cường hành động phòng chống tội phạm.",
        "Để thực hiện tốt nhiệm vụ trong năm 2027, Công an tỉnh Quảng Trị xác định khẩu hiệu hành động.",
    )[0] == ["f0", "f1"]


def test_swapped_roles_are_kept():
    assert _run(
        "Nguyễn Văn An đánh Trần Văn Bình tại quán nhậu khuya hôm đó.",
        "Trần Văn Bình đánh Nguyễn Văn An tại quán nhậu.",
    )[0] == ["f0", "f1"]


def test_short_facts_are_never_dropped():
    assert _run("Bị cáo bị bắt giữ tại Hà Nội hôm qua.", "Bị bắt giữ.")[0] == ["f0", "f1"]


def test_condense_facts_applies_it_and_can_be_switched_off():
    facts = [
        _f("a", "Ngày 12/5/2026, Nguyễn Văn An bị bắt giữ vì lừa đảo 2 tỷ đồng."),
        _f("b", "Nguyễn Văn An bị bắt giữ vì lừa đảo 2 tỷ đồng."),
    ]
    out, merged = condense_facts(facts, None)
    assert [f["fact_id"] for f in out] == ["a"] and merged == {"b": "a"}
    out, merged = condense_facts(facts, None, subsume=False)
    assert len(out) == 2 and merged == {}


@pytest.mark.parametrize(
    "short,long",
    [
        ("Bị cáo chiếm đoạt 5 tỷ đồng của nhiều bị hại.", "Bị cáo chiếm đoạt gần 5 tỷ đồng của nhiều bị hại."),
        ("Tòa chấp nhận yêu cầu khởi kiện của nguyên đơn.", "Tòa chấp nhận một phần yêu cầu khởi kiện của nguyên đơn."),
        ("Luật sư bào chữa cho bị cáo tại phiên tòa.", "Luật sư phản đối bào chữa cho bị cáo tại phiên tòa."),
        ("Tòa kháng cáo của bị cáo Nguyễn Văn An.", "Tòa bác kháng cáo của bị cáo Nguyễn Văn An."),
        ("Bị cáo phải bồi thường cho gia đình nạn nhân.", "Bị cáo phải bồi thường nhưng tòa miễn khoản này cho gia đình nạn nhân."),
        ("Ông Nguyễn Văn Hùng bị khởi tố vì lừa đảo.", "Ông Nguyễn Văn Hùng em trai bị khởi tố vì lừa đảo."),
        ("Công an bắt giữ bị can tại sân bay Nội Bài.", "Công an bắt giữ bị can tại sân bay Nội Bài rồi thả bị can ngay."),
        ("Bị cáo hưởng án treo theo bản án sơ thẩm.", "Bị cáo hưởng án treo theo bản án sơ thẩm nhưng bị hủy."),
    ],
)
def test_modifier_or_reversal_in_the_longer_fact_blocks_the_drop(short, long):
    assert _run(short, long)[0] == ["f0", "f1"]


@pytest.mark.parametrize(
    "short,long",
    [
        ("Junsu từ phòng ngủ đi ra chửi mắng Dongjin rồi hai người đánh nhau.", "Thông tin sai sự thật: Junsu từ phòng ngủ đi ra chửi mắng Dongjin rồi hai người đánh nhau."),
        ("Bị cáo Nguyễn Văn An đã lừa đảo nhiều bị hại tại Hà Nội.", "Có tin đồn rằng bị cáo Nguyễn Văn An đã lừa đảo nhiều bị hại tại Hà Nội."),
        ("Bị cáo Nguyễn Văn An đã lừa đảo nhiều bị hại tại Hà Nội.", "Bị cáo Nguyễn Văn An đã lừa đảo nhiều bị hại tại Hà Nội, theo lời khai của một nhân chứng."),
        ("Bị cáo Nguyễn Văn An đã lừa đảo nhiều bị hại tại Hà Nội.", "Cơ quan điều tra đề nghị bị cáo Nguyễn Văn An đã lừa đảo nhiều bị hại tại Hà Nội."),
    ],
)
def test_hedge_or_framing_around_the_fact_blocks_the_drop(short, long):
    assert _run(short, long)[0] == ["f0", "f1"]


def test_time_prefix_and_place_suffix_are_allowed():
    ids, _, out = _run(
        "Nguyễn Văn An bị bắt giữ vì lừa đảo chiếm đoạt 2 tỷ đồng.",
        "Sáng 12/5/2026, Nguyễn Văn An bị bắt giữ vì lừa đảo chiếm đoạt 2 tỷ đồng tại Hà Nội.",
    )
    assert ids == ["f1"]
