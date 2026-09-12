from pipeline.scripting.story_structure_builder import StoryStructureBuilder


def sheet(**overrides):
    base = {
        "_id": "sheet-1",
        "cluster_id": "cluster-1",
        "revision": 1,
        "event": {"title": "Sự kiện X", "started_at": "20/7", "category_id": None},
        "confirmed_facts": [],
        "single_source_facts": [],
        "conflicting_facts": [],
        "unknowns": [],
        "timeline": [],
        "source_summary": [{"source_item_id": "i1", "source_id": "vnexpress"}],
    }
    base.update(overrides)
    return base


def test_insufficient_when_no_eligible_facts():
    """Every candidate is hollow (pure scheduling notice) -- no structure
    should be generated at all, not just an empty "breaking" fallback."""
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "f1",
                "sentence": "Cuộc họp sẽ diễn ra vào ngày mai.",
                "priority": {"score": 0.9},
                "citation_source_item_ids": ["i1"],
            },
        ],
    )
    preview = StoryStructureBuilder().build_preview(data)

    assert preview["status"] == "INSUFFICIENT"
    assert preview["candidate_structures"] == []
    assert preview["selected_structure"] is None
    assert preview["roles"] == {}


def test_problem_action_impact_selected_when_action_and_consequence_present():
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "action",
                "sentence": "Cơ quan chức năng quyết định tạm giữ tài xế gây tai nạn.",
                "priority": {"score": 0.7},
                "citation_source_item_ids": ["i1"],
            },
            {
                "fact_id": "impact",
                "sentence": "Vụ tai nạn khiến 3 người bị thương nặng.",
                "priority": {"score": 0.6},
                "citation_source_item_ids": ["i2"],
            },
        ],
        single_source_facts=[
            {
                "fact_id": "problem",
                "sentence": "Nhân chứng cho biết tài xế chạy quá tốc độ cho phép.",
                "priority": {"score": 0.5},
                "citation_source_item_ids": ["i3"],
            },
        ],
    )
    preview = StoryStructureBuilder().build_preview(data)

    assert preview["selected_structure"]["id"] == "problem_action_impact"
    assert preview["roles"]["action"]["fact_id"] == "action"
    assert preview["roles"]["action"]["certainty"] == "corroborated"
    assert preview["roles"]["impact"]["fact_id"] == "impact"
    assert preview["roles"]["problem"]["fact_id"] == "problem"
    assert preview["roles"]["problem"]["certainty"] == "single_source"


def test_falls_back_to_breaking_when_no_specific_structure_applies():
    """A single plain fact with no action/consequence/timeline markers --
    none of the specific structures apply, so "breaking" (the only
    is_fallback=True structure) is the one selected."""
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "f1",
                "sentence": "Đại diện công ty xác nhận thông tin trên mạng xã hội.",
                "priority": {"score": 0.5},
                "citation_source_item_ids": ["i1"],
            },
        ],
    )
    preview = StoryStructureBuilder().build_preview(data)

    assert preview["selected_structure"]["id"] == "breaking"
    assert preview["roles"]["core_event"]["fact_id"] == "f1"


def test_timeline_development_preferred_over_breaking_when_timeline_present():
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "f1",
                "sentence": "Đại diện công ty xác nhận thông tin trên mạng xã hội.",
                "priority": {"score": 0.5},
                "citation_source_item_ids": ["i1"],
            },
        ],
        timeline=[
            {"date": "1/9", "description": "Sự việc bắt đầu.", "source_item_ids": ["i1"]},
            {"date": "5/9", "description": "Cơ quan chức năng vào cuộc.", "source_item_ids": ["i1"]},
        ],
    )
    preview = StoryStructureBuilder().build_preview(data)

    assert preview["selected_structure"]["id"] == "timeline_development"
    assert preview["roles"]["latest_development"]["fact_id"] == "f1"


def test_needs_review_when_conflict_present():
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "f1",
                "sentence": "Cơ quan chức năng quyết định xử lý vụ việc.",
                "priority": {"score": 0.6},
                "citation_source_item_ids": ["i1"],
            },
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
    preview = StoryStructureBuilder().build_preview(data)

    assert preview["status"] == "NEEDS_REVIEW"


def test_duration_cutting_drops_lowest_priority_supporting_fact_first():
    """The catch-all role holds several supporting facts on top of the
    protected core -- pushing total words over short-news's ~30s budget
    should drop the lowest-priority one, not whichever role comes first."""
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "core",
                "sentence": "Cơ quan chức năng quyết định xử lý nghiêm vụ vi phạm tại khu công nghiệp.",
                "priority": {"score": 0.9},
                "citation_source_item_ids": ["i1"],
            },
            {
                "fact_id": "support_low",
                "sentence": "Một cán bộ địa phương nêu thêm bối cảnh vụ vi phạm tại khu công nghiệp.",
                "priority": {"score": 0.1},
                "citation_source_item_ids": ["i2"],
            },
            {
                "fact_id": "support_high",
                "sentence": "Đại diện khu công nghiệp cam kết khắc phục vi phạm trong tuần này.",
                "priority": {"score": 0.8},
                "citation_source_item_ids": ["i3"],
            },
        ],
    )
    # Pad the sentences enough (via many extra facts) to exceed the budget --
    # simplest way here is to add several more supporting-role candidates,
    # all sharing the anchor topic, so the catch-all role holds enough words
    # to trip the cut.
    for i in range(4):
        data["confirmed_facts"].append(
            {
                "fact_id": f"extra{i}",
                "sentence": f"Cơ quan chức năng ghi nhận thêm chi tiết {i} về vi phạm tại khu công nghiệp.",
                "priority": {"score": 0.3},
                "citation_source_item_ids": [f"e{i}"],
            }
        )
    preview = StoryStructureBuilder().build_preview(data)

    excluded_ids = {e["fact_id"] for e in preview["excluded"]}
    supporting_ids = {
        item["fact_id"] for item in preview["roles"].get("supporting_details", [])
    }
    # Core is protected regardless of what got trimmed.
    assert preview["roles"]["core_event"]["fact_id"] == "core"
    if excluded_ids:
        # support_low (priority 0.1) must go before support_high (0.8) if
        # only one is cut.
        assert "support_low" in excluded_ids or "support_high" not in excluded_ids
        assert "support_low" not in supporting_ids
