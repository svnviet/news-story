"""Deterministic anti-hallucination gate for fact extraction.

Pure functions, no network dependency: every citation an extractor claims must
be a verbatim substring of the evidence unit it cites, or it (and anything
that depends solely on it) is dropped here. Nothing downstream of this
module ever trusts an extractor's claim on its own word -- this is the
mechanical trust boundary the whole design leans on.
"""

from dataclasses import dataclass, field

from domain.evidence import EvidenceUnit

from .local_fact_extractor import (
    ClusterFactExtraction,
    ConflictCandidate,
    UnknownCandidate,
)


@dataclass(frozen=True)
class GroundingDiagnostic:
    code: str
    message: str
    fact_local_id: str | None = None
    evidence_id: str | None = None


@dataclass
class GroundedFact:
    local_id: str
    subject: str
    predicate: str
    value: str
    normalized_value: str
    sentence: str
    # Deduped, order-preserving, string form of the *surviving* citations'
    # source_item_id only -- never trust the LLM's own grouping/count.
    source_item_ids: list[str] = field(default_factory=list)


def _index_evidence(evidence_units: list[EvidenceUnit]) -> dict[str, EvidenceUnit]:
    return {unit.evidence_id: unit for unit in evidence_units}


def _ground_citations(
    local_id, citations, evidence_by_id, diagnostics: list[GroundingDiagnostic]
) -> list:
    surviving = []
    for citation in citations:
        unit = evidence_by_id.get(citation.evidence_id)
        if unit is None:
            diagnostics.append(
                GroundingDiagnostic(
                    code="EVIDENCE_ID_NOT_FOUND",
                    fact_local_id=local_id,
                    evidence_id=citation.evidence_id,
                    message=f"citation references unknown evidence_id {citation.evidence_id!r}",
                )
            )
            continue
        if str(unit.source_item_id) != str(citation.source_item_id):
            diagnostics.append(
                GroundingDiagnostic(
                    code="SOURCE_ITEM_MISMATCH",
                    fact_local_id=local_id,
                    evidence_id=citation.evidence_id,
                    message=(
                        f"citation source_item_id {citation.source_item_id!r} does not match evidence "
                        f"{citation.evidence_id!r}'s actual source_item_id {unit.source_item_id!r}"
                    ),
                )
            )
            continue
        if citation.quote not in unit.text:
            diagnostics.append(
                GroundingDiagnostic(
                    code="QUOTE_NOT_VERBATIM",
                    fact_local_id=local_id,
                    evidence_id=citation.evidence_id,
                    message=f"quote {citation.quote!r} is not a verbatim substring of evidence {citation.evidence_id!r}",
                )
            )
            continue
        surviving.append(citation)
    return surviving


def ground_facts(
    extraction: ClusterFactExtraction, evidence_units: list[EvidenceUnit]
) -> tuple[list[GroundedFact], list[GroundingDiagnostic]]:
    evidence_by_id = _index_evidence(evidence_units)
    diagnostics: list[GroundingDiagnostic] = []
    grounded: list[GroundedFact] = []
    for candidate in extraction.facts:
        surviving = _ground_citations(
            candidate.local_id, candidate.citations, evidence_by_id, diagnostics
        )
        if not surviving:
            diagnostics.append(
                GroundingDiagnostic(
                    code="FACT_DROPPED_NO_VALID_EVIDENCE",
                    fact_local_id=candidate.local_id,
                    message="no citation survived grounding; fact dropped",
                )
            )
            continue
        grounded.append(
            GroundedFact(
                local_id=candidate.local_id,
                subject=candidate.subject,
                predicate=candidate.predicate,
                value=candidate.value,
                normalized_value=candidate.normalized_value,
                sentence=candidate.sentence,
                source_item_ids=list(
                    dict.fromkeys(str(c.source_item_id) for c in surviving)
                ),
            )
        )
    return grounded, diagnostics


def ground_conflicts(
    extraction: ClusterFactExtraction,
    surviving_local_ids: set[str],
    diagnostics: list[GroundingDiagnostic],
) -> list[ConflictCandidate]:
    kept = []
    for conflict in extraction.conflicts:
        unknown_ids = [
            fid for fid in conflict.fact_local_ids if fid not in surviving_local_ids
        ]
        if unknown_ids or len(conflict.fact_local_ids) < 2:
            diagnostics.append(
                GroundingDiagnostic(
                    code="CONFLICT_REFERENCES_UNKNOWN_FACT",
                    message=(
                        f"conflict field={conflict.field!r} references dropped/unknown fact ids {unknown_ids} "
                        f"or has fewer than 2 facts"
                    ),
                )
            )
            continue
        kept.append(conflict)
    return kept


def ground_unknowns(
    extraction: ClusterFactExtraction,
    evidence_units: list[EvidenceUnit],
    diagnostics: list[GroundingDiagnostic],
) -> list[UnknownCandidate]:
    evidence_by_id = _index_evidence(evidence_units)
    kept = []
    for unknown in extraction.unknowns:
        unit = evidence_by_id.get(unknown.evidence_id)
        if (
            unit is None
            or str(unit.source_item_id) != str(unknown.source_item_id)
            or unknown.quote not in unit.text
        ):
            diagnostics.append(
                GroundingDiagnostic(
                    code="UNKNOWN_NOT_GROUNDED",
                    evidence_id=unknown.evidence_id,
                    message=f"unknown quote/evidence/source_item_id did not verify against evidence {unknown.evidence_id!r}",
                )
            )
            continue
        kept.append(unknown)
    return kept


def ground_extraction(
    extraction: ClusterFactExtraction, evidence_units: list[EvidenceUnit]
) -> tuple[
    list[GroundedFact],
    list[ConflictCandidate],
    list[UnknownCandidate],
    list[GroundingDiagnostic],
]:
    facts, diagnostics = ground_facts(extraction, evidence_units)
    surviving_ids = {fact.local_id for fact in facts}
    conflicts = ground_conflicts(extraction, surviving_ids, diagnostics)
    unknowns = ground_unknowns(extraction, evidence_units, diagnostics)
    return facts, conflicts, unknowns, diagnostics
