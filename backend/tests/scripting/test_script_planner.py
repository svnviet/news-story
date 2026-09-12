from unittest.mock import Mock

import mongomock
from pipeline.scripting.script_planner import ScriptPlanner
from pipeline.scripting.script_template import ScriptTemplateLoader
from repositories.script_plan_repository import ScriptPlanRepository


def sheet(**overrides):
    base = {
        "_id": "sheet-1",
        "cluster_id": "cluster-1",
        "revision": 1,
        "event": {"title": "Sự kiện X", "started_at": "20/7", "category_id": None},
        "confirmed_facts": [
            {
                "fact_id": "f1",
                "subject": "Cơ quan A",
                "predicate": "ghi nhận",
                "sentence": "Tuyến X hạn chế phương tiện.",
                "citation_source_item_ids": ["i1"],
            },
        ],
        "single_source_facts": [],
        "conflicting_facts": [],
        "unknowns": [],
        "timeline": [],
        "source_summary": [{"source_item_id": "i1", "source_id": "vnexpress"}],
    }
    base.update(overrides)
    return base


def test_hook_mirrors_main_event_top_fact():
    plan = ScriptPlanner().build(sheet())
    sections_by_role = {s["section"]: s for s in plan["sections"]}

    assert (
        sections_by_role["hook"]["items"][0]["sentence_raw"]
        == sections_by_role["main_event"]["items"][0]["sentence_raw"]
    )
    assert (
        sections_by_role["hook"]["items"][0]["fact_id"]
        == sections_by_role["main_event"]["items"][0]["fact_id"]
    )
    assert sections_by_role["hook"]["items"][0]["certainty"] == "corroborated"


def test_main_event_and_key_details_split_from_confirmed_facts():
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "f1",
                "sentence": "Fact một.",
                "citation_source_item_ids": ["i1"],
                "independent_source_count": 3,
            },
            {
                "fact_id": "f2",
                "sentence": "Fact hai.",
                "citation_source_item_ids": ["i2"],
                "independent_source_count": 2,
            },
        ]
    )
    plan = ScriptPlanner().build(data)
    sections_by_role = {s["section"]: s for s in plan["sections"]}

    assert [item["fact_id"] for item in sections_by_role["main_event"]["items"]] == [
        "f1"
    ]
    assert [item["fact_id"] for item in sections_by_role["key_details"]["items"]] == [
        "f2"
    ]
    assert all(
        item["certainty"] == "corroborated"
        for item in sections_by_role["key_details"]["items"]
    )


def test_current_directive_beats_generic_corroborated_supporting_detail_as_main_event():
    data = sheet(
        event={
            "title": "Thủ tướng yêu cầu chủ động ứng phó mưa lớn, lũ quét",
            "started_at": "17/8",
            "category_id": None,
        },
        confirmed_facts=[
            {
                "fact_id": "supporting",
                "status": "confirmed",
                "sentence": "Đài Truyền hình Việt Nam tăng cường phổ biến kỹ năng ứng phó mưa lớn, lũ quét.",
                "priority": {"score": 0.7},
                "citation_source_item_ids": ["a", "b", "c"],
            }
        ],
        single_source_facts=[
            {
                "fact_id": "directive",
                "status": "single_source",
                "sentence": "Ngày 17/8, Thủ tướng ban hành công điện yêu cầu chủ động ứng phó mưa lớn, lũ quét.",
                "priority": {"score": 0.6},
                "temporal_status": "CURRENT",
                "citation_source_item_ids": ["d"],
            }
        ],
    )

    plan = ScriptPlanner().build(data)
    main = next(
        section for section in plan["sections"] if section["section"] == "main_event"
    )["items"][0]
    assert main["fact_id"] == "directive"
    assert main["certainty"] == "single_source"


def test_main_event_prefers_shorter_candidate_over_verbatim_padded_sentence():
    """Regression for cluster ce9e95cc: a 50+ word verbatim sentence loaded
    with titles/appositions ("Ngày 3/9, tại trụ sở... Phó Bí thư Thường
    trực Đảng ủy, Phó tổng Thanh tra...") used to win main_event purely on
    priority score, even though ScriptPlanner._fit_duration_budget() can
    never trim main_event afterward (it's absent from REMOVABLE_SECTIONS) --
    so the long sentence alone ate most of the ~30s budget and starved every
    other section, even when a materially shorter confirmed fact said the
    same thing with equal title coverage."""
    title = "Thanh tra Chính phủ tiếp nhận 9 sĩ quan công an biệt phái"
    long_sentence = (
        "Ngày 3 tháng 9, tại trụ sở cơ quan Thanh tra Chính phủ ở Hà Nội, "
        "ông Phó Tổng Thanh tra Chính phủ đã chủ trì một hội nghị công bố "
        "quyết định tiếp nhận 9 sĩ quan Công an Nhân dân biệt phái về công "
        "tác tại Thanh tra Chính phủ theo đúng quy định của Đảng và Nhà nước."
    )
    short_sentence = "Thanh tra Chính phủ tiếp nhận 9 sĩ quan Công an Nhân dân biệt phái."
    data = sheet(
        event={"title": title, "started_at": "3/9", "category_id": None},
        confirmed_facts=[
            {
                "fact_id": "long",
                "sentence": long_sentence,
                "priority": {"score": 0.75},
                "citation_source_item_ids": ["a", "b"],
            },
            {
                "fact_id": "short",
                "sentence": short_sentence,
                "priority": {"score": 0.6},
                "citation_source_item_ids": ["c", "d"],
            },
        ],
    )

    plan = ScriptPlanner().build(data)
    main = next(
        section for section in plan["sections"] if section["section"] == "main_event"
    )["items"][0]

    assert main["fact_id"] == "short"


def test_main_event_never_picks_a_headline_echo_over_a_real_sentence():
    """Regression for clusters c2b08855/3707aa2f/120cbea1/b8a2c3b7/d3bef931:
    EvidenceUnitBuilder feeds an article's own title_raw into fact
    extraction as a section alongside summary/body (see
    fact_sheet_service.py._build_evidence_units), so an article's headline
    can itself become a "fact" -- verbatim, near-total title overlap by
    construction, and short. The length-preference fix above made this
    worse on its own: a headline clears the no-penalty time budget easily,
    while a genuine, longer body sentence carrying real information got
    penalized for its length instead. A headline-echo candidate must lose
    to a real sentence regardless of overlap or brevity -- detected via
    EvidenceUnitBuilder's own sentence segmentation, which only ever splits
    on terminal punctuation, so a genuine extracted sentence always ends
    with one and a Vietnamese headline conventionally never does."""
    title = "Bắt tạm giam Thứ trưởng Bộ Y tế Trần Văn Thuấn"
    headline_echo = "Bắt tạm giam Thứ trưởng Bộ Y tế Trần Văn Thuấn"
    real_sentence = (
        "Cơ quan điều tra khởi tố và bắt tạm giam ông Trần Văn Thuấn, "
        "Thứ trưởng Bộ Y tế, về tội nhận hối lộ."
    )
    data = sheet(
        event={"title": title, "started_at": "2/9", "category_id": None},
        confirmed_facts=[
            {
                "fact_id": "headline",
                "sentence": headline_echo,
                "priority": {"score": 0.6},
                "citation_source_item_ids": ["a"],
            },
            {
                "fact_id": "real",
                "sentence": real_sentence,
                "priority": {"score": 0.6},
                "citation_source_item_ids": ["b"],
            },
        ],
    )

    plan = ScriptPlanner().build(data)
    main = next(
        section for section in plan["sections"] if section["section"] == "main_event"
    )["items"][0]

    assert main["fact_id"] == "real"


def test_long_news_template_allows_a_bigger_budget_than_short_news():
    """long-news.yaml exists purely as config (bigger duration/max_items) --
    ScriptPlanner/ScriptContextBuilder need no code changes to honor it.
    9 confirmed facts (short, ends with ".", no headline-echo/verbosity
    penalties in play, each about a genuinely distinct detail so
    FactRelevanceFilter's dedup doesn't merge them) -- short-news would cap
    key_details at 4; long-news at 8, so all 8 non-main_event facts should
    survive here."""
    details = [
        "Sự kiện diễn ra tại trung tâm hội nghị thành phố.",
        "Ban tổ chức xác nhận có hơn năm trăm đại biểu tham dự.",
        "Chương trình khai mạc lúc tám giờ sáng theo lịch công bố.",
        "Đại diện các bộ ngành liên quan đều có mặt phát biểu.",
        "Nội dung chính tập trung vào cải cách thủ tục hành chính.",
        "Nhiều doanh nghiệp trong khu vực cử đại diện tham gia.",
        "Phần thảo luận bàn tròn kéo dài suốt buổi chiều.",
        "Kết quả cuộc họp sẽ được công bố rộng rãi tuần tới.",
        "Ban tổ chức cảm ơn các đơn vị tài trợ chương trình.",
    ]
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": f"f{i}",
                "sentence": details[i],
                "citation_source_item_ids": [f"i{i}"],
                "priority": {"score": 1.0 - i * 0.05},
            }
            for i in range(9)
        ]
    )

    plan = ScriptPlanner().build(data, template_id="long-news")

    assert plan["duration"]["min_seconds"] == 180
    assert plan["duration"]["max_seconds"] == 300
    key_details = next(
        s for s in plan["sections"] if s["section"] == "key_details"
    )["items"]
    assert len(key_details) == 8


def test_explanation_certainty_splits_attributed_vs_single_source():
    data = sheet(
        single_source_facts=[
            {
                "fact_id": "f2",
                "subject": "một quan chức Mỹ",
                "predicate": "cho biết",
                "sentence": "Quan chức cho biết thông tin X.",
                "citation_source_item_ids": ["i2"],
            },
            {
                "fact_id": "f3",
                "subject": "Báo Y",
                "predicate": "đưa tin",
                "sentence": "Báo Y đưa tin về sự việc.",
                "citation_source_item_ids": ["i3"],
            },
        ]
    )
    plan = ScriptPlanner().build(data)
    explanation = next(s for s in plan["sections"] if s["section"] == "explanation")
    by_id = {item["fact_id"]: item for item in explanation["items"]}

    assert by_id["f2"]["certainty"] == "attributed"
    assert by_id["f2"]["attribution"] == {"speaker": "một quan chức Mỹ"}
    assert by_id["f3"]["certainty"] == "single_source"
    assert "attribution" not in by_id["f3"]


def test_explanation_certainty_falls_back_to_quote_punctuation_when_predicate_is_blank():
    """Regression for the "Theo nguồn tin" investigation (cluster
    5af9249a, fact_109/fact_120): LocalFactExtractor sometimes leaves
    predicate/subject blank for an opinion/quote sentence, which used to
    make it read as flat unattributed reporting instead of someone's quoted
    view."""
    data = sheet(
        single_source_facts=[
            {
                "fact_id": "f_quote",
                "subject": "",
                "predicate": "",
                "sentence": '"Chưa thể nói bóng đá Việt Nam đã vượt qua Thái Lan", chuyên gia nhận định.',
                "citation_source_item_ids": ["i2"],
            },
        ]
    )
    plan = ScriptPlanner().build(data)
    explanation = next(s for s in plan["sections"] if s["section"] == "explanation")
    item = next(i for i in explanation["items"] if i["fact_id"] == "f_quote")

    assert item["certainty"] == "attributed"


def test_explanation_certainty_falls_back_to_first_person_opinion_marker():
    data = sheet(
        single_source_facts=[
            {
                "fact_id": "f_opinion",
                "subject": "",
                "predicate": "",
                "sentence": "Tôi cho rằng đây chỉ là bước khởi đầu.",
                "citation_source_item_ids": ["i2"],
            },
        ]
    )
    plan = ScriptPlanner().build(data)
    explanation = next(s for s in plan["sections"] if s["section"] == "explanation")
    item = next(i for i in explanation["items"] if i["fact_id"] == "f_opinion")

    assert item["certainty"] == "attributed"


def test_explanation_certainty_stays_single_source_when_blank_and_no_text_signal():
    """The fallback only fires on an actual opinion/quote signal -- a plain
    blank-predicate factual sentence must not be swept into "attributed"
    just because subject/predicate happen to be missing."""
    data = sheet(
        single_source_facts=[
            {
                "fact_id": "f_plain",
                "subject": "",
                "predicate": "",
                "sentence": "Tuyến đường sẽ mở cửa trở lại vào ngày mai.",
                "citation_source_item_ids": ["i2"],
            },
        ]
    )
    plan = ScriptPlanner().build(data)
    explanation = next(s for s in plan["sections"] if s["section"] == "explanation")
    item = next(i for i in explanation["items"] if i["fact_id"] == "f_plain")

    assert item["certainty"] == "single_source"
    assert "attribution" not in item


def test_key_details_promotes_single_source_facts_when_nothing_is_confirmed():
    """Regression for cluster 3707aa2f: 4 independent publishers paraphrased
    the same government directive differently, so LocalFactExtractor's
    verbatim-only citation merge produced zero confirmed_facts despite
    genuine multi-source coverage -- key_details must not sit empty just
    because nothing happened to match verbatim."""
    data = sheet(
        confirmed_facts=[],
        single_source_facts=[
            {"fact_id": "main", "status": "single_source", "sentence": "Chính phủ yêu cầu rà soát quy định khoảng cách an toàn.", "priority": {"score": 0.9}, "citation_source_item_ids": ["i1"]},
            {"fact_id": "k1", "status": "single_source", "sentence": "Bộ Công an phối hợp rà soát mức phạt.", "priority": {"score": 0.7}, "citation_source_item_ids": ["i2"]},
            {"fact_id": "k2", "status": "single_source", "sentence": "Cục CSGT ghi nhận tình hình vi phạm.", "priority": {"score": 0.6}, "citation_source_item_ids": ["i3"]},
            {"fact_id": "k3", "status": "single_source", "sentence": "Sở Giao thông vận tải Hà Nội nêu ý kiến.", "priority": {"score": 0.5}, "citation_source_item_ids": ["i5"]},
            {"fact_id": "k4", "status": "single_source", "sentence": "Đại diện doanh nghiệp vận tải phản hồi đề xuất.", "priority": {"score": 0.4}, "citation_source_item_ids": ["i6"]},
            {"fact_id": "e1", "status": "single_source", "sentence": "Một cán bộ địa phương nêu thêm bối cảnh.", "priority": {"score": 0.1}, "citation_source_item_ids": ["i4"]},
        ],
    )
    plan = ScriptPlanner().build(data)
    sections_by_role = {s["section"]: s for s in plan["sections"]}

    key_detail_ids = [item["fact_id"] for item in sections_by_role["key_details"]["items"]]
    assert key_detail_ids == ["k1", "k2", "k3", "k4"]  # KEY_DETAILS_FALLBACK_COUNT == template's key_details.max_items == 4
    assert all(item["certainty"] == "single_source" for item in sections_by_role["key_details"]["items"])
    # e1 (lowest priority, beyond the promoted slice) is what's left for
    # explanation -- it must not also appear in key_details.
    explanation_ids = [item["fact_id"] for item in sections_by_role["explanation"]["items"]]
    assert explanation_ids == ["e1"]
    assert not set(key_detail_ids) & set(explanation_ids)


def test_key_details_stays_empty_when_the_only_confirmed_fact_is_main_event():
    """A cluster with exactly one confirmed fact (which becomes main_event)
    must keep behaving as before this change -- its single-source facts stay
    in the weaker explanation role, not promoted into key_details."""
    data = sheet(
        single_source_facts=[
            {"fact_id": "f2", "sentence": "Chi tiết phụ.", "citation_source_item_ids": ["i2"]},
        ]
    )
    plan = ScriptPlanner().build(data)
    sections_by_role = {s["section"]: s for s in plan["sections"]}

    assert "key_details" not in sections_by_role
    assert [item["fact_id"] for item in sections_by_role["explanation"]["items"]] == ["f2"]


def test_category_overlay_changes_instruction_not_wording():
    two_facts = {
        "confirmed_facts": [
            {
                "fact_id": "f1",
                "sentence": "Fact một.",
                "citation_source_item_ids": ["i1"],
            },
            {
                "fact_id": "f2",
                "sentence": "Fact hai.",
                "citation_source_item_ids": ["i2"],
            },
        ]
    }
    base_plan = ScriptPlanner().build(sheet(**two_facts))
    the_thao_plan = ScriptPlanner().build(
        sheet(
            event={
                "title": "Sự kiện X",
                "started_at": "20/7",
                "category_id": "the-thao",
            },
            **two_facts,
        )
    )

    base_instruction = next(
        s for s in base_plan["sections"] if s["section"] == "key_details"
    )["instruction"]
    the_thao_instruction = next(
        s for s in the_thao_plan["sections"] if s["section"] == "key_details"
    )["instruction"]
    assert base_instruction != the_thao_instruction

    # Wording (sentence_raw) is untouched -- only instruction text differs.
    base_sentence = next(
        s for s in base_plan["sections"] if s["section"] == "main_event"
    )["items"][0]["sentence_raw"]
    the_thao_sentence = next(
        s for s in the_thao_plan["sections"] if s["section"] == "main_event"
    )["items"][0]["sentence_raw"]
    assert base_sentence == the_thao_sentence


def test_every_category_overlay_defines_its_own_hook_instruction():
    """Regression: hook used to be the one section every category overlay
    left un-overridden (by convention, not a code limit -- ScriptTemplateLoader
    merges whatever section keys an overlay defines), so a product-launch
    cluster in kinh-doanh/cong-nghe got the generic "diễn biến mới" framing
    meant for developing news. Every category now defines its own hook."""
    categories = [
        "cong-nghe", "giai-tri", "giao-duc", "kinh-doanh", "phap-luat",
        "suc-khoe", "tam-su", "the-gioi", "the-thao", "thoi-su", "y-kien",
    ]
    loader = ScriptTemplateLoader()
    for category_id in categories:
        overlay_hook = loader.load("short-news", category_id)["sections"]["hook"]["instruction"]
        assert overlay_hook.strip(), f"{category_id} has no hook instruction"


def test_unknown_category_falls_back_to_base_silently():
    plan = ScriptPlanner().build(
        sheet(
            event={
                "title": "Sự kiện X",
                "started_at": "20/7",
                "category_id": "khong-ton-tai",
            }
        )
    )
    assert plan["status"] in ("READY_FOR_WRITER", "NEEDS_REVIEW", "INSUFFICIENT")


def test_technology_category_loads_technology_overlay():
    plan = ScriptPlanner().build(
        sheet(
            event={
                "title": "Ba nhà khoa học được TIME vinh danh",
                "started_at": "31/8",
                "category_id": "cong-nghe",
            },
            confirmed_facts=[
                {
                    "fact_id": "f1",
                    "sentence": "TIME công bố danh sách TIME100 AI 2026.",
                    "citation_source_item_ids": ["i1"],
                },
                {
                    "fact_id": "f2",
                    "sentence": "Danh sách có ba nhà khoa học từng được VinFuture vinh danh.",
                    "citation_source_item_ids": ["i2"],
                },
            ],
        )
    )
    key_details = next(
        section for section in plan["sections"] if section["section"] == "key_details"
    )
    assert "công nghệ" in key_details["instruction"]


def test_status_insufficient_when_no_facts():
    data = sheet(confirmed_facts=[], single_source_facts=[])
    plan = ScriptPlanner().build(data)
    assert plan["status"] == "INSUFFICIENT"
    assert plan["sections"] == []


def test_status_needs_review_when_uncertainty_present():
    data = sheet(
        conflicting_facts=[
            {
                "field": "victim_count",
                "values": [
                    {"value": "2", "source_item_ids": ["i1"]},
                    {"value": "3", "source_item_ids": ["i2"]},
                ],
                "independent_source_count": 2,
            }
        ]
    )
    plan = ScriptPlanner().build(data)
    assert plan["status"] == "NEEDS_REVIEW"
    conflicting = next(
        s for s in plan["sections"] if s["section"] == "conflicting_information"
    )
    assert conflicting["items"][0]["certainty"] == "disputed"
    # closing is mandatory when there's real uncertainty -- never left empty --
    # and mirrors the highest-priority unresolved item (conflict over unknown).
    closing = next(s for s in plan["sections"] if s["section"] == "closing")
    assert len(closing["items"]) == 1
    assert closing["items"][0]["certainty"] == "disputed"
    assert closing["items"][0]["fact_id"] == conflicting["items"][0]["fact_id"]


def test_status_is_not_needs_review_when_raw_uncertainty_gets_filtered_to_nothing():
    """A conflict that fails _valid_conflict() (here: unrecognized field) is
    real raw data on the fact sheet, but not a reviewable one -- status must
    agree with what actually survived filtering, not the raw presence of
    conflicting_facts/unknowns, or it claims NEEDS_REVIEW with no closing
    item to back it up (the bug this test guards against)."""
    data = sheet(
        conflicting_facts=[
            {
                "field": "not_a_recognized_field",
                "values": [
                    {"value": "a", "source_item_ids": ["i1"]},
                    {"value": "b", "source_item_ids": ["i2"]},
                ],
                "independent_source_count": 2,
            }
        ]
    )
    plan = ScriptPlanner().build(data)
    assert plan["status"] == "READY_FOR_WRITER"
    assert not any(s["section"] == "closing" for s in plan["sections"])
    assert not any(s["section"] == "conflicting_information" for s in plan["sections"])


def test_closing_falls_back_to_unknown_when_no_conflict():
    data = sheet(
        unknowns=[
            {"question": "liệu con số cuối cùng là bao nhiêu?", "source_item_id": "i1"}
        ]
    )
    plan = ScriptPlanner().build(data)
    closing = next(s for s in plan["sections"] if s["section"] == "closing")
    assert closing["items"][0]["certainty"] == "uncertain"


def test_closing_survives_duration_trimming_and_can_exceed_max_seconds():
    """closing is exempt from the duration budget -- appended after trimming,
    so it's never a candidate for removal and its words can push the plan
    past max_seconds ("cho phép kéo dài thời gian")."""
    long_sentence = " ".join(["tin"] * 60) + "."
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "f1",
                "sentence": long_sentence,
                "citation_source_item_ids": ["i1"],
            }
        ]
        + [
            {
                "fact_id": f"k{i}",
                "sentence": long_sentence,
                "citation_source_item_ids": ["i1"],
            }
            for i in range(1, 4)
        ],
        single_source_facts=[
            {
                "fact_id": "e1",
                "subject": "Báo Z",
                "predicate": "đưa tin",
                "sentence": long_sentence,
                "citation_source_item_ids": ["i2"],
            }
        ],
        conflicting_facts=[
            {
                "field": "victim_count",
                "values": [
                    {"value": "2", "source_item_ids": ["i1"]},
                    {"value": "3", "source_item_ids": ["i2"]},
                ],
                "independent_source_count": 2,
            }
        ],
    )
    plan = ScriptPlanner().build(data)
    closing = next(s for s in plan["sections"] if s["section"] == "closing")
    assert len(closing["items"]) == 1
    assert not any(e["section"] == "closing" for e in plan["excluded"])


def test_status_ready_for_writer_when_complete_and_certain():
    plan = ScriptPlanner().build(sheet())
    assert plan["status"] == "READY_FOR_WRITER"
    assert not any(s["section"] == "closing" for s in plan["sections"])


def test_timeline_needs_at_least_two_milestones():
    data = sheet(timeline=[{"date": "20/7", "description": "Sự việc được ghi nhận."}])
    plan = ScriptPlanner().build(data)
    assert not any(s["section"] == "timeline" for s in plan["sections"])

    data["timeline"].append(
        {"date": "21/7", "description": "Cơ quan chức năng vào cuộc."}
    )
    plan = ScriptPlanner().build(data)
    timeline = next(s for s in plan["sections"] if s["section"] == "timeline")
    assert len(timeline["items"]) == 2


def test_timeline_omits_duplicate_date_variants_of_the_same_forecast():
    data = sheet(
        timeline=[
            {
                "date": "17/8",
                "description": "Từ đêm 17/8 đến ngày 21/8, Bắc Bộ có thể mưa lớn 150-300mm.",
                "independent_source_count": 2,
            },
            {
                "date": "21/8",
                "description": "Từ đêm ngày 17 đến hết 21/8, khu vực Bắc Bộ có thể mưa lớn 150-300mm.",
                "independent_source_count": 3,
            },
        ]
    )

    plan = ScriptPlanner().build(data)
    assert not any(section["section"] == "timeline" for section in plan["sections"])


def test_max_items_truncation_records_excluded_reason():
    # Each key_detail is about a genuinely distinct sub-fact -- FactRelevanceFilter's
    # dedup would otherwise merge near-identical boilerplate ("Chi tiết N...")
    # sentences that only differ by a number, defeating the point of this test.
    key_details_pool = [
        "Nhân chứng cho biết sự việc xảy ra vào buổi tối.",
        "Cơ quan chức năng đã có mặt để ghi nhận hiện trường.",
        "Nhiều người dân xung quanh khu vực đã chứng kiến sự việc.",
        "Camera an ninh gần đó đã ghi lại toàn bộ diễn biến.",
        "Đại diện chính quyền địa phương xác nhận đang xác minh thêm.",
    ]
    data = sheet(
        confirmed_facts=[
            {"fact_id": "f1", "sentence": "Main.", "citation_source_item_ids": ["i1"]}
        ]
        + [
            {
                "fact_id": f"k{i}",
                "sentence": key_details_pool[i - 1],
                "citation_source_item_ids": ["i1"],
            }
            for i in range(1, 6)
        ]
    )
    plan = ScriptPlanner().build(data)
    key_details = next(s for s in plan["sections"] if s["section"] == "key_details")
    assert len(key_details["items"]) == 4  # short-news.yaml key_details.max_items
    max_items_excluded = [
        e for e in plan["excluded"] if e["reason"] == "max_items_exceeded"
    ]
    assert len(max_items_excluded) == 1
    assert max_items_excluded[0]["fact_id"] == "k5"


def test_duration_budget_trims_lowest_priority_first_and_never_drops_main_event():
    long_sentence = " ".join(["tin"] * 30) + "."
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "f1",
                "sentence": long_sentence,
                "citation_source_item_ids": ["i1"],
            }
        ]
        + [
            {
                "fact_id": f"k{i}",
                "sentence": long_sentence,
                "citation_source_item_ids": ["i1"],
            }
            for i in range(1, 4)
        ],
        single_source_facts=[
            {
                "fact_id": "e1",
                "subject": "Báo Z",
                "predicate": "đưa tin",
                "sentence": long_sentence,
                "citation_source_item_ids": ["i2"],
            }
        ],
    )
    plan = ScriptPlanner().build(data)
    sections_by_role = {s["section"]: s for s in plan["sections"]}

    # hook mirrors main_event verbatim -- excluded here too, matching
    # production's _narration_word_count (it's not additional content).
    total_words = sum(
        len(item["sentence_raw"].split())
        for section in plan["sections"]
        for item in section["items"]
        if section["section"] != "hook"
    )
    assert total_words <= int(plan["duration"]["max_seconds"] * 2.2)
    assert len(sections_by_role["main_event"]["items"]) == 1
    budget_excluded = [
        e for e in plan["excluded"] if e["reason"] == "duration_budget_exceeded"
    ]
    assert budget_excluded
    # explanation (lower priority than key_details) trimmed before key_details.
    assert budget_excluded[0]["section"] == "explanation"


def test_recommended_seconds_reflects_selected_word_count():
    plan = ScriptPlanner().build(sheet())
    total_words = sum(
        len(item["sentence_raw"].split())
        for section in plan["sections"]
        for item in section["items"]
        if section["section"] != "hook"
    )
    assert plan["duration"]["recommended_seconds"] == round(total_words / 2.2)


def test_recommended_seconds_uses_vimo_ai_speaking_rate_when_available():
    vimo_client = Mock()
    vimo_client.get_tts_settings.return_value = {"speaking_rate": 2.0}
    plan = ScriptPlanner(vimo_client=vimo_client).build(sheet())
    total_words = sum(
        len(item["sentence_raw"].split())
        for section in plan["sections"]
        for item in section["items"]
        if section["section"] != "hook"
    )

    # 150 wpm * 2.0 speaking_rate / 60 = 5.0 words/sec, not the 2.2 default.
    assert plan["duration"]["recommended_seconds"] == round(total_words / 5.0)


def test_recommended_seconds_falls_back_when_vimo_ai_is_unreachable():
    vimo_client = Mock()
    vimo_client.get_tts_settings.side_effect = RuntimeError("connection refused")
    plan = ScriptPlanner(vimo_client=vimo_client).build(sheet())
    total_words = sum(
        len(item["sentence_raw"].split())
        for section in plan["sections"]
        for item in section["items"]
        if section["section"] != "hook"
    )

    assert plan["duration"]["recommended_seconds"] == round(total_words / 2.2)


def test_generate_is_idempotent_via_repository():
    db = mongomock.MongoClient().db
    repository = ScriptPlanRepository(db)
    planner = ScriptPlanner(repository=repository)
    data = sheet()

    first = planner.generate(data)
    second = planner.generate(data)

    assert first["script_plan_id"] == second["script_plan_id"]
    assert db.script_plans.count_documents({}) == 1


def test_generate_force_rebuilds_but_keeps_same_plan_id():
    db = mongomock.MongoClient().db
    repository = ScriptPlanRepository(db)
    planner = ScriptPlanner(repository=repository)
    data = sheet()

    first = planner.generate(data)
    second = planner.generate(data, force=True)

    assert first["script_plan_id"] == second["script_plan_id"]
    assert db.script_plans.count_documents({}) == 1


def test_repository_get_latest_for_cluster():
    db = mongomock.MongoClient().db
    repository = ScriptPlanRepository(db)
    planner = ScriptPlanner(repository=repository)
    plan = planner.generate(sheet())

    latest = repository.get_latest_for_cluster("cluster-1")

    assert latest["script_plan_id"] == plan["script_plan_id"]
