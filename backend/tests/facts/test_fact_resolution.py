from datetime import datetime, timezone

from pipeline.facts.fact_resolution_service import FactResolutionService
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.facts.llm_fact_grounder import GroundedFact


def _item(item_id, source_id, published_at):
    return {"_id": item_id, "source_id": source_id, "published_at": published_at}


def test_groups_weather_paraphrases_and_merges_source_evidence():
    published = datetime(2026, 8, 12, 23, tzinfo=timezone.utc)
    facts = [
        GroundedFact(
            local_id="f1",
            subject="",
            predicate="",
            value="Miền Bắc tiếp tục nắng nóng trong hôm nay (13/8).",
            normalized_value="",
            sentence="Miền Bắc tiếp tục nắng nóng trong hôm nay (13/8).",
            source_item_ids=["a"],
        ),
        GroundedFact(
            local_id="f2",
            subject="",
            predicate="",
            value="Dự báo ngày 13-8, Bắc Bộ tiếp tục có nắng nóng gay gắt.",
            normalized_value="",
            sentence="Dự báo ngày 13-8, Bắc Bộ tiếp tục có nắng nóng gay gắt.",
            source_item_ids=["b"],
        ),
    ]

    resolved = FactResolutionService().resolve(
        facts,
        items_by_id={
            "a": _item("a", "one", published),
            "b": _item("b", "two", published),
        },
        cluster={
            "canonical_title": "Nắng nóng tiếp tục bao trùm miền Bắc",
            "first_published_at": published,
        },
    )

    assert len(resolved) == 1
    assert resolved[0].source_item_ids == ["a", "b"]
    assert resolved[0].event_time == "2026-08-13"
    assert resolved[0].temporal_status == "FUTURE_UNCERTAIN"
    assert resolved[0].priority_level == "primary"
    assert "corroborated_sources" in resolved[0].priority_reasons


def test_crawled_weather_cluster_filters_question_resolves_time_and_ranks_changes():
    published = datetime(2026, 8, 12, 23, tzinfo=timezone.utc)
    cluster = {
        "cluster_id": "7a8a7449-e8a5-4409-9b03-0bd411a2e30c",
        "canonical_title": "Nắng nóng tiếp tục bao trùm miền Bắc đến cuối tuần",
        "category_id": "thoi-su",
        "first_published_at": published,
        "last_activity_at": published,
    }
    items = [
        {
            **_item("tienphong", "tienphong", published),
            "title_raw": "Miền Bắc nắng nóng đến ngày nào?",
            "summary_raw": (
                "Hôm nay (13/8), miền Bắc tiếp tục có nắng nóng gay gắt trên diện rộng. "
                "Nhận định mới nhất cho thấy, đợt nắng nóng sẽ kéo dài đến hết ngày 14/8."
            ),
            "snapshot_text": "",
        },
        {
            **_item("dantri", "dantri", published),
            "title_raw": "Nắng nóng tiếp tục bao trùm miền Bắc đến cuối tuần",
            "summary_raw": (
                "Hà Nội và nhiều tỉnh miền Bắc tiếp tục có nơi trên 37 độ C trong ngày 13/8. "
                "Từ 15/8, nắng nóng diện rộng được dự báo kết thúc."
            ),
            "snapshot_text": "",
        },
        {
            **_item("tuoitre", "tuoitre", published),
            "title_raw": "Thời tiết hôm nay 13-8: Cả nước nắng nóng, chiều mưa dông",
            "summary_raw": "Hôm nay 13-8, miền Bắc tiếp tục nắng nóng, chiều tối có mưa dông.",
            "snapshot_text": "",
        },
    ]

    sheet = FactSheetService().generate(cluster, items)
    facts = sheet["confirmed_facts"] + sheet["single_source_facts"]

    assert all(not fact["sentence"].endswith("?") for fact in facts)
    assert any(fact["event_time"] == "2026-08-15" for fact in facts)
    assert any(
        fact["independent_source_count"] >= 2 for fact in sheet["confirmed_facts"]
    )
    assert facts[0]["priority"]["score"] >= facts[-1]["priority"]["score"]
    assert sheet["timeline"]
    assert sheet["resolution_version"] == "fact-resolution-v2"


def test_photo_caption_is_not_a_fact_or_timeline_milestone():
    published = datetime(2026, 8, 17, 14, tzinfo=timezone.utc)
    sentence = "Lực lượng cứu hộ giải cứu người dân sau trận lũ quét hôm 17-7 - Ảnh: Công an Lai Châu"
    resolved = FactResolutionService().resolve(
        [
            GroundedFact(
                local_id="caption",
                subject="",
                predicate="",
                value=sentence,
                normalized_value="17-7",
                sentence=sentence,
                source_item_ids=["a"],
            )
        ],
        items_by_id={"a": _item("a", "tuoitre", published)},
        cluster={
            "canonical_title": "Thủ tướng yêu cầu ứng phó lũ quét",
            "first_published_at": published,
        },
    )

    assert resolved == []


def test_fuzzy_merges_non_weather_paraphrases_from_different_publishers():
    """_semantic_signature() only recognizes weather/region patterns, so most
    cross-publisher paraphrases never share a fact_key and used to stay two
    separate single_source facts even when they're clearly the same claim
    worded differently. _merge_paraphrased_groups() should catch this pair
    via Jaccard token overlap (same 0.65 threshold as _build_timeline)."""
    published = datetime(2026, 8, 12, 23, tzinfo=timezone.utc)
    facts = [
        GroundedFact(
            local_id="f1",
            subject="",
            predicate="",
            value="Ngân hàng Nhà nước giữ nguyên lãi suất điều hành trong tháng 9.",
            normalized_value="",
            sentence="Ngân hàng Nhà nước giữ nguyên lãi suất điều hành trong tháng 9.",
            source_item_ids=["a"],
        ),
        GroundedFact(
            local_id="f2",
            subject="",
            predicate="",
            value="Ngân hàng Nhà nước quyết định giữ nguyên lãi suất điều hành tháng 9.",
            normalized_value="",
            sentence="Ngân hàng Nhà nước quyết định giữ nguyên lãi suất điều hành tháng 9.",
            source_item_ids=["b"],
        ),
    ]

    resolved = FactResolutionService().resolve(
        facts,
        items_by_id={
            "a": _item("a", "one", published),
            "b": _item("b", "two", published),
        },
        cluster={
            "canonical_title": "Ngân hàng Nhà nước điều hành lãi suất",
            "first_published_at": published,
        },
    )

    assert len(resolved) == 1
    assert resolved[0].source_item_ids == ["a", "b"]
    # The exact wording of whichever member is kept must remain verbatim --
    # merging must never fabricate or blend text.
    assert resolved[0].sentence in (facts[0].sentence, facts[1].sentence)


def test_fuzzy_merge_never_collapses_genuinely_different_facts():
    published = datetime(2026, 8, 12, 23, tzinfo=timezone.utc)
    facts = [
        GroundedFact(
            local_id="f1",
            subject="",
            predicate="",
            value="Chính phủ đề xuất tăng lương tối thiểu vùng từ ngày 1/7.",
            normalized_value="",
            sentence="Chính phủ đề xuất tăng lương tối thiểu vùng từ ngày 1/7.",
            source_item_ids=["a"],
        ),
        GroundedFact(
            local_id="f2",
            subject="",
            predicate="",
            value="Bộ Tài chính đề xuất giảm thuế thu nhập doanh nghiệp.",
            normalized_value="",
            sentence="Bộ Tài chính đề xuất giảm thuế thu nhập doanh nghiệp.",
            source_item_ids=["b"],
        ),
    ]

    resolved = FactResolutionService().resolve(
        facts,
        items_by_id={
            "a": _item("a", "one", published),
            "b": _item("b", "two", published),
        },
        cluster={
            "canonical_title": "Chính sách tài khoá và tiền lương",
            "first_published_at": published,
        },
    )

    assert len(resolved) == 2
    assert {fact.source_item_ids[0] for fact in resolved} == {"a", "b"}


def test_timeline_collapses_same_forecast_expressed_with_two_date_endpoints():
    facts = [
        {
            "fact_id": "start",
            "sentence": "Từ đêm 17/8 đến ngày 21/8, Bắc Bộ có thể mưa lớn 150-300mm.",
            "normalized_value": "17/8|21/8",
            "event_time": "2026-08-17",
            "independent_source_count": 2,
            "priority": {"score": 0.7},
        },
        {
            "fact_id": "end",
            "sentence": "Từ đêm ngày 17 đến hết 21/8, khu vực Bắc Bộ có thể mưa lớn 150-300mm.",
            "normalized_value": "21/8",
            "event_time": "2026-08-21",
            "independent_source_count": 3,
            "priority": {"score": 0.75},
        },
    ]

    timeline = FactSheetService._build_timeline(facts)
    assert [entry["fact_id"] for entry in timeline] == ["start"]
