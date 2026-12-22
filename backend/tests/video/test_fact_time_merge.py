import re

from pipeline.video.fact_condenser import condense_facts
from pipeline.video.fact_time_merge import (
    MAX_IDEAS,
    plan_time_groups,
    time_mentions,
)


def _fact(fact_id, statement, source_ids=("s1",), certainty="confirmed"):
    return {
        "fact_id": fact_id,
        "fact_type": "key_detail",
        "statement": statement,
        "source_ids": list(source_ids),
        "certainty": certainty,
    }


def _numbers(text):
    return re.findall(r"\d+", text)


# --- time parsing ----------------------------------------------------------

def test_time_mentions_cover_common_forms():
    cases = {
        "đầu năm 2019": 2,
        "năm 2019": 3,
        "tháng 11/2025": 1,
        "ngày 20/7/2026": 0,
        "ngày 6-11": 0,
        "ngày 8 tháng 12": 0,
        "cuối năm 2025": 2,
    }
    for text, rank in cases.items():
        found = time_mentions(f"Sự kiện diễn ra {text}, rất lớn.")
        assert len(found) == 1, text
        assert found[0][2][3] == rank, text


def test_day_does_not_merge_with_its_year():
    facts = [
        _fact("a_1", "Ngày 20/7/2026, Bộ Y tế ban hành thông tư mới về giá thuốc “Alpha Pharma”."),
        _fact("a_2", "Trong năm 2026, “Alpha Pharma” bị thanh tra giá thuốc nhiều lần liên tiếp."),
    ]
    assert plan_time_groups(facts) == []


def test_same_year_alone_is_not_enough():
    facts = [
        _fact("a_1", "Năm 2023, ông Trần Văn Bình được bầu làm chủ tịch hội nông dân tỉnh."),
        _fact("a_2", "Năm 2023, giá cà phê xuất khẩu của Việt Nam lập kỷ lục mới."),
    ]
    assert plan_time_groups(facts) == []


# --- merging across domains ---------------------------------------------------

def _merged(facts):
    out, merged_into = condense_facts(facts, metric_grouper=None, time_merge=True)
    return out, merged_into


def test_merge_law_case_states_date_once_and_keeps_numbers():
    facts = [
        _fact("p_1", "Ngày 13/11/2026, Công an TP HCM khởi tố 11 bị can trong vụ án Nguyễn Văn An.", ("s1",), "confirmed"),
        _fact("p_2", "Công an TP HCM tạm giam 10 người trong vụ án Nguyễn Văn An vào ngày 13/11/2026.", ("s2",), "probable"),
    ]
    out, merged_into = _merged(facts)
    assert len(out) == 1 and merged_into == {"p_2": "p_1"}
    statement = out[0]["statement"]
    assert statement.startswith("Ngày 13/11/2026: ")
    assert statement.count("13/11/2026") == 1
    for fact in facts:
        assert set(_numbers(fact["statement"])) <= set(_numbers(statement))
    assert out[0]["source_ids"] == ["s1", "s2"]
    assert out[0]["certainty"] == "probable"


def test_merge_policy_facts():
    facts = [
        _fact("g_1", "Từ ngày 1/2/2027, Nghị định 99 về xử phạt hàng giả có hiệu lực với mức phạt 400 triệu đồng."),
        _fact("g_2", "Nghị định 99 về xử phạt hàng giả áp dụng cho cả tổ chức bán hàng trực tuyến từ ngày 1/2/2027."),
    ]
    out, _ = _merged(facts)
    assert len(out) == 1
    assert "400" in out[0]["statement"] and out[0]["statement"].count("1/2/2027") == 1


def test_merge_sport_and_general_news():
    facts = [
        _fact("s_1", "Trong tháng 3, đội tuyển Việt Nam thắng Malaysia 3-0 ở vòng loại Asian Cup 2027."),
        _fact("s_2", "Cũng trong tháng 3, đội tuyển Việt Nam thắng Bangladesh 2-0 trong trận giao hữu."),
        _fact("n_1", "Hồi tháng 3, Ngân hàng Nhà nước giảm lãi suất điều hành xuống 4,5 phần trăm."),
    ]
    out, merged_into = _merged(facts)
    assert merged_into == {"s_2": "s_1"}
    assert [f["fact_id"] for f in out] == ["s_1", "n_1"]
    assert "3-0" in out[0]["statement"] and "2-0" in out[0]["statement"]
    assert out[0]["statement"].startswith("Tháng 3: ")


def test_baseline_of_comparison_is_never_lifted_out():
    facts = [
        _fact("c_1", "Doanh thu quý 3/2026 của Công ty Hòa Phát đạt 40 nghìn tỷ đồng, tăng 12 phần trăm so với quý 3/2025."),
        _fact("c_2", "Lợi nhuận quý 3/2026 của Công ty Hòa Phát đạt 3 nghìn tỷ đồng."),
    ]
    out, _ = _merged(facts)
    assert [f["fact_id"] for f in out] == ["c_1", "c_2"]


def test_date_as_subject_or_birth_year_is_left_alone():
    facts = [
        _fact("b_1", "Ông Lê Quang Nam sinh năm 1981, từng gắn bó với sân khấu kịch Hồng Vân."),
        _fact("b_2", "Ông Lê Quang Nam sinh năm 1981, quê ở Long An, học diễn xuất tại TPHCM."),
        _fact("b_3", "Năm 2019 đánh dấu bước ngoặt trong sự nghiệp của Lê Quang Nam với vai diễn mới."),
        _fact("b_4", "Năm 2019 đánh dấu bước ngoặt trong sự nghiệp của Lê Quang Nam với phim mới."),
    ]
    assert plan_time_groups(facts) == []


def test_group_limits_ideas_and_words():
    tails = [
        "xây khu nhà ở cho công nhân", "mở đường nội bộ rộng mười hai mét",
        "trồng cây xanh dọc hai bên lối đi", "lắp hệ thống chiếu sáng bằng năng lượng mặt trời",
        "xây trường mầm non cho cư dân", "dựng trung tâm y tế nhỏ", "làm công viên nước giải trí",
    ]
    facts = [
        _fact(f"x_{i}", f"Đầu năm 2019, Công ty Sao Mai khởi công dự án “Phố Xanh” để {tail}.")
        for i, tail in enumerate(tails)
    ]
    groups = plan_time_groups(facts)
    assert groups and all(len(g["ids"]) <= MAX_IDEAS for g in groups)
    long_a = " ".join(f"alpha{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(50))
    long_b = " ".join(f"beta{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(50))
    facts = [
        _fact("y_1", f"Đầu năm 2019, dự án “Phố Xanh” có {long_a} một."),
        _fact("y_2", f"Đầu năm 2019, dự án “Phố Xanh” có {long_b} hai."),
    ]
    assert plan_time_groups(facts) == []


def test_flag_off_leaves_facts_untouched():
    facts = [
        _fact("p_1", "Ngày 13/11/2026, Công an TP HCM khởi tố 11 bị can trong vụ án Nguyễn Văn An."),
        _fact("p_2", "Công an TP HCM tạm giam 10 người trong vụ án Nguyễn Văn An vào ngày 13/11/2026."),
    ]
    out, merged_into = condense_facts(facts, metric_grouper=None, time_merge=False)
    assert len(out) == 2 and merged_into == {}


# --- real facts of the Hứa Minh Đạt plan -----------------------------------------

_FILM = [
    ("3988b938_fact_004", "Kết quả kiểm tra, xác minh bước đầu xác định, khoảng đầu năm 2019, phim ca nhạc “Bạn và Bè” được tổ chức sản xuất nhằm quảng bá hình ảnh cá nhân và các ca khúc “Bạn và Bè”, “Đời là thế thôi”."),
    ("b6d6b509_fact_065", "Theo thông tin từ cơ quan công an, phim ca nhạc \"Bạn và Bè\" được tổ chức sản xuất từ khoảng đầu năm 2019, với sự tham gia của khoảng 40 người ở các khâu xây dựng kịch bản, quay dựng, diễn xuất."),
    ("70ab11dc_fact_018", "Công an xác định, đầu năm 2019, 8 người trên cùng nhiều người khác tham gia phim ca nhạc “Bạn và Bè” được tổ chức sản xuất nhằm quảng bá hình ảnh cá nhân và các ca khúc “Bạn và Bè”, “Đời là thế thôi”."),
    ("9d7d1602_fact_033", "Bộ phim sản xuất đầu năm 2019, dài 1 giờ 6 phút 49 giây, có 24 phân đoạn bạo lực và đạt 314.798 lượt xem trên kênh YouTube 77 BÌNH ĐỊNH."),
    ("b2b66fa8_fact_054", "Kết quả điều tra bước đầu xác định, bộ phim ca nhạc “Bạn và Bè” được sản xuất từ đầu năm 2019, đăng tải trên kênh YouTube “77 BÌNH ĐỊNH”, thu hút 314.798 lượt xem và khoảng 4.100 lượt thích."),
    ("60cd73b5_fact_078", "Được sản xuất vào đầu năm 2019, tác phẩm Bạn và Bè có khoảng 40 người tham gia, trong đó có nhiều nghệ sĩ, diễn viên."),
    ("6810b78d_fact_014", "Theo luật sư Tín, phim ca nhạc \"Bạn và Bè\" được sản xuất khoảng đầu năm 2019."),
    ("2d369a8f_fact_003", "Kết quả xác minh bước đầu của cơ quan công an cho thấy, phim ca nhạc “Bạn và Bè” được sản xuất năm 2019, có thời lượng 1 giờ 6 phút 49 giây."),
    ("60cd73b5_fact_010", "Theo thông tin từ cơ quan chức năng, kết quả xác minh bước đầu cho thấy phim ca nhạc Bạn và Bè , sản xuất năm 2019, có thời lượng 1 giờ 6 phút 49 giây, chứa 24 phân đoạn bạo lực như đòi tiền, hành hung, sử dụng hung khí, phóng hỏa và bắn người."),
]
_ROLE = [
    ("b6d6b509_fact_089", "Một trong những vai diễn đáng nhớ của anh là nhân vật Lũ trong bộ phim truyền hình \"Tiếng sét trong mưa\" năm 2019."),
    ("60cd73b5_fact_033", "Năm 2019 đánh dấu bước ngoặt trong sự nghiệp của Hứa Minh Đạt khi anh gây chú ý với vai Lũ - người làm có tính cách hiền lành, chất phác nhưng chịu nhiều bi kịch trong phim truyền hình Tiếng sét trong mưa ."),
]
_FILLER = [
    _fact("z_1", "Hứa Minh Đạt sinh năm 1982, đã có hơn 20 năm hoạt động trong showbiz."),
    _fact("z_2", "Cơ quan điều tra khởi tố vụ án Nguyễn Tuấn Hiệp vào ngày 6-11."),
    _fact("z_3", "Hứa Minh Đạt bị tạm giam để điều tra hành vi tổ chức sản xuất phim."),
]


def test_film_facts_merge_and_role_facts_stay_apart():
    facts = [_fact(i, s) for i, s in _FILM] + [_fact(i, s) for i, s in _ROLE] + _FILLER
    out, merged_into = condense_facts(facts, metric_grouper=None, time_merge=True)
    film_ids = {i for i, _ in _FILM}
    role_ids = {i for i, _ in _ROLE}
    # every film fact either survives as a merged fact or is absorbed by one
    assert len(merged_into) >= 3
    assert not (set(merged_into) | set(merged_into.values())) & role_ids
    assert role_ids <= {f["fact_id"] for f in out}
    survivors = [f for f in out if f["fact_id"] in film_ids]
    assert len(survivors) <= len(_FILM) - 3
    merged_survivors = [f for f in survivors if f["fact_id"] in set(merged_into.values())]
    for fact in merged_survivors:
        assert re.match(r"(Khoảng )?(đầu )?[Nn]ăm 2019: |(Khoảng )?[Đđ]ầu năm 2019: ", fact["statement"]), fact["statement"]
        # the label states the moment once; a member that said "từ ..." or a more
        # precise phrase keeps its own sentence (so it may repeat it)
        assert fact["statement"].split(": ", 1)[0].count("2019") == 1
    original = " ".join(s for _, s in _FILM)
    merged_text = " ".join(f["statement"] for f in merged_survivors)
    # no number invented, none lost
    assert set(_numbers(merged_text)) <= set(_numbers(original))


def test_merge_never_drops_a_number_of_any_member():
    facts = [_fact(i, s) for i, s in _FILM]
    for group in plan_time_groups(facts):
        by_id = {f["fact_id"]: f for f in facts}
        merged = group["statement"]
        for fact_id in group["ids"]:
            for number in _numbers(by_id[fact_id]["statement"]):
                assert number in _numbers(merged)


def test_different_part_of_day_or_clock_time_is_not_merged():
    facts = [
        _fact("d_1", "Rạng sáng 23/11/2025, Junsu cùng hai nhân viên đến căn hộ trên đường Điện Biên Phủ, TPHCM."),
        _fact("d_2", "Tối 23/11/2025, Junsu cùng hai nhân viên rời căn hộ trên đường Điện Biên Phủ, TPHCM."),
        _fact("d_3", "Khoảng 9h48 ngày 23/11/2025, Junsu cùng hai nhân viên gây ẩu đả tại căn hộ Điện Biên Phủ, TPHCM."),
    ]
    assert plan_time_groups(facts) == []


def test_cut_off_fragment_is_not_merged():
    facts = [
        _fact("f_1", "Khoảng giữa tháng 11/2025, trong một lần ăn uống tại Campuchia, Junsu kể với Dongjin vừa thắng tiền lớn."),
        _fact("f_2", "Khoảng giữa tháng 11/2025, khi đi ăn uống tại Campuchia, J."),
    ]
    assert plan_time_groups(facts) == []


# --- round 2: more ways to say a moment -------------------------------------

def _label(text):
    found = time_mentions(text)
    assert len(found) == 1, text
    return found[0]


def test_dates_without_the_word_ngay():
    for text in (
        "Sáng 21/12, giá điện tăng thêm hai nghìn đồng mỗi số.",
        "Chiều 20/12, ban tổ chức công bố danh sách đội thi đấu.",
        "Đơn vị bắt đầu thu phí từ 1/2/2027 theo quy định mới.",
        "Hội nghị khai mạc vào 12/12 tại thủ đô.",
        "Biên bản ký ngày 14-11-2025 tại văn phòng.",
        "Biên bản ký ngày 14.11.2025 tại văn phòng.",
    ):
        assert _label(text)[2][3] == 0, text
    sang = _label("Sáng 21/12, giá điện tăng.")
    assert sang[2][4] == "sáng" and sang[0] == 0


def test_bare_fraction_or_decree_number_is_not_a_date():
    for text in (
        "Nghị định 444/2026/NĐ-CP quy định xử phạt vi phạm hành chính.",
        "Tỷ lệ 3/4 số người được hỏi đồng ý với phương án này.",
        "Quyết định số 991/QĐ-TTg được ban hành năm trước.",
        "Cửa hàng mở cửa 24/7 suốt dịp lễ.",
    ):
        assert not any(m[2][3] == 0 for m in time_mentions(text)), text


def test_quarter_roman_and_day_ranges():
    assert _label("Giá lùi về vùng thấp trong quý IV/2026 vừa qua.")[2][:4] == (2026, 32 * 10 + 1, 32 * 12 + 31, 2)
    assert _label("Giá lùi về vùng thấp trong quý IV năm 2026.")[2][3] == 2
    assert _label("Nhu cầu mua vàng tăng mạnh trong quý III.")[2][3] == 2
    for text in (
        "Lễ hội kéo dài 8–9/12 tại khu di tích.",
        "Lễ hội diễn ra từ ngày 8 đến 9/12 tại khu di tích.",
        "Lễ hội diễn ra từ ngày 8/12 đến 10/12 tại khu di tích.",
        "Giá vàng giảm trong tuần 14–18/12 vừa qua.",
    ):
        interval = _label(text)[2]
        assert interval[3] == 0 and interval[1] < interval[2], text
    assert _label("Giá vàng giảm trong tuần 14–18/12 vừa qua.")[2][4] == "tuần"


def test_a_range_is_its_own_moment_not_a_single_day():
    facts = [
        _fact("r_1", "Từ ngày 8 đến 9/12, lễ hội “Sen Việt” thu hút hàng chục nghìn du khách đến tham quan."),
        _fact("r_2", "Sáng 9/12, lễ hội “Sen Việt” khai mạc với màn trình diễn múa rối nước đặc sắc."),
        _fact("w_1", "Trong tuần 14–18/12, giá cà phê Tây Nguyên giảm gần hai phần trăm trên sàn giao dịch."),
        _fact("w_2", "Sáng 20/12, giá cà phê Tây Nguyên giảm tiếp hai trăm đồng mỗi ký trên sàn giao dịch."),
    ]
    assert plan_time_groups(facts) == []


def test_same_range_and_same_quarter_merge():
    facts = [
        _fact("q_1", "Trong quý IV/2026, Công ty Hoa Sen đạt doanh thu kỷ lục nhờ mảng xuất khẩu tôn mạ."),
        _fact("q_2", "Trong quý IV/2026, Công ty Hoa Sen ghi nhận lợi nhuận tăng mạnh nhờ mảng xuất khẩu tôn mạ."),
        _fact("q_3", "Công ty Hoa Sen lập kế hoạch mở nhà máy mới trong quý IV/2027 tại Bình Dương."),
    ]
    groups = plan_time_groups(facts)
    assert [g["ids"] for g in groups] == [["q_1", "q_2"]]


def test_start_date_wording_is_kept_in_the_label():
    facts = [
        _fact("t_1", "Từ 1/3/2027, Nghị định Mặt Trời cấm bán thuốc lá điện tử tại trường học."),
        _fact("t_2", "Từ ngày 1/3/2027, Nghị định Mặt Trời phạt tiền người bán thuốc lá điện tử cho học sinh."),
    ]
    (group,) = plan_time_groups(facts)
    assert group["label"].lower().startswith("từ ")
    mixed = [
        facts[0],
        _fact("t_3", "Ngày 1/3/2027, Bộ Y tế họp báo giải thích Nghị định Mặt Trời về thuốc lá điện tử."),
    ]
    (group,) = plan_time_groups(mixed)
    assert not group["label"].lower().startswith("từ ")
    assert "Từ 1/3/2027, Nghị định Mặt Trời" in group["statement"]  # its own wording survives


def test_member_more_precise_than_the_label_keeps_its_phrase():
    facts = [
        _fact("n_1", "Từ năm 2027, thành phố cấm xe máy chạy xăng vào khu vực Vành đai Một."),
        _fact("n_2", "Từ đầu năm 2027, thành phố cấm xe máy chạy xăng làm dịch vụ vận tải tại Vành đai Một."),
    ]
    (group,) = plan_time_groups(facts)
    assert "đầu năm 2027" in group["statement"]


def test_cut_out_restriction_word_blocks_lifting_the_year():
    facts = [
        _fact("o_1", "Nếu xét riêng năm 2026, đội tuyển Việt Nam tăng thứ hạng nhanh nhất khu vực Đông Nam Á."),
        _fact("o_2", "Đội tuyển Việt Nam tăng thứ hạng nhanh nhất khu vực Đông Nam Á trong năm 2026."),
    ]
    for group in plan_time_groups(facts):
        assert "riêng" not in group["statement"] or "riêng năm 2026" in group["statement"]


def test_relative_day_words_are_not_a_moment():
    facts = [
        _fact("a_1", "Ngày 3/5, Công an quận Bình Tân bắt giữ Trần Văn Lực cùng ngày tại chợ đầu mối."),
        _fact("a_2", "Ngày 3/5, Công an quận Bình Tân khám xét nhà Trần Văn Lực cùng ngày tại chợ đầu mối."),
    ]
    assert plan_time_groups(facts) == []


def test_parallel_tiers_are_not_one_scene():
    facts = [
        _fact("p_1", "Từ ngày 1/2/2027, phạt tiền từ 5 đến 10 triệu đồng đối với hành vi bán hàng không hóa đơn tại chợ."),
        _fact("p_2", "Từ ngày 1/2/2027, phạt tiền từ 10 đến 15 triệu đồng đối với hành vi bán hàng không hóa đơn tại chợ."),
    ]
    assert plan_time_groups(facts) == []


def test_repeated_idea_is_dropped_not_chained():
    facts = [
        _fact("d_1", "Tháng 12, thẩm phán chỉ định một điều tra viên độc lập theo luật bang để xem xét lập luận của hai bên."),
        _fact("d_2", "Trong tháng 12, thẩm phán đã chỉ định một điều tra viên độc lập theo luật bang để xem xét lập luận hai bên."),
    ]
    out, merged_into = _merged(facts)
    assert len(out) == 1 and merged_into
    assert out[0]["statement"].lower().count("điều tra viên độc lập") == 1


def test_four_ideas_and_ninety_words_chain_long_facts():
    tails = [
        "ký thỏa thuận cung cấp điện mặt trời cho khu công nghiệp phía bắc",
        "khởi công nhà máy xử lý nước thải tại cụm công nghiệp Tân Phú",
        "công bố kế hoạch trồng thêm hai triệu cây xanh dọc đường vành đai",
        "tổ chức hội nghị kêu gọi đầu tư vào dự án đường sắt nội đô",
    ]
    facts = [
        _fact(f"l_{i}", f"Tháng 9/2026, tập đoàn Phương Nam của tỉnh Hòa Bình {tail}.") for i, tail in enumerate(tails)
    ]
    filler = [_fact(f"f_{i}", f"Ngày {i + 1}/1/2020, ông Phạm Văn {chr(65 + i)} nhận giải thưởng báo chí quốc gia.")
              for i in range(20)]
    (group,) = plan_time_groups(facts + filler)
    assert len(group["ids"]) == 4
    words = len(group["statement"].split())
    assert 70 < words <= 90 + 3


def test_clock_times_and_names_block_metric_sum_merge():
    # 4h + 5h = 9h and 3 + 3 = 6 are coincidences, not cumulative totals
    facts = [
        _fact("m_1", "Khoảng 9h48 cùng ngày, Lâm đi mua khăn lau để trả lại căn hộ."),
        _fact("m_2", "Khoảng 5h cùng ngày, Quân và một nữ nhân viên xảy ra mâu thuẫn."),
        _fact("m_3", "Đến khoảng 4h, sau khi thanh toán hóa đơn 40 triệu đồng, ba người rời quán."),
        _fact("m_4", "Cả nhóm gọi 6 nữ tiếp viên phục vụ ăn uống, ca hát tại quán."),
        _fact("m_5", "Khi ra về, Lâm và Quân rủ 3 nữ tiếp viên về căn hộ."),
        _fact("m_6", "Cơ quan điều tra xác định những người này đều trên 18 tuổi và có 3 người được xử lý hành chính."),
    ]
    out, merged_into = condense_facts(facts, time_merge=False)
    assert merged_into == {} and len(out) == 6


def test_real_cumulative_total_still_merges_when_nothing_is_lost():
    facts = [
        _fact("c_1", "Đã tìm thấy 891 bộ hài cốt liệt sĩ tại công viên."),
        _fact("c_2", "Đợt 1 có 731 bộ."),
        _fact("c_3", "Đợt 2 có 160 bộ."),
    ]
    out, merged_into = condense_facts(facts, time_merge=False)
    assert [f["fact_id"] for f in out] == ["c_1"] and set(merged_into) == {"c_2", "c_3"}


def test_range_written_in_different_formats_is_one_moment():
    a = "Học sinh tỉnh Alpha nghỉ Tết từ ngày 2.2.2027 đến hết ngày 12.2.2027, tổng cộng 11 ngày liên tục."
    b = "Theo lịch của tỉnh Alpha, học sinh nghỉ Tết từ 2/2/2027 đến 12/2/2027, tổng cộng 11 ngày liên tục."
    assert _label(a)[2] == _label(b)[2]
    filler = [_fact(f"f_{i}", f"Ngày {i + 1}/1/2020, ông Phạm Văn {chr(65 + i)} nhận giải thưởng báo chí quốc gia.")
              for i in range(10)]
    (group,) = plan_time_groups([_fact("a", a), _fact("b", b)] + filler)
    assert group["ids"] == ["a", "b"]
    assert group["statement"].count("11 ngày") == 1  # the repeated idea is not chained
    assert _label("Học sinh nghỉ 10 ngày, từ 1.2 đến 10.2.2027 theo lịch.")[2][1:4] == (65, 74, 0)


def test_session_and_headline_forms():
    assert _label("VN-Index giảm trong phiên 17/12 với thanh khoản thấp.")[2][3] == 0
    facts = [
        _fact("v_1", "Thị trường tiếp tục điều chỉnh trong phiên 17/12, với VN-Index giảm phiên thứ ba liên tiếp."),
        _fact("v_2", "Chứng khoán ngày 17/12: VN-Index giảm phiên thứ ba liên tiếp, thanh khoản thấp."),
    ]
    out, merged_into = _merged(facts)
    assert merged_into == {"v_2": "v_1"}
    assert "thanh khoản thấp" in out[0]["statement"] or "thanh khoản" in out[0]["statement"]


def test_date_attached_to_a_verb_is_not_lifted_out():
    facts = [
        _fact("h_1", "Tại hội nghị “Ánh Sáng” tổ chức sáng 22/12, Sở Công Thương đã đánh giá kết quả thí điểm."),
        _fact("h_2", "Sáng 22/12, Sở Công Thương cho biết sẽ mở rộng thí điểm sang năm sau tại hội nghị “Ánh Sáng”."),
    ]
    for group in plan_time_groups(facts):
        assert "tổ chức," not in group["statement"]
