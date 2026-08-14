from story_intelligence.domain.evidence import EvidenceUnit
from story_intelligence.entity.providers import RawCandidate


def candidate(text, entity_type, source="ner", score=0.55):
    return RawCandidate(text, 0, len(text), entity_type, source, score)


def organization_candidate(text, surface):
    start = text.index(surface)
    return RawCandidate(surface, start, start + len(surface), "ORGANIZATION", "ner", 0.55)


class StaticProvider:
    def __init__(self, value):
        self.value = value

    def find(self, evidence):
        return [self.value]


def evidence(text):
    return EvidenceUnit(
        evidence_id="ev_boundary_test",
        source_item_id="source_boundary_test",
        section="body",
        paragraph_index=0,
        sentence_index=0,
        text=text,
        start_offset=100,
        end_offset=100 + len(text),
        content_hash="sha256:test",
        extractor_version="sentence-extractor-v2",
    )
