from datetime import datetime, timezone

from pipeline.scripting.duration_validator import ScriptDurationValidator
from pipeline.scripting.originality_validator import OriginalityValidator
from pipeline.scripting.script_renderer import ScriptRenderer
from pipeline.scripting.script_service import ScriptService
from pipeline.scripting.script_template import ScriptTemplateLoader
from pipeline.scripting.vietnamese_time_formatter import VietnameseTimeFormatter
from pipeline.scripting.vietnamese_speech_formatter import VietnameseSpeechFormatter


def sheet():
    return {
        "event": {"title": "Sự kiện X", "started_at": "20/7"},
        "confirmed_facts": [{"fact_id": "f1", "sentence": "tuyến X hạn chế phương tiện.", "citation_source_item_ids": ["i1"]}],
        "single_source_facts": [],
        "conflicting_facts": [],
        "unknowns": [],
        "timeline": [],
        "source_summary": [{"source_item_id": "i1", "source_id": "vnexpress"}],
    }


def test_renderer_keeps_citation_mapping():
    content, citations = ScriptRenderer(ScriptTemplateLoader()).render(sheet())
    assert "Tuyến X" in content["full_script"]
    # A single confirmed fact becomes main_event (the most-corroborated fact),
    # not a "confirmed_information" list -- that section shape no longer
    # exists (short-news-v1 removed).
    assert citations == [{"script_segment": "main_event_1", "fact_id": "f1", "source_item_ids": ["i1"]}]


def test_hook_is_the_bare_event_title_with_no_source_count_framing():
    """short-news no longer opens with "N nguồn đang đưa tin" -- that framing
    has no narrative value (see script_renderer.py's design note). There is
    also no dedicated `context` section for event_time -- known gap, not
    covered by this template yet."""
    data = sheet()
    data["event"]["started_at"] = datetime(2026, 7, 20, 2, 37, 28, tzinfo=timezone.utc)
    data["source_summary"].append({"source_item_id": "i2", "source_id": "dantri"})
    content, _ = ScriptRenderer(ScriptTemplateLoader()).render(data)
    assert content["hook"] == "Sự kiện X."
    assert "2026-07-20" not in content["full_script"]


def test_no_meaningful_facts_returns_insufficient_data():
    data = sheet()
    data.update(cluster_id="c1", revision=1, confirmed_facts=[], single_source_facts=[])
    project = ScriptService().generate(data, [])
    assert project["status"] == "insufficient_data"
    assert project["content"]["full_script"] == ""
    assert project["validation"]["target_duration_seconds"] == 60
    assert not project["validation"]["duration_passed"]


def test_duration_validator_accepts_sixty_second_word_budget():
    validator = ScriptDurationValidator()
    result = validator.validate(" ".join(["tin"] * 132))
    assert result["word_count"] == 132
    assert result["estimated_duration_seconds"] == 60.0
    assert result["duration_passed"]


def test_short_script_requires_rewrite_instead_of_padding():
    data = sheet()
    data.update(cluster_id="c1", revision=1)
    project = ScriptService().generate(data, [])
    assert project["status"] == "needs_rewrite"
    assert project["validation"]["estimated_duration_seconds"] < 50
    assert not project["validation"]["duration_passed"]


def test_renderer_trims_extra_facts_to_seventy_second_limit():
    data = sheet()
    data["confirmed_facts"] = [
        {
            "fact_id": f"f{index}",
            "sentence": "đây là dữ kiện đã được các nguồn độc lập cùng xác nhận trong sự kiện.",
            "citation_source_item_ids": [f"i{index}"],
        }
        for index in range(1, 7)
    ]
    data["source_summary"] = [{"source_item_id": f"i{index}", "source_id": f"source-{index}"} for index in range(1, 7)]
    content, citations = ScriptRenderer(ScriptTemplateLoader()).render(data)
    result = ScriptDurationValidator().validate(content["full_script"])
    assert result["estimated_duration_seconds"] <= 70
    assert len(citations) == len(content["main_event"]) + len(content["key_details"])


def test_vietnamese_time_periods():
    formatter = VietnameseTimeFormatter()
    assert formatter.format(datetime(2026, 7, 19, 18, 0, tzinfo=timezone.utc)) == "rạng sáng 20/7"


def test_originality_rejects_copied_sentence_but_not_names_and_numbers_alone():
    validator = OriginalityValidator()
    source = [
        {
            "_id": "i1",
            "title_raw": "Hà Nội tạm đóng tuyến đường X từ ngày 20/7 để phục vụ thi công trong ba ngày liên tiếp",
            "summary_raw": "",
        }
    ]
    assert not validator.validate(source[0]["title_raw"], source)["passed"]
    assert validator.validate("Hà Nội ghi nhận cập nhật vào 20/7.", source)["passed"]


def test_script_project_keeps_relevant_detail_context_with_citations():
    data = sheet()
    data.update(cluster_id="c1", revision=1)
    data["event"]["title"] = "Tuyến X hạn chế phương tiện"
    source_items = [
        {
            "_id": "i1",
            "source_id": "vnexpress",
            "canonical_url": "https://example.test/i1",
            "title_raw": "Tuyến X hạn chế phương tiện",
            "summary_raw": "",
            "snapshot_text": (
                "Tuyến X sẽ hạn chế phương tiện trong ba ngày để phục vụ thi công. "
                "Một nội dung quảng bá không liên quan đến sự kiện."
            ),
        }
    ]

    project = ScriptService().generate(data, source_items)

    context = project["generation_context"]
    assert context["detail_source_count"] == 1
    detail = next(passage for passage in context["source_passages"] if passage["field"] == "detail")
    assert detail["source_item_id"] == "i1"
    assert detail["canonical_url"] == "https://example.test/i1"
    assert "ba ngày" in detail["text"]
    assert all("quảng bá" not in passage["text"] for passage in context["source_passages"])


def test_fact_narration_always_prefers_the_llm_produced_sentence():
    """No more per-predicate regex rewriting (script_renderer.py::_fact_narration
    used to hardcode ~8 predicates overfit to specific past stories, e.g. "cho
    biết" was rewritten only for one particular fire-response article and would
    misfire on any other "cho biết" fact sharing that predicate word). `sentence`
    -- already a clean rendering from facts/llm_fact_extractor.py -- now always
    wins, regardless of predicate."""
    narration = ScriptRenderer._fact_narration(
        {
            "subject": "Thượng tá Lê Thanh Bình",
            "predicate": "cho biết",
            "value": "đơn vị đã huy động khoảng 200 lượt cán bộ chiến sĩ cùng nhiều xe chữa cháy chuyên dụng dập lửa",
            "sentence": "Thượng tá Lê Thanh Bình cho biết đơn vị đã huy động khoảng 200 lượt cán bộ chiến sĩ dập lửa.",
        }
    )

    assert narration == "Thượng tá Lê Thanh Bình cho biết đơn vị đã huy động khoảng 200 lượt cán bộ chiến sĩ dập lửa."


def test_fact_narration_falls_back_to_reconstruction_when_sentence_missing():
    narration = ScriptRenderer._fact_narration(
        {
            "subject": "Thượng tá Lê Thanh Bình",
            "predicate": "cho biết",
            "value": "đơn vị đã huy động khoảng 200 lượt cán bộ chiến sĩ cùng nhiều xe chữa cháy chuyên dụng dập lửa",
        }
    )

    assert "200 lượt cán bộ" in narration
    assert "Thượng tá Lê Thanh Bình" in narration


def test_speech_formatter_expands_common_vietnamese_abbreviations_and_symbols():
    spoken = VietnameseSpeechFormatter.format("UBND TP.HCM cho biết tỷ lệ đạt 75%; quãng đường dài 5 km.")

    assert spoken == ("Ủy ban nhân dân Thành phố Hồ Chí Minh cho biết tỷ lệ đạt 75 phần trăm, " "quãng đường dài 5 ki-lô-mét.")


def test_renderer_uses_event_as_hook_and_varies_fact_transitions():
    data = sheet()
    data["confirmed_facts"] *= 2
    data["confirmed_facts"][1] = {**data["confirmed_facts"][1], "fact_id": "f2", "sentence": "điểm Y tạm dừng lưu thông."}

    content, _ = ScriptRenderer(ScriptTemplateLoader()).render(data)

    assert content["hook"] == "Sự kiện X."
    # First confirmed fact -> main_event (no connector phrase, template is
    # bare "{fact_narration}"); the rest -> key_details, which does vary
    # connector phrasing.
    assert content["main_event"][0] == "Tuyến X hạn chế phương tiện."
    assert content["key_details"][0].startswith("Đáng chú ý")
