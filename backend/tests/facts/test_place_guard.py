import pytest
from pipeline.facts.fact_resolution_service import FactResolutionService, ResolvedFact
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.facts.place_guard import canonical_place, places_conflict, provinces_in
from pipeline.grouping.group_materializer import _dedupe_by_sentence
from pipeline.legal_case.fact_consolidator import consolidate
from pipeline.scripting.fact_relevance_filter import FactRelevanceFilter
from pipeline.scripting.script_planner import (
    _dedupe_across_sections,
    _dedupe_similar_text,
    _distinct_timeline,
)
from pipeline.video.fact_condenser import condense_facts

CA_MAU = "Công an tỉnh Cà Mau giữ vững an ninh trật tự, xây dựng lực lượng chính quy, tinh nhuệ, hiện đại."
HUNG_YEN = "Công an tỉnh Hưng Yên giữ vững an ninh trật tự, xây dựng lực lượng chính quy, tinh nhuệ, hiện đại."
NO_PLACE = "Công an tỉnh giữ vững an ninh trật tự, xây dựng lực lượng chính quy, tinh nhuệ, hiện đại."


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Công an TPHCM và Công an TP.HCM", {"TP.HCM"}),
        ("UBND Thành phố Hồ Chí Minh", {"TP.HCM"}),
        ("Chủ tịch Hồ Chí Minh đọc tuyên ngôn", set()),
        ("tỉnh Thanh Hoá", {"Thanh Hóa"}),
        ("hai bên giữ hòa bình", set()),
        ("vùng biển Thái Bình Dương", set()),
        ("tỉnh Thái Bình", {"Thái Bình"}),
        ("Thừa Thiên Huế", {"Huế"}),
        ("", set()),
    ],
)
def test_provinces_in(text, expected):
    assert provinces_in(text) == expected


def test_conflict_needs_places_on_both_sides_and_no_containment():
    assert places_conflict(CA_MAU, HUNG_YEN)
    assert not places_conflict(CA_MAU, NO_PLACE)
    assert not places_conflict("ở Hà Nội", "ở Hà Nội và Hải Phòng")
    assert places_conflict("Hà Nội, Hải Phòng", "Hà Nội, Huế")


def _resolved(local_id, sentence):
    return ResolvedFact(
        local_id=local_id, fact_key=local_id, subject="", predicate="",
        value=sentence, normalized_value="", sentence=sentence, source_item_ids=[local_id],
    )


def test_every_dedupe_step_keeps_both_provinces():
    groups = [[_resolved("a", CA_MAU)], [_resolved("b", HUNG_YEN)]]
    assert len(FactResolutionService._merge_paraphrased_groups(groups)) == 2

    rows = [{"sentence": CA_MAU}, {"sentence": HUNG_YEN}]
    assert len(_dedupe_by_sentence(rows, "sentence")) == 2
    assert len(FactRelevanceFilter()._dedupe_near_duplicates([(r, True) for r in rows])) == 2

    facts = [
        {"cluster_id": c, "fact_id": c, "sentence": s, "confirmed": True, "slots": []}
        for c, s in (("c1", CA_MAU), ("c2", HUNG_YEN))
    ]
    assert len(consolidate(facts)) == 2


def test_real_paraphrases_still_merge():
    groups = [[_resolved("a", CA_MAU)], [_resolved("b", NO_PLACE)]]
    assert len(FactResolutionService._merge_paraphrased_groups(groups)) == 1
    rows = [{"sentence": CA_MAU}, {"sentence": NO_PLACE}]
    assert len(_dedupe_by_sentence(rows, "sentence")) == 1


def test_a_placeless_member_does_not_bridge_two_provinces():
    groups = [[_resolved("n", NO_PLACE)], [_resolved("a", CA_MAU)], [_resolved("b", HUNG_YEN)]]
    merged = FactResolutionService._merge_paraphrased_groups(groups)
    for members in merged:
        assert not {"a", "b"} <= {m.local_id for m in members}


def test_timeline_milestone_is_not_glued_onto_another_province():
    def fact(fid, text):
        return {"fact_id": fid, "statement": text, "certainty": "confirmed", "source_ids": [fid]}

    facts = [
        fact("fact_001", CA_MAU),
        fact("timeline_01", "Công an tỉnh Hưng Yên giữ vững an ninh trật tự dịp lễ (ngày 2/9)"),
    ]
    out, merged_into = condense_facts(facts, None)
    assert [f["fact_id"] for f in out] == ["fact_001", "timeline_01"] and merged_into == {}


def test_tone_normalisation_leaves_other_words_alone():
    assert canonical_place("Liên đoàn Bóng đá TPHCM") == "Liên đoàn Bóng đá TP.HCM"
    assert canonical_place("chứng khoán, khoáng sản Thanh Hoá") == "chứng khoán, khoáng sản Thanh Hóa"


def test_timelines_keep_both_provinces():
    def fact(fid, sentence, day):
        return {"fact_id": fid, "sentence": sentence, "event_time": day, "normalized_value": ""}

    rows = FactSheetService._build_timeline(
        [fact("a", CA_MAU, "2026-12-01"), fact("b", HUNG_YEN, "2026-12-02")]
    )
    assert len(rows) == 2
    assert len(_distinct_timeline([{"description": CA_MAU}, {"description": HUNG_YEN}])) == 2
    items = [{"sentence_raw": CA_MAU}, {"sentence_raw": HUNG_YEN}]
    assert len(_dedupe_similar_text(items)) == 2
    first, second, dropped = _dedupe_across_sections(items[:1], items[1:])
    assert (len(first), len(second), dropped) == (1, 1, [])
