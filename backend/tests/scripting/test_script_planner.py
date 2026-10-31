from unittest.mock import Mock

import mongomock
from pipeline.scripting.script_planner import (
    ScriptPlanner,
    _evaluate_content_sufficiency,
    _evaluate_sufficiency_scoring,
)
from pipeline.scripting.script_template import ScriptTemplateLoader
from repositories.script_plan_repository import ScriptPlanRepository
from settings import Config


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
    priority score, even though main_event is never re-trimmed once
    selected -- so the long sentence rode all the way to the writer, even
    when a materially shorter confirmed fact said the same thing with equal
    title coverage."""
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
    # Each detail deliberately repeats "hội nghị" (the event itself) so it
    # shares a topical token with main_event -- key_details must now be
    # relevant to the selected main_event, not merely survive filtering.
    details = [
        "Hội nghị khai mạc tại trung tâm thành phố hôm nay.",
        "Ban tổ chức hội nghị xác nhận có hơn năm trăm đại biểu tham dự.",
        "Chương trình hội nghị bắt đầu lúc tám giờ sáng theo lịch công bố.",
        "Đại diện các bộ ngành tham dự hội nghị đều có phát biểu.",
        "Nội dung hội nghị tập trung vào cải cách thủ tục hành chính.",
        "Nhiều doanh nghiệp trong khu vực cử đại diện dự hội nghị.",
        "Phần thảo luận bàn tròn của hội nghị kéo dài suốt buổi chiều.",
        "Kết quả hội nghị sẽ được công bố rộng rãi trong tuần tới.",
        "Ban tổ chức hội nghị cảm ơn các đơn vị tài trợ chương trình.",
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
                "sentence": "Quan chức cho biết tuyến đường này thường có nhiều phương tiện qua lại.",
                "citation_source_item_ids": ["i2"],
            },
            {
                "fact_id": "f3",
                "subject": "Báo Y",
                "predicate": "đưa tin",
                "sentence": "Báo Y đưa tin thêm về lưu lượng phương tiện qua tuyến đường trong giờ cao điểm.",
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
                "sentence": '"Tuyến đường này chưa thể thông xe hoàn toàn trở lại", chuyên gia giao thông nhận định.',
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
                "sentence": "Tôi cho rằng việc điều chỉnh giao thông trên tuyến này chỉ là bước khởi đầu.",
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
    # Each candidate shares at least one topical token with main_event
    # ("an toàn" / "giao thông") -- relevant to it, not just topically
    # clustered around the same directive -- while staying short enough
    # (and distinct enough from each other) to not trip the duration budget
    # or FactRelevanceFilter's own near-duplicate dedup.
    data = sheet(
        confirmed_facts=[],
        single_source_facts=[
            {"fact_id": "main", "status": "single_source", "sentence": "Chính phủ yêu cầu siết chặt an toàn giao thông.", "priority": {"score": 0.9}, "citation_source_item_ids": ["i1"]},
            {"fact_id": "k1", "status": "single_source", "sentence": "Bộ Công an kiểm tra thiết bị bảo đảm an toàn.", "priority": {"score": 0.7}, "citation_source_item_ids": ["i2"]},
            {"fact_id": "k2", "status": "single_source", "sentence": "Cảnh sát giao thông tăng cường tuần tra ban đêm.", "priority": {"score": 0.6}, "citation_source_item_ids": ["i3"]},
            {"fact_id": "k3", "status": "single_source", "sentence": "Sở Giao thông đề xuất tăng mức xử phạt vi phạm.", "priority": {"score": 0.5}, "citation_source_item_ids": ["i5"]},
            {"fact_id": "k4", "status": "single_source", "sentence": "Doanh nghiệp vận tải phản hồi về quy định an toàn.", "priority": {"score": 0.4}, "citation_source_item_ids": ["i6"]},
            {"fact_id": "e1", "status": "single_source", "sentence": "Cán bộ địa phương nêu bối cảnh về an toàn.", "priority": {"score": 0.1}, "citation_source_item_ids": ["i4"]},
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


def test_key_details_promoted_single_source_fact_keeps_attribution():
    """Same attribution.speaker stamping explanation_items already got --
    a promoted single-source fact in key_details (see
    test_key_details_promotes_single_source_facts_when_nothing_is_confirmed)
    can also land on certainty "attributed" (_fact_certainty defers to
    _explanation_certainty for any single_source fact), and must not lose
    its speaker just because it ended up in key_details instead of
    explanation."""
    data = sheet(
        confirmed_facts=[],
        single_source_facts=[
            {"fact_id": "main", "status": "single_source", "sentence": "Chính phủ yêu cầu siết chặt an toàn giao thông.", "priority": {"score": 0.9}, "citation_source_item_ids": ["i1"]},
            {"fact_id": "k1", "status": "single_source", "subject": "Bộ Công an", "predicate": "cho biết", "sentence": "Bộ Công an cho biết sẽ kiểm tra thiết bị bảo đảm an toàn.", "priority": {"score": 0.7}, "citation_source_item_ids": ["i2"]},
            {"fact_id": "k2", "status": "single_source", "sentence": "Cảnh sát giao thông tăng cường tuần tra ban đêm.", "priority": {"score": 0.6}, "citation_source_item_ids": ["i3"]},
            {"fact_id": "k3", "status": "single_source", "sentence": "Sở Giao thông đề xuất tăng mức xử phạt vi phạm.", "priority": {"score": 0.5}, "citation_source_item_ids": ["i5"]},
            {"fact_id": "k4", "status": "single_source", "sentence": "Doanh nghiệp vận tải phản hồi về quy định an toàn.", "priority": {"score": 0.4}, "citation_source_item_ids": ["i6"]},
        ],
    )
    plan = ScriptPlanner().build(data)
    key_details = next(s for s in plan["sections"] if s["section"] == "key_details")
    by_id = {item["fact_id"]: item for item in key_details["items"]}

    assert by_id["k1"]["certainty"] == "attributed"
    assert by_id["k1"]["attribution"] == {"speaker": "Bộ Công an"}
    assert by_id["k2"]["certainty"] == "single_source"
    assert "attribution" not in by_id["k2"]


def test_content_sufficiency_requires_multiple_related_events_when_configured():
    """qna-news.yaml's require_multiple_related_events: a merged cluster
    group's fact sheet stamps source_cluster_ids (see
    GroupMaterializer._build_fact_sheet); a standalone cluster's fact
    sheet never has that key. Even a cluster whose qa_blocks already clear
    min_answerable_questions must still fail this gate when it isn't
    actually a merged multi-event group."""
    qa_blocks = [
        {
            "question_id": f"q{i}",
            "status": "answerable",
            "counts_toward_sufficiency": True,
            "answer_word_count": 50,
        }
        for i in range(4)
    ]
    config = {
        "min_answerable_questions": 4,
        "min_words_per_answerable_question": 40,
        "require_multiple_related_events": True,
    }

    standalone = _evaluate_content_sufficiency(qa_blocks, config, {"cluster_id": "c1"})
    assert standalone["sufficient"] is False
    assert standalone["related_event_count"] == 0

    merged = _evaluate_content_sufficiency(
        qa_blocks, config, {"cluster_id": "group1", "source_cluster_ids": ["c1", "c2"]}
    )
    assert merged["sufficient"] is True
    assert merged["related_event_count"] == 2


def test_content_sufficiency_ignores_related_event_count_when_not_required():
    qa_blocks = [
        {
            "question_id": f"q{i}",
            "status": "answerable",
            "counts_toward_sufficiency": True,
            "answer_word_count": 50,
        }
        for i in range(4)
    ]
    config = {"min_answerable_questions": 4, "min_words_per_answerable_question": 40}

    result = _evaluate_content_sufficiency(qa_blocks, config, {"cluster_id": "c1"})
    assert result["sufficient"] is True
    assert result["require_multiple_related_events"] is False


def test_narrative_template_is_none_for_a_template_without_qa_blocks():
    plan = ScriptPlanner().build(sheet(), template_id="short-news")

    assert plan["narrative_template"] is None


def test_narrative_template_maps_qa_blocks_to_vimo_ais_narrative_roles():
    """qna-news.yaml is qa_blocks:true -- narrative_template should mirror
    the qa_blocks' canonical questions as vimo-ai's role enum (see
    docs/vimo-ai-integration-notes.md), with every section's fact_ids
    staying inside the facts that actually got selected."""
    plan = ScriptPlanner().build(
        sheet(
            confirmed_facts=[
                {
                    "fact_id": "f1",
                    "subject": "Cơ quan A",
                    "predicate": "ghi nhận",
                    "sentence": "Cơ quan A ghi nhận tuyến X hạn chế phương tiện.",
                    "citation_source_item_ids": ["i1"],
                },
                {
                    "fact_id": "f3",
                    "sentence": "Ba công nhân trên tuyến X bị thiệt hại nặng trong vụ việc.",
                    "citation_source_item_ids": ["i1"],
                },
            ],
            # q_why's marker spec only scans the "explanation" pool (see
            # _QA_BLOCK_SPECS), which is sourced from single_source_facts,
            # not confirmed_facts -- see ScriptContextBuilder.
            single_source_facts=[
                {
                    "fact_id": "f2",
                    "sentence": "Nguyên nhân do sạt lở đất nghiêm trọng trên tuyến X.",
                    "citation_source_item_ids": ["i1"],
                },
            ],
        ),
        template_id="qna-news",
    )

    narrative_template = plan["narrative_template"]
    assert narrative_template["template_id"] == "qna-news-qa"
    sections_by_id = {s["section_id"]: s for s in narrative_template["sections"]}

    assert sections_by_id["hook"]["role"] == "hook"
    assert sections_by_id["hook"]["fact_ids"] == ["f1"]
    assert sections_by_id["hook"]["instruction_type"] == "hook_prompt"
    assert sections_by_id["q_what_happened"]["role"] == "main_event"
    assert "f1" in sections_by_id["q_what_happened"]["fact_ids"]
    assert sections_by_id["q_why"]["role"] == "analysis"
    assert "f2" in sections_by_id["q_why"]["fact_ids"]
    assert sections_by_id["q_responsibility"]["role"] == "impact"
    assert "f3" in sections_by_id["q_responsibility"]["fact_ids"]
    # An unanswered question vimo-ai will not explain gets no section (no
    # filler scene); its qa_block stays "unanswerable" for the sufficiency score.
    assert "q_next" not in sections_by_id
    gap_ids = {i["fact_id"] for s in plan["sections"] for i in s["items"]}
    assert "q_next_gap" not in gap_ids

    all_fact_ids = {item["fact_id"] for section in plan["sections"] for item in section["items"]}
    for section in narrative_template["sections"]:
        for fact_id in section["fact_ids"]:
            assert fact_id in all_fact_ids


def test_narrative_template_section_ids_are_unique():
    plan = ScriptPlanner().build(sheet(), template_id="qna-news")

    section_ids = [s["section_id"] for s in plan["narrative_template"]["sections"]]
    assert len(section_ids) == len(set(section_ids))


def _qa_blocks_with_missing(missing_question_ids):
    """All 6 canonical questions, synthetically answerable except the
    given ones -- mirrors _content_sufficiency's own synthetic qa_blocks
    test pattern above, for testing _evaluate_sufficiency_scoring in
    isolation from real fact selection."""
    all_ids = [
        "q_what_happened", "q_why", "q_timeline",
        "q_responsibility", "q_next", "q_unresolved",
    ]
    return [
        {
            "question_id": qid,
            "status": "unanswerable" if qid in missing_question_ids else "answerable",
            "answer_fact_ids": [] if qid in missing_question_ids else [f"{qid}_fact"],
        }
        for qid in all_ids
    ]


def test_sufficiency_scoring_is_none_without_qa_blocks():
    assert _evaluate_sufficiency_scoring([], "thoi-su") is None


def test_sufficiency_scoring_recommends_publish_as_is_when_nothing_is_missing():
    result = _evaluate_sufficiency_scoring(_qa_blocks_with_missing([]), "thoi-su")

    assert result["missing_information"] == []
    assert result["narrative_coherence_score"] == 1.0
    assert result["recommended_action"] == "publish_as_is"


def test_sufficiency_scoring_recommends_force_full_coverage_when_every_gap_is_explainer_eligible():
    # q_why (analysis) and q_timeline (background) are both
    # EXPLAINER_ELIGIBLE_ROLES -- vimo-ai can supplement both.
    result = _evaluate_sufficiency_scoring(
        _qa_blocks_with_missing(["q_why", "q_timeline"]), "thoi-su"
    )

    assert result["missing_information"] == ["q_why", "q_timeline"]
    assert result["enrichment_plan"] == {
        "vimo_can_supplement": ["q_why", "q_timeline"],
        "needs_evidence_retrieval": [],
    }
    assert result["recommended_action"] == "force_full_coverage_via_template"


def test_sufficiency_scoring_recommends_needs_evidence_retrieval_for_an_ineligible_role_gap():
    # q_next maps to role "outlook", not in EXPLAINER_ELIGIBLE_ROLES --
    # vimo-ai can't responsibly invent "what happens next" from nothing.
    result = _evaluate_sufficiency_scoring(
        _qa_blocks_with_missing(["q_why", "q_next"]), "thoi-su"
    )

    assert result["enrichment_plan"] == {
        "vimo_can_supplement": ["q_why"],
        "needs_evidence_retrieval": ["q_next"],
    }
    assert result["recommended_action"] == "needs_evidence_retrieval"


def test_sufficiency_scoring_forbids_explainer_supplementing_for_a_restricted_category():
    # Same gap (q_why, role-eligible) as the force_full_coverage test above,
    # but category=suc-khoe -- EXPLAINER_RESTRICTED_CATEGORIES must route
    # it to needs_evidence_retrieval instead, never explainer.
    result = _evaluate_sufficiency_scoring(_qa_blocks_with_missing(["q_why"]), "suc-khoe")

    assert result["enrichment_plan"] == {
        "vimo_can_supplement": [],
        "needs_evidence_retrieval": ["q_why"],
    }
    assert result["recommended_action"] == "needs_evidence_retrieval"


def test_sufficiency_scoring_flags_insufficient_story_driving_facts():
    blocks = _qa_blocks_with_missing(["q_what_happened", "q_why"])

    result = _evaluate_sufficiency_scoring(blocks, "thoi-su")

    assert result["story_driving_fact_count"] == 0
    assert result["recommended_action"] == "insufficient_story_driving_facts"


def test_narrative_template_marks_explainer_only_on_vimo_can_supplement_buckets():
    """End-to-end through build(): extended-news.yaml is qa_blocks:true with
    no content_sufficiency gate, so a thin single cluster still gets a
    narrative_template -- q_why/q_timeline/q_unresolved land on
    background/analysis (EXPLAINER_ELIGIBLE_ROLES) and are missing here, so
    they alone should carry instruction_type=explainer; q_responsibility/
    q_next (impact/outlook) stay the default even though also missing."""
    plan = ScriptPlanner().build(
        sheet(
            event={"title": "Sự kiện X", "started_at": "20/7", "category_id": "thoi-su"},
            confirmed_facts=[
                {
                    "fact_id": "f1",
                    "sentence": "Cơ quan A ghi nhận tuyến X hạn chế phương tiện.",
                    "citation_source_item_ids": ["i1"],
                },
            ],
        ),
        template_id="extended-news",
    )

    sections_by_id = {s["section_id"]: s for s in plan["narrative_template"]["sections"]}
    assert sections_by_id["q_why"]["instruction_type"] == "explainer"
    assert sections_by_id["q_timeline"]["instruction_type"] == "explainer"
    assert sections_by_id["q_unresolved"]["instruction_type"] == "explainer"
    assert "q_responsibility" not in sections_by_id  # unanswered and not explainable: dropped, no filler
    assert "q_next" not in sections_by_id
    assert "instruction_type" not in sections_by_id["q_what_happened"]


def test_recommended_seconds_budgets_headroom_for_each_explainer_section():
    """Same cluster, same raw narration words -- but extended-news (qa_blocks,
    so eligible for explainer) must come back with a strictly higher
    recommended_seconds than a plain qa_blocks-less template would compute
    from the identical sections, because 3 buckets here get tagged
    instruction_type=explainer (see EXPLAINER_ASSUMED_WORD_COUNT)."""
    data = sheet(
        event={"title": "Sự kiện X", "started_at": "20/7", "category_id": "thoi-su"},
        confirmed_facts=[
            {
                "fact_id": "f1",
                "sentence": "Cơ quan A ghi nhận tuyến X hạn chế phương tiện.",
                "citation_source_item_ids": ["i1"],
            },
        ],
    )
    plan = ScriptPlanner().build(data, template_id="extended-news")
    explainer_count = sum(
        1
        for s in plan["narrative_template"]["sections"]
        if s.get("instruction_type") == "explainer"
    )
    assert explainer_count > 0

    from pipeline.scripting.script_planner import (
        EXPLAINER_ASSUMED_WORD_COUNT,
        _narration_word_count,
    )
    from pipeline.scripting.duration_validator import ScriptDurationValidator
    from settings import Config

    raw_words = _narration_word_count(plan["sections"])
    words_per_second = ScriptDurationValidator().WORDS_PER_SECOND
    baseline_seconds = round(raw_words / words_per_second / Config.SCRIPT_DURATION_COMPRESSION_FACTOR)

    assert plan["duration"]["recommended_seconds"] > baseline_seconds
    assert raw_words + explainer_count * EXPLAINER_ASSUMED_WORD_COUNT > raw_words


def test_key_details_stays_empty_when_the_only_confirmed_fact_is_main_event():
    """A cluster with exactly one confirmed fact (which becomes main_event)
    must keep behaving as before this change -- its single-source facts stay
    in the weaker explanation role, not promoted into key_details."""
    data = sheet(
        single_source_facts=[
            {"fact_id": "f2", "sentence": "Tuyến này còn một số chi tiết phụ cần làm rõ thêm.", "citation_source_item_ids": ["i2"]},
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


def test_closing_is_never_excluded_regardless_of_length():
    """closing is appended straight from its own captured copy, not through
    any section that content selection or length can exclude it from --
    unlike every other section, closing's own item is never a candidate for
    exclusion ("cho phép kéo dài thời gian")."""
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
    # Each also repeats "va chạm" -- the main_event's anchor phrase -- so it's
    # relevant to it, not excluded before max_items truncation even applies.
    key_details_pool = [
        "Nhân chứng cho biết vụ va chạm xảy ra vào buổi tối.",
        "Cơ quan chức năng đã có mặt để ghi nhận vụ va chạm.",
        "Nhiều người dân xung quanh đã chứng kiến vụ va chạm.",
        "Camera an ninh gần đó đã ghi lại toàn bộ vụ va chạm.",
        "Lực lượng cứu hộ đã tiếp cận hiện trường vụ va chạm trong đêm.",
    ]
    data = sheet(
        confirmed_facts=[
            {"fact_id": "f1", "sentence": "Va chạm giao thông xảy ra tại ngã tư.", "citation_source_item_ids": ["i1"]}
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


def test_content_is_not_trimmed_to_fit_a_duration_budget():
    """Regression for cluster b6de79b4 (2026-09-16): raw fact sentences
    that are individually long (dense procedural-language articles) used
    to get trimmed away by a raw-word-count duration budget even though
    the downstream writer rewrites each into a short sentence per the
    section's own word-cap instruction -- raw length was never a good
    proxy for final narration length, and it collapsed real clusters down
    to just hook+main_event. Content selection (relevance scoring,
    max_items per section) is the only thing bounding what's included now;
    recommended_seconds is informational only."""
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

    assert len(sections_by_role["main_event"]["items"]) == 1
    assert len(sections_by_role["key_details"]["items"]) == 3
    assert len(sections_by_role["explanation"]["items"]) == 1
    assert not any(e["reason"] == "duration_budget_exceeded" for e in plan["excluded"])


def test_recommended_seconds_reflects_selected_word_count():
    plan = ScriptPlanner().build(sheet())
    total_words = sum(
        len(item["sentence_raw"].split())
        for section in plan["sections"]
        for item in section["items"]
        if section["section"] != "hook"
    )
    assert plan["duration"]["recommended_seconds"] == round(
        total_words / 4.8 / Config.SCRIPT_DURATION_COMPRESSION_FACTOR
    )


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

    # 150 wpm * 2.0 speaking_rate * 1.48 correction / 60 = 7.4 words/sec,
    # not the 4.8 default (see VIMO_SPEAKING_RATE_CORRECTION's own comment
    # for why vimo-ai's documented formula alone isn't trusted anymore).
    assert plan["duration"]["recommended_seconds"] == round(
        total_words / 7.4 / Config.SCRIPT_DURATION_COMPRESSION_FACTOR
    )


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

    assert plan["duration"]["recommended_seconds"] == round(
        total_words / 4.8 / Config.SCRIPT_DURATION_COMPRESSION_FACTOR
    )


def test_recommended_seconds_applies_script_duration_compression_factor(monkeypatch):
    """recommended_seconds must divide by Config.SCRIPT_DURATION_COMPRESSION_FACTOR,
    not just the raw word-count/wps formula -- it feeds both
    target_duration_seconds sent to vimo-ai and the auto-publish worker's
    AUTO_PUBLISH_MIN_SCRIPT_SECONDS floor."""
    monkeypatch.setattr(Config, "SCRIPT_DURATION_COMPRESSION_FACTOR", 2.0)
    plan = ScriptPlanner().build(sheet())
    total_words = sum(
        len(item["sentence_raw"].split())
        for section in plan["sections"]
        for item in section["items"]
        if section["section"] != "hook"
    )
    assert plan["duration"]["recommended_seconds"] == round(total_words / 4.8 / 2.0)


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


# ===================== Content-value eligibility gate =====================
# A fact being confirmed, recent, on-topic, or short must not automatically
# qualify it as main_event -- it must also clear a minimum content-value bar
# (a real decision/change/consequence, not a bare scheduling notice, a
# generic "still monitoring" line, or a sentence that only restates a date).
# See ScriptContextBuilder._has_content_value().


def test_status_insufficient_when_no_candidate_has_content_value():
    """All three candidates are hollow -- a scheduling notice, a generic
    monitoring statement, and a bare date restatement. Even though one of
    them necessarily scores "highest" relative to the others, none carries
    real content value, so the plan must come back INSUFFICIENT instead of
    forcing one of them into main_event."""
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "schedule",
                "sentence": "Cuộc họp sẽ diễn ra vào ngày mai.",
                "priority": {"score": 0.9},
                "citation_source_item_ids": ["i1", "i2"],
            },
        ],
        single_source_facts=[
            {
                "fact_id": "monitoring",
                "sentence": "Bộ cho biết đang tiếp tục theo dõi tình hình.",
                "priority": {"score": 0.8},
                "citation_source_item_ids": ["i3"],
            },
            {
                "fact_id": "bare_date",
                "sentence": "Sự kiện diễn ra vào ngày 5/9.",
                "priority": {"score": 0.7},
                "citation_source_item_ids": ["i4"],
            },
        ],
    )
    plan = ScriptPlanner().build(data)

    assert plan["status"] == "INSUFFICIENT"
    assert plan["sections"] == []
    excluded_ids = {e["fact_id"] for e in plan["excluded"] if e["reason"] == "low_content_value"}
    assert excluded_ids == {"schedule", "monitoring", "bare_date"}


def test_trivial_high_title_match_candidate_cannot_become_main_event():
    """A scheduling notice that echoes the cluster title almost word-for-word
    (and so would previously have won on title-overlap + corroboration
    alone) is still hollow -- it must not become main_event just because
    it's the only/highest-scoring candidate."""
    data = sheet(
        event={
            "title": "Hội nghị thượng đỉnh khí hậu tổ chức tại Hà Nội",
            "started_at": "10/10",
            "category_id": None,
        },
        confirmed_facts=[
            {
                "fact_id": "trivial",
                "sentence": "Hội nghị thượng đỉnh khí hậu sẽ diễn ra tại Hà Nội.",
                "priority": {"score": 0.9},
                "citation_source_item_ids": ["i1", "i2", "i3"],
            },
        ],
        single_source_facts=[],
    )
    plan = ScriptPlanner().build(data)

    assert plan["status"] == "INSUFFICIENT"
    assert not any(s["section"] == "main_event" for s in plan["sections"])


def test_meaningful_long_fact_beats_trivial_short_fact():
    """Length/brevity is a ranking signal only after content-value
    eligibility -- a materially important but longer fact must beat a
    short, hollow one, not lose to it for being quicker to read."""
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "trivial_short",
                "sentence": "Sự kiện sẽ tiếp tục được cập nhật.",
                "priority": {"score": 0.5},
                "citation_source_item_ids": ["i1"],
            },
            {
                "fact_id": "meaningful_long",
                "sentence": (
                    "Ủy ban điều tra kết luận sự cố khiến 12 người bị thương "
                    "và thiệt hại ước tính hơn 5 tỷ đồng."
                ),
                "priority": {"score": 0.5},
                "citation_source_item_ids": ["i2"],
            },
        ],
    )
    plan = ScriptPlanner().build(data)
    main = next(s for s in plan["sections"] if s["section"] == "main_event")["items"][0]

    assert main["fact_id"] == "meaningful_long"


def test_single_source_meaningful_fact_can_become_main_event():
    """No confirmed facts at all -- the only candidate is single-source, but
    it carries real content value, so it must still be selected as
    main_event with its certainty left untouched (single_source, not
    upgraded to corroborated)."""
    data = sheet(
        confirmed_facts=[],
        single_source_facts=[
            {
                "fact_id": "single_meaningful",
                "status": "single_source",
                "sentence": "Cơ quan chức năng quyết định thu hồi giấy phép của công ty X.",
                "priority": {"score": 0.6},
                "citation_source_item_ids": ["i1"],
            },
        ],
    )
    plan = ScriptPlanner().build(data)
    main = next(s for s in plan["sections"] if s["section"] == "main_event")["items"][0]

    assert main["fact_id"] == "single_meaningful"
    assert main["certainty"] == "single_source"


def test_corroborated_but_low_value_fact_is_still_rejected():
    """Corroboration is evidence quality, not content value -- a fact
    confirmed by several sources but carrying no real content must still
    fail the eligibility gate."""
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "corroborated_trivial",
                "sentence": "Buổi lễ dự kiến tổ chức vào tuần tới.",
                "priority": {"score": 0.85},
                "citation_source_item_ids": ["i1", "i2", "i3", "i4"],
            },
        ],
        single_source_facts=[],
    )
    plan = ScriptPlanner().build(data)

    assert plan["status"] == "INSUFFICIENT"
    assert not any(s["section"] == "main_event" for s in plan["sections"])


def test_multiple_meaningful_candidates_still_rank_by_existing_score():
    """With several genuinely content-worthy candidates, ranking among them
    still uses the existing signals (here: a CURRENT directive outranks a
    generic corroborated detail) -- the eligibility gate changes *which
    pool* gets ranked, not how ranking within that pool works."""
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
    main = next(s for s in plan["sections"] if s["section"] == "main_event")["items"][0]

    assert main["fact_id"] == "directive"


def test_supporting_facts_excluded_when_they_lack_content_value():
    """key_details/explanation must not simply absorb whatever survives
    filtering -- a candidate that fails the same content-value gate as
    main_event is excluded from supporting sections too, not used to pad
    them out."""
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "main",
                "sentence": "Ủy ban điều tra kết luận sự cố khiến 12 người bị thương.",
                "priority": {"score": 0.6},
                "citation_source_item_ids": ["i1"],
            },
            {
                "fact_id": "real_detail",
                "sentence": "Nhà chức trách phong tỏa khu vực để phục vụ điều tra.",
                "priority": {"score": 0.5},
                "citation_source_item_ids": ["i2"],
            },
            {
                "fact_id": "hollow_detail",
                "sentence": "Cơ quan chức năng đang tiếp tục theo dõi tình hình.",
                "priority": {"score": 0.5},
                "citation_source_item_ids": ["i3"],
            },
        ],
    )
    plan = ScriptPlanner().build(data)
    key_details = next(s for s in plan["sections"] if s["section"] == "key_details")
    key_detail_ids = {item["fact_id"] for item in key_details["items"]}

    assert key_detail_ids == {"real_detail"}
    assert "hollow_detail" not in key_detail_ids
    excluded_ids = {e["fact_id"] for e in plan["excluded"] if e["reason"] == "low_content_value"}
    assert "hollow_detail" in excluded_ids
