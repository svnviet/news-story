import unicodedata

from story_intelligence.entity.pipeline import EntityPipeline
from story_intelligence.entity.providers import NerProvider, RawCandidate

from .helpers import StaticProvider, evidence


def test_decomposed_unicode_ner_tokens_map_back_to_source_offsets(monkeypatch):
    text = unicodedata.normalize("NFD", "ông Phạm Quang Ngọc phát biểu")
    tagged = [
        ("ông", "N", "B-NP", "O"),
        ("Phạm", "Np", "B-NP", "B-PER"),
        ("Quang", "Np", "I-NP", "I-PER"),
        ("Ngọc", "Np", "I-NP", "I-PER"),
        ("phát biểu", "V", "B-VP", "O"),
    ]
    monkeypatch.setattr("story_intelligence.entity.providers.ner", lambda _text: tagged)

    [candidate] = NerProvider().find(evidence(text))

    assert candidate.text == text[candidate.start : candidate.end]
    assert unicodedata.normalize("NFC", candidate.text) == "Phạm Quang Ngọc"


def test_invalid_candidate_is_dropped_and_diagnosed_without_failing_evidence():
    text = "Bộ Công an công bố kế hoạch"
    invalid = RawCandidate("bad", 20, 10, "ORGANIZATION", "ner", 0.55)
    diagnostics = []

    mentions = EntityPipeline(providers=[StaticProvider(invalid)]).extract(evidence(text), diagnostics=diagnostics)

    assert mentions == []
    assert diagnostics == [
        {
            "code": "INVALID_ENTITY_SPAN",
            "text": "bad",
            "start": 20,
            "end": 10,
            "source": "ner",
        }
    ]
