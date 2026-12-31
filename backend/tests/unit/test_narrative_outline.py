from clients.dto.vimo import StoryPlan
from pipeline.scripting.script_template import ScriptTemplateLoader
from pipeline.video import story_plan as builder
from pipeline.video.narrative_outline import build_outline, drop_repeats
from services.outline_feedback_service import OutlineFeedbackService

OUTLINE = ScriptTemplateLoader().load("legal-explainer-10m")["narrative_outline"]


def fact(fact_id, fact_type, statement):
    return {"fact_id": fact_id, "fact_type": fact_type, "statement": statement, "certainty": "confirmed"}


FACTS = [
    fact("a", "main_event", "Công an khởi tố 6 bị can trong đường dây mua bán hóa đơn."),
    fact("b", "key_detail", "Một bị can bị tạm giam để điều tra."),
    fact("c", "key_detail", "MC Quyền Linh khẳng định không liên quan đến công ty."),
    fact("d", "timeline", "Năm 2024 công ty được thành lập tại TP.HCM."),
]


def test_facts_go_to_their_parts_and_empty_parts_are_left_out():
    outline = build_outline("t", OUTLINE, FACTS, {"sections": []})
    assert {s["role"]: s["fact_ids"] for s in outline["sections"]} == {
        "hook": ["a"], "main_event": ["a", "b"], "reaction": ["c"], "background": ["d"],
    }
    assert [s["role"] for s in outline["sections"]] == ["hook", "main_event", "reaction", "background"]


def test_a_repeated_fact_is_dropped_but_other_figures_are_kept():
    facts = [
        fact("a", "main_event", "Công an khởi tố 6 bị can trong đường dây mua bán hóa đơn khống."),
        fact("b", "key_detail", "Công an đã khởi tố 6 bị can trong đường dây mua bán hóa đơn khống."),
        fact("c", "key_detail", "Công an khởi tố 9 bị can trong đường dây mua bán hóa đơn khống."),
    ]
    assert [f["fact_id"] for f in drop_repeats(facts)] == ["a", "c"]


def test_outline_is_sent_only_when_switched_on_and_for_its_categories(monkeypatch):
    plan = {"template_id": "legal-explainer-10m"}
    assert builder._outline_config(plan, "phap-luat") is None
    monkeypatch.setattr(builder, "STORY_PLAN_NARRATIVE_TEMPLATE", True)
    assert builder._outline_config(plan, "phap-luat")
    assert builder._outline_config(plan, "the-thao") is None


def test_story_plan_accepts_the_outline():
    plan = StoryPlan(
        story_plan_id="x", story_plan_version=1, language="vi-VN", category="phap-luat", headline="h",
        target_duration_seconds=60, facts=FACTS, narrative_template=build_outline("t", OUTLINE, FACTS, {}),
    )
    assert plan.narrative_template.sections[0].role == "hook"


class Client:
    def __init__(self, reply):
        self.reply = reply

    def get_outline_feedback(self, project_id):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class Cases(list):
    def add(self, project_id, document):
        self.append((project_id, document))


def test_only_a_model_decision_is_recorded_and_errors_are_swallowed():
    sent = {"narrative_template": {"sections": []}, "facts": FACTS[:1]}
    cases = Cases()
    assert not OutlineFeedbackService(Client({"source": "fallback"}), cases).collect("c", "p", sent)
    assert not OutlineFeedbackService(Client(None), cases).collect("c", "p", sent)
    assert not OutlineFeedbackService(Client(RuntimeError()), cases).collect("c", "p", sent)
    assert not OutlineFeedbackService(Client({"source": "model"}), cases).collect("c", "p", {"facts": []})
    assert OutlineFeedbackService(Client({"source": "model", "left_out": ["a"]}), cases).collect("c", "p", sent)
    assert cases[0][1]["left_out"] == ["a"] and cases[0][1]["facts"]["a"] == FACTS[0]["statement"]
