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
    # Content roles (problem/action/impact) hold every matching fact, not
    # just one -- here there's exactly one candidate for each, so each is a
    # single-item list.
    assert [item["fact_id"] for item in preview["roles"]["action"]] == ["action"]
    assert preview["roles"]["action"][0]["certainty"] == "corroborated"
    assert [item["fact_id"] for item in preview["roles"]["impact"]] == ["impact"]
    assert [item["fact_id"] for item in preview["roles"]["problem"]] == ["problem"]
    assert preview["roles"]["problem"][0]["certainty"] == "single_source"


def test_content_roles_keep_every_matching_fact_not_just_the_best_one():
    """A more engaging video benefits from every concrete action/consequence
    a cluster has, not just one representative example -- action/impact
    must hold all matching facts, ranked, not a single pick."""
    data = sheet(
        confirmed_facts=[
            {
                "fact_id": "action1",
                "sentence": "Cơ quan chức năng quyết định tạm giữ tài xế gây tai nạn.",
                "priority": {"score": 0.7},
                "citation_source_item_ids": ["i1"],
            },
            {
                "fact_id": "action2",
                "sentence": "Cảnh sát giao thông xử lý thêm hai phương tiện liên quan vụ tai nạn.",
                "priority": {"score": 0.6},
                "citation_source_item_ids": ["i2"],
            },
            {
                "fact_id": "impact1",
                "sentence": "Vụ tai nạn khiến 3 người bị thương nặng.",
                "priority": {"score": 0.65},
                "citation_source_item_ids": ["i3"],
            },
            {
                "fact_id": "impact2",
                "sentence": "Giao thông qua khu vực bị ảnh hưởng nghiêm trọng do vụ tai nạn.",
                "priority": {"score": 0.5},
                "citation_source_item_ids": ["i4"],
            },
        ],
    )
    preview = StoryStructureBuilder().build_preview(data)

    action_ids = [item["fact_id"] for item in preview["roles"]["action"]]
    impact_ids = [item["fact_id"] for item in preview["roles"]["impact"]]
    assert action_ids == ["action1", "action2"]  # ranked by priority.score, both kept
    assert impact_ids == ["impact1", "impact2"]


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


def test_duration_never_drops_facts_but_reports_exceeding_max():
    """Keeping every fact a coherent structure needs outranks hitting a
    duration target -- pushing total words well over short-news's ~30s
    budget must NOT remove anything from supporting_details. `excluded` is
    always empty; `duration.exceeds_max` is what signals the overage."""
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
    # Genuinely distinct sentences -- near-identical boilerplate differing
    # only by a number would get merged by FactRelevanceFilter's own dedup
    # (unrelated to this test) before ever reaching the catch-all role.
    extra_sentences = [
        "Camera an ninh trong khu công nghiệp ghi lại toàn bộ vụ vi phạm.",
        "Nhiều công nhân trong khu công nghiệp xác nhận đã chứng kiến vi phạm.",
        "Ban quản lý khu công nghiệp lập biên bản vi phạm ngay trong ngày.",
        "Đại diện sở xây dựng cũng có mặt tại khu công nghiệp để ghi nhận vi phạm.",
        # Two longer additions (2026-10-05 words/second recalibration, see
        # ScriptDurationValidator.WORDS_PER_SECOND) -- the original seven
        # sentences alone (~105 words) no longer clear short-news's 30s
        # budget at the new, faster fallback rate, so this test's premise
        # (total word count pushes well past the budget) needs more words,
        # not just the old sentence count, to still hold.
        "Người dân sống gần khu công nghiệp nhiều lần phản ánh tình trạng ô "
        "nhiễm không khí và tiếng ồn kéo dài suốt nhiều tháng qua nhưng "
        "chưa được xử lý dứt điểm.",
        "Chính quyền địa phương yêu cầu doanh nghiệp tạm dừng một phần hoạt "
        "động sản xuất để khắc phục hậu quả và hoàn thiện hồ sơ môi trường "
        "theo đúng quy định hiện hành.",
    ]
    for i, sentence in enumerate(extra_sentences):
        data["confirmed_facts"].append(
            {
                "fact_id": f"extra{i}",
                "sentence": sentence,
                "priority": {"score": 0.3},
                "citation_source_item_ids": [f"e{i}"],
            }
        )
    preview = StoryStructureBuilder().build_preview(data)

    supporting_ids = {
        item["fact_id"] for item in preview["roles"].get("supporting_details", [])
    }
    assert preview["excluded"] == []
    assert preview["roles"]["core_event"]["fact_id"] == "core"
    assert "support_low" in supporting_ids
    assert "support_high" in supporting_ids
    assert all(f"extra{i}" in supporting_ids for i in range(4))
    assert preview["duration"]["exceeds_max"] is True
    assert preview["duration"]["estimated_seconds"] > preview["duration"]["max_seconds"]
