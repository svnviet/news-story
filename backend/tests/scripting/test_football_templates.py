"""The football script templates (docs/football-news-script-format.md) load,
keep the 40-50s hard length contract, and survive the real planner."""

import pytest
from pipeline.scripting.script_planner import ScriptPlanner
from pipeline.scripting.script_template import ScriptTemplateLoader

FOOTBALL_TEMPLATES = ("football-match-45s", "football-transfer-45s", "football-staff-45s")
REQUIRED = ("hook", "main_event", "key_details")


def _sheet():
    return {
        "_id": "s1", "cluster_id": "fb-1", "revision": 1,
        # not "the-thao": the generic sports overlay must not override these templates
        "event": {"title": "Raya chấn thương", "started_at": "22/11", "category_id": "bong-da-quoc-te"},
        "confirmed_facts": [
            {"fact_id": "f1", "subject": "Raya", "predicate": "chấn thương",
             "sentence": "Thủ môn Raya của Arsenal vắng mặt trận gặp Dortmund vì chấn thương vai.",
             "citation_source_item_ids": ["i1", "i2"], "status": "confirmed"},
            {"fact_id": "f2", "subject": "Arteta", "predicate": "xác nhận",
             "sentence": "HLV Arteta cho biết Raya không cần phẫu thuật và có thể kịp trận gặp Man City.",
             "citation_source_item_ids": ["i1"], "status": "confirmed"},
        ],
        "single_source_facts": [], "conflicting_facts": [], "unknowns": [], "timeline": [],
        "source_summary": [{"source_item_id": "i1", "source_id": "guardian"}, {"source_item_id": "i2", "source_id": "espn"}],
    }


@pytest.mark.parametrize("template_id", FOOTBALL_TEMPLATES)
def test_template_keeps_the_hard_45_second_contract(template_id):
    template = ScriptTemplateLoader().load(template_id)
    assert template["template_id"] == template_id
    duration = template["duration"]
    assert (duration["min_seconds"], duration["max_seconds"], duration["enforce"]) == (40, 50, True)
    for section in REQUIRED:
        assert template["sections"][section]["required"] is True
        assert template["sections"][section]["instruction"].strip()


@pytest.mark.parametrize("template_id", FOOTBALL_TEMPLATES)
def test_the_planner_builds_a_plan_from_the_template(template_id):
    plan = ScriptPlanner().build(_sheet(), template_id=template_id)
    names = {s["section"] for s in plan["sections"]}
    assert {"hook", "main_event"} <= names


def test_football_instructions_are_not_overridden_by_the_generic_sports_overlay():
    sports = ScriptTemplateLoader().load("football-transfer-45s", "the-thao")
    football = ScriptTemplateLoader().load("football-transfer-45s", "bong-da-quoc-te")
    # the-thao would replace the hook instruction; the football category has no overlay
    assert sports["sections"]["hook"]["instruction"] != football["sections"]["hook"]["instruction"]
    assert "tin đồn" in football["sections"]["hook"]["instruction"]


def test_transfer_template_forbids_turning_a_rumour_into_fact():
    text = ScriptTemplateLoader().load("football-transfer-45s")["sections"]["main_event"]["instruction"]
    assert "tin đồn" in text and "không nâng" in text
