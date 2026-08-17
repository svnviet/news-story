"""No-LLM fact extraction -- the sole fact extractor used by FactSheetService.

Every EvidenceUnit is already sentence-scoped, so each one is emitted verbatim
as its own FactCandidate. This extractor deliberately performs no semantic
parsing. The downstream FactResolutionService filters non-statements, resolves
time, groups conservative cross-source matches, and ranks the surviving facts.
"""

from typing import Literal

from pydantic import BaseModel, Field

from domain.evidence import EvidenceUnit


class EvidenceCitation(BaseModel):
    evidence_id: str
    source_item_id: str
    quote: str


class FactCandidate(BaseModel):
    local_id: str
    subject: str
    predicate: str
    value: str
    # Pipe-joined raw date tokens only (e.g. "20/7/2026"), in the exact
    # dd/mm/yyyy or "dd tháng mm" surface form -- FactSheetService._build_timeline
    # parses these directly. Leave empty when the fact has no date.
    normalized_value: str = ""
    value_type: Literal["amount", "date", "percentage", "count", "other"] = "other"
    sentence: str
    citations: list[EvidenceCitation] = Field(default_factory=list)


class ConflictCandidate(BaseModel):
    field: Literal["victim_count", "amount", "percentage", "event_time", "location"]
    fact_local_ids: list[str]
    note: str = ""


class UnknownCandidate(BaseModel):
    source_item_id: str
    evidence_id: str
    quote: str
    note: str


class ClusterFactExtraction(BaseModel):
    facts: list[FactCandidate] = Field(default_factory=list)
    conflicts: list[ConflictCandidate] = Field(default_factory=list)
    unknowns: list[UnknownCandidate] = Field(default_factory=list)


class LocalFactExtractor:
    def extract(self, evidence_units: list[EvidenceUnit]) -> ClusterFactExtraction:
        facts = []
        for index, unit in enumerate(evidence_units):
            text = unit.text.strip()
            if not text:
                continue
            facts.append(
                FactCandidate(
                    local_id=f"local_{index:04d}",
                    subject="",
                    predicate="",
                    value=text,
                    sentence=text,
                    citations=[
                        EvidenceCitation(
                            evidence_id=unit.evidence_id,
                            source_item_id=str(unit.source_item_id),
                            quote=text,
                        )
                    ],
                )
            )
        return ClusterFactExtraction(facts=facts)
