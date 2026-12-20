import pytest

from pipeline.scripting.script_planner import ScriptPlanner


def _sheet(count):
    facts = [
        {
            "fact_id": f"f{i}",
            "sentence": f"Bị can số {i} bị khởi tố về tội vi phạm quy định điều {i} bộ luật hình sự.",
            "subject": "",
            "predicate": "",
            "confidence": 0.9,
            "priority": {"level": "core"},
            "citation_source_item_ids": ["s1", "s2"],
            "independent_source_count": 2,
        }
        for i in range(count)
    ]
    facts.append(
        {
            "fact_id": "off",
            "sentence": "Phim có hai mươi bốn phân đoạn mang màu sắc bạo lực rất nặng nề.",
            "subject": "",
            "predicate": "",
            "confidence": 0.9,
            "priority": {"level": "core"},
            "citation_source_item_ids": ["s1", "s2"],
            "independent_source_count": 2,
        }
    )
    return {
        "cluster_id": "c1",
        "event": {"title": "Vụ án", "category_id": "phap-luat", "started_at": None},
        "source_summary": [
            {"source_item_id": "s1", "source_id": "a"},
            {"source_item_id": "s2", "source_id": "b"},
        ],
        "confirmed_facts": facts,
        "single_source_facts": [],
        "conflicting_facts": [],
        "unknowns": [],
        "timeline": [],
    }


def _excluded(plan):
    return {e["reason"] for e in plan.get("excluded", [])}


@pytest.mark.parametrize("template_id", ["legal-long", "policy-long"])
def test_case_templates_keep_every_fact(template_id):
    plan = ScriptPlanner().build(_sheet(80), template_id=template_id)
    assert "max_items_exceeded" not in _excluded(plan)
    assert "not_relevant_to_main_event" not in _excluded(plan)


def test_extended_news_still_drops_off_topic_fact():
    plan = ScriptPlanner().build(_sheet(80), template_id="extended-news")
    assert "not_relevant_to_main_event" in _excluded(plan)
