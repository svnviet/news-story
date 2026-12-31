"""Events, office relations and structured facts as assertions about mentions. Test sentences only."""

from types import SimpleNamespace

from clients.kie_client import KieClient
from pipeline.entity import mention_sink
from pipeline.entity.mention_rows import mention_rows
from pipeline.facts.fact_sheet_service import send_fact_assertions
from pipeline.features.article_extraction import send_to_kie
import pytest

from pipeline.features.assertions import article_assertions, fact_assertions

PHRASES = {"khai mạc": ("open", "meeting")}
WORDS = {"PASSIVE": {"bị": "", "được": ""}, "PASSIVE_AGENT": {"bởi": ""}}


def unit(text, section="title", index=0, evidence_id="e1"):
    return SimpleNamespace(text=text, section=section, sentence_index=index, evidence_id=evidence_id)


def entity(kind, name):
    return {"type": kind, "canonical": name, "text": name}


def args(assertion):
    return [(a["role"], a.get("value") or a["mention"]["text"]) for a in assertion["arguments"]]


def test_an_event_points_to_the_names_on_each_side_of_its_action():
    units = [unit("Bộ Công Thương khai mạc hội chợ của Tập đoàn Hoa Sen tại Huế.")]
    rows = mention_rows([entity("ORGANIZATION", "Bộ Công Thương"), entity("ORGANIZATION", "Tập đoàn Hoa Sen"),
                         entity("LOCATION", "Huế")], units)
    events = [{"event_type": "meeting", "action": "open", "evidence": [{"field": "title", "text": units[0].text}]}]
    (made,) = article_assertions(rows, units, events, [], PHRASES, WORDS)
    assert (made["kind"], made["type"]) == ("EVENT", "MEETING")
    assert args(made) == [("ACTION", "open"), ("AGENT", "Bộ Công Thương"), ("PATIENT", "Tập đoàn Hoa Sen"),
                          ("LOCATION", "Huế")]
    assert made["arguments"][1]["mention"] == {"field": "title", "sentence": 0, "start": 0, "end": 14,
                                               "text": "Bộ Công Thương"}


def test_an_event_with_no_name_to_point_to_is_not_sent():
    units = [unit("Sáng nay khai mạc hội chợ.")]
    events = [{"event_type": "meeting", "action": "open", "evidence": [{"field": "title", "text": units[0].text}]}]
    assert article_assertions([], units, events, [], PHRASES) == []


def test_an_office_written_with_a_name_is_a_relation():
    text = "Chủ tịch Hội Nông dân Trần Văn An phát biểu."
    units = [unit(text)]
    rows = mention_rows([entity("ORGANIZATION", "Hội Nông dân"), entity("PERSON", "Trần Văn An")], units)
    start = text.index("Trần")
    mention = {"evidence_id": "e1", "entity_type": "PERSON", "start": start, "end": start + len("Trần Văn An"),
               "role_mentions": [{"text": "Chủ tịch Hội Nông dân", "start": 0, "end": 21}]}
    (made,) = article_assertions(rows, units, [], [mention], PHRASES)
    assert (made["kind"], made["type"]) == ("RELATION", "HOLDS_ROLE")
    assert args(made) == [("PERSON", "Trần Văn An"), ("ROLE", "Chủ tịch Hội Nông dân"),
                          ("ORGANIZATION", "Hội Nông dân")]


def test_only_a_structured_fact_is_sent_and_never_its_sentence():
    sentence = "Nghị định phạt tiền đến 5 triệu đồng."
    sheet = {"confirmed_facts": [
        {"predicate": "mức tiền", "value": "5 triệu đồng", "sentence": sentence, "status": "confirmed",
         "document_number": "01/2026/NĐ-CP"},
        {"predicate": "", "value": sentence, "sentence": sentence}],
        "single_source_facts": [{"predicate": "hieu_luc", "value": sentence, "sentence": sentence}]}
    (made,) = fact_assertions(sheet)
    assert (made["kind"], made["type"]) == ("FACT", "MUC_TIEN")
    assert args(made) == [("VALUE", "5 triệu đồng"), ("DOCUMENT_NUMBER", "01/2026/NĐ-CP"),
                          ("STATUS", "confirmed")]


def test_a_kie_without_assertions_does_not_stop_mentions():
    stored = []

    def missing(*call):
        raise OSError

    mention_sink.configure(lambda *call: stored.append(call))
    mention_sink.configure_assertions(missing)
    try:
        assert mention_sink.record_assertions("a", "v", []) is False
        assert mention_sink.record("a", "v", []) is True
    finally:
        mention_sink.configure(None)
        mention_sink.configure_assertions(None)


def test_assertions_are_posted_to_kie():
    client = KieClient("http://kie", "key")
    sent = []
    client._call = lambda path, body=None: sent.append((path, body))
    client.save_assertions("a", "v", [{"kind": "FACT"}])
    assert sent == [("/v1/assertions", {"document": "a", "pipeline_version": "v", "assertions": [{"kind": "FACT"}]})]


def test_extraction_goes_on_when_what_to_send_cannot_be_built():
    mention_sink.configure(lambda *call: None)
    try:
        assert send_to_kie("a", [{"broken": True}], [unit("Huế")], [], []) is False
    finally:
        mention_sink.configure(None)


def test_a_stored_fact_sheet_sends_its_structured_facts():
    sent = []
    mention_sink.configure_assertions(lambda *call: sent.append(call))
    try:
        send_fact_assertions("c1", "v5", {"confirmed_facts": [
            {"predicate": "muc", "value": "10%", "sentence": "Tăng 10% từ tháng sau."}]})
    finally:
        mention_sink.configure_assertions(None)
    assert [(document, version, [a["type"] for a in found]) for document, version, found in sent] == [
        ("cluster:c1", "v5", ["MUC"])]


@pytest.mark.parametrize("sentence, expected", [
    ("Hội chợ Hoa Sen được Bộ Công Thương khai mạc.", [("PATIENT", "Hoa Sen"), ("AGENT", "Bộ Công Thương")]),
    ("Hoa Sen được khai mạc bởi Bộ Công Thương.", [("PATIENT", "Hoa Sen"), ("AGENT", "Bộ Công Thương")]),
    ("Hoa Sen được phép khai mạc cùng Bộ Công Thương.",
     [("PARTICIPANT", "Hoa Sen"), ("PARTICIPANT", "Bộ Công Thương")]),
    ("Dù bị mưa, Bộ Công Thương khai mạc Hoa Sen.", [("AGENT", "Bộ Công Thương"), ("PATIENT", "Hoa Sen")]),
])
def test_a_passive_sentence_turns_the_roles_around_and_an_unclear_one_claims_none(sentence, expected):
    units = [unit(sentence)]
    rows = mention_rows([entity("ORGANIZATION", "Bộ Công Thương"), entity("ORGANIZATION", "Hoa Sen")], units)
    events = [{"event_type": "meeting", "action": "open", "evidence": [{"field": "title", "text": sentence}]}]
    (made,) = article_assertions(rows, units, events, [], PHRASES, WORDS)
    assert args(made)[1:] == expected
