from pipeline.scripting.script_planner import ScriptPlanner
from pipeline.scripting.script_template import ScriptTemplateLoader


def _fact(index):
    # distinct words per fact, so the near-duplicate filter has nothing to merge
    words = " ".join(f"tu{index}x{n}" for n in range(8))
    return {
        "fact_id": f"f{index}",
        "sentence": f"Hồ sơ ghi nhận {words}.",
        "source_ids": ["a"],
        "priority": {"level": "supporting"},
    }


def test_a_template_without_duration_passes_every_fact_and_no_length(tmp_path):
    sections = "".join(f"  {role}: {{instruction: x}}\n" for role in ("hook", "main_event", "key_details", "explanation"))
    (tmp_path / "open.yaml").write_text(f"unbounded_facts: true\nsections:\n{sections}", encoding="utf-8")
    facts = [_fact(index) for index in range(40)]
    sheet = {"_id": "s", "cluster_id": "c", "revision": 1, "event": {"title": "Vụ án hóa đơn khống"},
             "confirmed_facts": facts[:1], "single_source_facts": facts[1:], "conflicts": []}

    plan = ScriptPlanner(loader=ScriptTemplateLoader(tmp_path)).build(sheet, "open")

    used = {item.get("fact_id") for section in plan["sections"] for item in section["items"]}
    assert {fact["fact_id"] for fact in facts} <= used
    assert plan["duration"]["open"] is True
    assert plan["duration"]["preferred_seconds"] is None
