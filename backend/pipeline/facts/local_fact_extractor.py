"""No-network fallback for LLM-backed fact extraction (see llm_fact_extractor.py),
used when FACT_EXTRACTION_MODE=local (settings/__init__.py) -- e.g. no
ANTHROPIC_API_KEY available.

Every EvidenceUnit is already sentence-scoped, so each one is emitted verbatim
as its own single-source FactCandidate. Deliberately does none of what the LLM
does: no subject/predicate parsing, no cross-source dedup/consolidation, no
conflict detection, no "pending finality" unknowns -- every fact ends up
`single_source` in FactSheetService, never `confirmed`. Much lower quality
than LLMFactExtractor; exists only to unblock fact-sheet generation without an
API key.
"""

from domain.evidence import EvidenceUnit

from .llm_fact_extractor import ClusterFactExtraction, EvidenceCitation, FactCandidate


class LocalFactExtractor:
    """Same constructor-injectable interface as LLMFactExtractor."""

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
