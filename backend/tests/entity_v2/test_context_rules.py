import json
from pathlib import Path

import mongomock
import pytest

from pipeline.entity import context_rules
from repositories.context_rule_repository import ContextRuleRepository
from services.context_rule_service import ContextRuleService, wilson

SETTINGS = Path(__file__).resolve().parents[2] / "settings"
SEED = json.loads((SETTINGS / "context_rules_seed.json").read_text(encoding="utf-8"))
EXAMPLES = json.loads((SETTINGS / "context_rules_examples.json").read_text(encoding="utf-8"))


@pytest.fixture
def service():
    service = ContextRuleService(ContextRuleRepository(mongomock.MongoClient().db))
    service.seed(SEED, EXAMPLES)
    yield service
    context_rules.configure(None)


def test_seed_rules_read_the_labelled_sentences(service):
    report = service.evaluate()
    assert report["examples"] == 359
    assert report["correct"] >= 356
    service.seed(SEED, EXAMPLES)  # installing twice adds nothing
    assert service.evaluate()["examples"] == 359


def test_only_the_country_meaning_is_kept(service):
    context_rules.configure(service.repository.load)
    assert not context_rules.mentions_country("Anh", "Anh Tuấn cho biết anh đã về.")
    assert context_rules.mentions_country("Anh", "Cô sang Anh du học.")
    assert context_rules.mentions_country("Anh", "Anh ấy làm việc cho một hãng UK.", ["Anh", "UK"])
    assert not context_rules.mentions_country("Pháp", "Các giải pháp theo pháp luật.")
    assert context_rules.mentions_country("Nhật Bản", "bất kỳ")


def test_without_rules_nothing_changes():
    context_rules.configure(None)
    assert context_rules.mentions_country("Anh", "Anh Tuấn cho biết.")


def test_matches_are_counted_but_do_not_add_trust(service):
    trust = {r["id"]: r["trust"] for r in service.repository.load()["words"]["nga"]["rules"]}
    context_rules.configure(service.repository.load, service.repository.observe)
    for _ in range(50):
        context_rules.is_country("nga", "Bà Nga đến.", 3)
    context_rules.flush()
    case = service.repository.cases.find_one({"key": "nga|bà|Nga|đến"})
    assert case["seen"] == 50 and case.get("verdict") is None and case["review"]
    service.refresh()
    assert {r["id"]: r["trust"] for r in service.repository.load()["words"]["nga"]["rules"]} == trust


def test_a_rule_is_added_only_when_it_breaks_nothing(service):
    refused, = service.add_rules([{"word": "nga", "id": "x", "sense": "other", "when": {"capitalised": True}}])
    assert not refused["added"] and refused["broken"]
    wrong = len(service.evaluate()["wrong"])
    added, = service.add_rules([{"word": "nga", "id": "n2.2", "sense": "country", "when": {"prev_word": "Phía", "capitalised": True}}])
    assert added["added"] and len(service.evaluate()["wrong"]) == wrong - added["fixed"]


def test_a_person_verdict_is_not_overridden(service):
    key = service.repository.examples()[0]["key"]
    assert service.repository.judge(key, "other", "human")
    assert not service.repository.judge(key, "country", "llm")


def test_trust_needs_many_verdicts():
    assert wilson(5, 5) == 0.566 and wilson(100, 100) > 0.96
