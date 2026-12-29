import pytest

from clients.dto.vimo import ScriptScene


def _scene(fact_ids, grounding_mode):
    return {
        "scene_id": "scene_02", "order": 2, "narration": "n", "headline": "h", "subtitle": "s",
        "fact_ids": fact_ids, "target_duration_seconds": 5,
        "visual_intent": {"type": "information_card", "subject": "s", "keywords": ["k"]},
        "grounding_mode": grounding_mode,
    }


@pytest.mark.parametrize("grounding_mode", ["general_knowledge", "fact_grounded", None])
def test_a_scene_may_cite_no_fact(grounding_mode):
    assert ScriptScene.model_validate(_scene([], grounding_mode)).fact_ids == []
