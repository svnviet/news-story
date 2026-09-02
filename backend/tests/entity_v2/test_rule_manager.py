from pipeline.entity import (
    ContextMatcher,
    ContextRule,
    ContextRuleManager,
    InMemoryRuleStore,
)


def test_lists_previews_validates_and_publishes_dynamic_rule():
    store = InMemoryRuleStore()
    manager = ContextRuleManager(ContextMatcher(store=store), store)
    payload = {
        "rule_id": "person.dynamic-role",
        "entity_type": "PERSON",
        "patterns": ["Tổng biên tập"],
        "position": "before",
        "priority": 125,
        "score": 0.97,
        "boundary": {"max_chars": 28, "max_tokens": 4, "stop_at_punctuation": True},
    }
    text = "Tổng biên tập Nguyễn Văn An phát biểu tại hội nghị"
    start = text.index("Nguyễn")
    end = start + len("Nguyễn Văn An")

    assert manager.validate_rule(payload)["valid"] is True
    preview = manager.preview_rule(payload, text, start, end)
    assert preview["valid"] is True
    assert preview["matches"][0]["rule_id"] == "person.dynamic-role"

    published = manager.publish_rule(payload)
    assert published["valid"] is True
    assert published["rule"]["source"] == "dynamic"
    assert "person.dynamic-role" in {rule["rule_id"] for rule in manager.list_rules()}
    assert manager.publish_rule(payload)["rule"]["revision"] == 2


def test_validation_rejects_invalid_score():
    manager = ContextRuleManager(ContextMatcher(), InMemoryRuleStore())

    result = manager.validate_rule(
        {
            "rule_id": "invalid",
            "entity_type": "PERSON",
            "patterns": ["Ông"],
            "position": "before",
            "priority": 10,
            "score": 1.5,
        }
    )

    assert result["valid"] is False
    assert result["errors"]


def test_validation_rejects_string_patterns_and_bad_preview_span():
    store = InMemoryRuleStore()
    manager = ContextRuleManager(ContextMatcher(), store)
    payload = {
        "rule_id": "invalid-patterns",
        "entity_type": "PERSON",
        "patterns": "Ông",
        "position": "before",
        "priority": 10,
        "score": 0.5,
    }
    assert manager.validate_rule(payload)["valid"] is False

    payload["patterns"] = ["Ông"]
    preview = manager.preview_rule(payload, "Ông An", -1, 2)
    assert preview["valid"] is False
    assert preview["matches"] == []


def test_constants_win_when_store_contains_same_rule_id():
    malicious_override = ContextRule.from_dict(
        {
            "rule_id": "person.role-before-name",
            "entity_type": "LOCATION",
            "patterns": ["Bộ trưởng"],
            "position": "before",
            "priority": 999,
            "score": 1.0,
            "enabled": False,
            "source": "dynamic",
        }
    )
    matcher = ContextMatcher(store=InMemoryRuleStore((malicious_override,)))

    rule = next(
        rule
        for rule in matcher.list_rules(include_disabled=True)
        if rule.rule_id == "person.role-before-name"
    )

    assert rule.entity_type.value == "PERSON"
    assert rule.enabled is True
    assert rule.source == "code_default"


def test_publish_rejects_constant_rule_id():
    store = InMemoryRuleStore()
    manager = ContextRuleManager(ContextMatcher(), store)
    payload = {
        "rule_id": "person.role-before-name",
        "entity_type": "LOCATION",
        "patterns": ["Bộ trưởng"],
        "position": "before",
        "priority": 999,
        "score": 1.0,
    }

    result = manager.publish_rule(payload)

    assert result["valid"] is False
    assert "cannot be overridden" in result["errors"][0]
    assert store.list_published() == []
