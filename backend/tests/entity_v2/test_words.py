"""Assertions read what words mean from the word lists KIE keeps."""

from types import SimpleNamespace

import pytest

from pipeline.entity.mention_rows import mention_rows
from pipeline.entity import words as kept
from pipeline.features.assertions import article_assertions
from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder

PHRASES = {"bán": ("sell", "MARKET_ACTIVITY")}
WORDS = {"NOT_ACTION": {"bán phá giá": ""}, "NEGATION": {"chưa": ""}, "HONORIFIC": {"ông": ""}}


def _event(text):
    start = text.index("Mẫu")
    row = {"field": "title", "sentence": 0, "start": start, "end": start + 3, "text": "Mẫu",
           "type": "ORGANIZATION", "parent": None}
    units = [SimpleNamespace(section="title", sentence_index=0, text=text, evidence_id="e")]
    events = [{"action": "sell", "event_type": "MARKET_ACTIVITY", "evidence": [{"field": "title"}]}]
    return article_assertions([row], units, events, [], PHRASES, WORDS)


@pytest.mark.parametrize("text, found", [
    ("Mẫu bán nhà máy", True),
    ("Mẫu chưa chính thức bán nhà máy", False),
    ("Chưa rõ giá, Mẫu bán nhà máy", True),
    ("Mẫu bị áp thuế chống bán phá giá", False),
])
def test_an_action_negated_or_meant_otherwise_is_no_event(text, found):
    assert bool(_event(text)) is found


def test_a_form_of_address_is_no_office():
    unit = SimpleNamespace(section="body", sentence_index=0, text="Ông Trần Văn Mẫu đến.", evidence_id="e")
    row = {"field": "body", "sentence": 0, "start": 4, "end": 16, "text": "Trần Văn Mẫu", "type": "PERSON",
           "parent": None}
    mention = {"evidence_id": "e", "entity_type": "PERSON", "start": 4, "end": 16,
               "role_mentions": [{"text": "Ông", "start": 0, "end": 3}]}
    assert article_assertions([row], [unit], [], [mention], PHRASES, WORDS) == []


def test_a_name_is_placed_in_its_own_paragraph():
    units = EvidenceUnitBuilder().build(source_item_id="s", sections=[
        ("body", "Đoạn đầu không có tên nào.\nTrần Văn Mẫu đến đoạn sau.")])
    assert [u.sentence_index for u in units] == [0, 0]
    rows = mention_rows([{"canonical": "Trần Văn Mẫu", "type": "PERSON"}], units)
    assert [r["sentence"] for r in rows] == [1]


def test_an_empty_list_keeps_what_story_api_did():
    kept.configure(lambda: [])
    assert kept.actions(PHRASES) == PHRASES
    kept.configure(lambda: [{"kind": "ACTION", "word": "Mua", "value": "buy:MARKET_ACTIVITY"}])
    assert kept.actions(PHRASES) == {"mua": ("buy", "MARKET_ACTIVITY")}
    kept.configure(None)
