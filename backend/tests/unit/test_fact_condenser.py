from pipeline.video.fact_condenser import condense_facts, remap_narrative_template


def _fact(fact_id, statement, source_ids=("s1",), certainty="confirmed"):
    return {
        "fact_id": fact_id,
        "statement": statement,
        "source_ids": list(source_ids),
        "certainty": certainty,
    }


def test_timeline_duplicate_is_dropped_and_date_moves_to_base_fact():
    facts = [
        _fact("fact_001", "Thông tư có hiệu lực từ ngày 1.11.2026."),
        _fact(
            "timeline_01",
            "Thông tư có hiệu lực từ ngày 1.11.2026. (ngày 1.11.2026)",
            ("s2",),
            "probable",
        ),
    ]

    result, merged = condense_facts(facts)

    assert [f["fact_id"] for f in result] == ["fact_001"]
    assert merged == {"timeline_01": "fact_001"}
    assert result[0]["statement"] == "Thông tư có hiệu lực từ ngày 1.11.2026."
    assert result[0]["source_ids"] == ["s1", "s2"]
    assert result[0]["certainty"] == "probable"


def test_related_timeline_milestone_folds_into_most_related_fact():
    facts = [
        _fact("fact_001", "Đã tìm thấy 891 bộ hài cốt liệt sĩ tại Công viên Lê Thị Riêng."),
        _fact("fact_002", "Giá vàng hôm nay tăng mạnh."),
        _fact("timeline_01", "Lễ viếng 731 bộ hài cốt liệt sĩ (ngày 14.10)"),
    ]

    result, merged = condense_facts(facts)

    assert [f["fact_id"] for f in result] == ["fact_001", "fact_002"]
    assert merged == {"timeline_01": "fact_001"}
    assert "891 bộ" in result[0]["statement"]
    assert result[0]["statement"].endswith("Lễ viếng 731 bộ hài cốt liệt sĩ (ngày 14.10).")


def test_unrelated_timeline_fact_is_left_alone():
    facts = [
        _fact("fact_001", "Giá vàng hôm nay tăng mạnh."),
        _fact("timeline_01", "Bão số 5 đổ bộ miền Trung (ngày 3.11)"),
    ]

    result, merged = condense_facts(facts)

    assert [f["fact_id"] for f in result] == ["fact_001", "timeline_01"]
    assert merged == {}


def test_metric_grouper_keeps_newest_and_ignores_invalid_groups():
    facts = [
        _fact("fact_001", "Có 891 bộ hài cốt tính đến 2/11."),
        _fact("fact_002", "Đợt 1 có 731 bộ hài cốt."),
        _fact("fact_003", "Có 335 bộ có di vật."),
    ]

    def grouper(_facts):
        return [
            {"keep": "fact_001", "absorb": ["fact_002"], "as_of": "2/11"},
            {"keep": "fact_003", "absorb": ["fact_999"]},  # unknown id: rejected
            {"keep": "fact_003", "absorb": ["fact_001"]},  # reuses fact_001: rejected
        ]

    result, merged = condense_facts(facts, grouper)

    assert [f["fact_id"] for f in result] == ["fact_001", "fact_003"]
    assert merged == {"fact_002": "fact_001"}
    assert "891" in result[0]["statement"]


def test_narrative_template_is_remapped_and_empty_sections_dropped():
    template = {
        "template_id": "t",
        "sections": [
            {"section_id": "a", "role": "main_event", "fact_ids": ["fact_001"]},
            {"section_id": "b", "role": "background", "fact_ids": ["timeline_01"]},
            {"section_id": "c", "role": "impact", "fact_ids": ["fact_009"]},
        ],
    }

    result = remap_narrative_template(
        template, {"timeline_01": "fact_001"}, {"fact_001"}
    )

    assert [s["section_id"] for s in result["sections"]] == ["a", "b"]
    assert result["sections"][1]["fact_ids"] == ["fact_001"]


def test_cumulative_total_absorbs_its_parts():
    facts = [
        _fact("fact_001", "Đã tìm thấy 891 bộ hài cốt liệt sĩ (23/6–2/11)."),
        _fact("fact_002", "Đợt 1 có 731 bộ, lễ viếng ngày 14.10."),
        _fact("fact_003", "Đợt 2 có 160 bộ (15/10–2/11)."),
        _fact("fact_004", "Có 335 bộ có di vật."),
    ]

    result, merged = condense_facts(facts)

    assert [f["fact_id"] for f in result] == ["fact_001", "fact_004"]
    assert merged == {"fact_002": "fact_001", "fact_003": "fact_001"}
    assert "891" in result[0]["statement"]


def test_same_metric_at_two_dates_keeps_the_later_one():
    facts = [
        _fact("fact_001", "Bão làm 1.200 nhà bị ảnh hưởng tính đến ngày 2/11."),
        _fact("fact_002", "Bão làm 800 nhà bị ảnh hưởng tính đến ngày 1/11."),
    ]

    result, merged = condense_facts(facts)

    assert [f["fact_id"] for f in result] == ["fact_001"]
    assert merged == {"fact_002": "fact_001"}


def test_different_items_with_same_unit_are_not_merged():
    facts = [
        _fact("fact_001", "Tỷ lệ học sinh đạt chuẩn là 80% theo số liệu ngày 2/11."),
        _fact("fact_002", "Tỷ lệ trường có thư viện là 45% theo số liệu ngày 1/11."),
    ]

    result, merged = condense_facts(facts)

    assert len(result) == 2 and merged == {}


def test_change_wording_blocks_merge():
    facts = [
        _fact("fact_001", "Bão làm 1.200 nhà bị ảnh hưởng tính đến ngày 2/11."),
        _fact("fact_002", "Bão làm 800 nhà bị ảnh hưởng, tăng so với ngày 1/11."),
    ]

    result, merged = condense_facts(facts)

    assert len(result) == 2 and merged == {}
