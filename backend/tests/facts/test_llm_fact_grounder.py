from domain.evidence import EvidenceUnit
from pipeline.facts.llm_fact_grounder import (
    ground_conflicts,
    ground_extraction,
    ground_facts,
    ground_unknowns,
)
from pipeline.facts.local_fact_extractor import (
    ClusterFactExtraction,
    ConflictCandidate,
    EvidenceCitation,
    FactCandidate,
    UnknownCandidate,
)


def evidence(evidence_id: str, source_item_id: str, text: str) -> EvidenceUnit:
    return EvidenceUnit(
        evidence_id=evidence_id,
        source_item_id=source_item_id,
        section="body",
        paragraph_index=0,
        sentence_index=0,
        text=text,
        start_offset=0,
        end_offset=len(text),
        content_hash=f"sha256:{evidence_id}",
        extractor_version="test-fixture-v1",
    )


def citation(evidence_id: str, source_item_id: str, quote: str) -> EvidenceCitation:
    return EvidenceCitation(
        evidence_id=evidence_id, source_item_id=source_item_id, quote=quote
    )


def fact(
    local_id: str, citations: list[EvidenceCitation], **overrides
) -> FactCandidate:
    defaults = {
        "subject": "Bộ Công an",
        "predicate": "xác nhận",
        "value": "kế hoạch mới",
        "sentence": "Bộ Công an xác nhận kế hoạch mới.",
    }
    defaults.update(overrides)
    return FactCandidate(local_id=local_id, citations=citations, **defaults)


def test_valid_citation_survives_and_source_ids_are_deduped():
    ev = evidence("ev1", "src1", "Bộ Công an xác nhận kế hoạch mới trong tuần này.")
    extraction = ClusterFactExtraction(
        facts=[
            fact("f1", [citation("ev1", "src1", "Bộ Công an xác nhận kế hoạch mới")])
        ]
    )

    grounded, diagnostics = ground_facts(extraction, [ev])

    assert [g.local_id for g in grounded] == ["f1"]
    assert grounded[0].source_item_ids == ["src1"]
    assert diagnostics == []


def test_quote_not_verbatim_drops_the_citation_and_the_fact():
    ev = evidence("ev1", "src1", "Bộ Công an xác nhận kế hoạch mới.")
    bad_citation = citation(
        "ev1", "src1", "Bộ Công an đã xác nhận kế hoạch mới"
    )  # paraphrased, not verbatim
    extraction = ClusterFactExtraction(facts=[fact("f1", [bad_citation])])

    grounded, diagnostics = ground_facts(extraction, [ev])

    assert grounded == []
    codes = [d.code for d in diagnostics]
    assert "QUOTE_NOT_VERBATIM" in codes
    assert "FACT_DROPPED_NO_VALID_EVIDENCE" in codes


def test_unknown_evidence_id_is_dropped():
    ev = evidence("ev1", "src1", "Bộ Công an xác nhận kế hoạch mới.")
    extraction = ClusterFactExtraction(
        facts=[fact("f1", [citation("ev_does_not_exist", "src1", "Bộ Công an")])]
    )

    grounded, diagnostics = ground_facts(extraction, [ev])

    assert grounded == []
    assert diagnostics[0].code == "EVIDENCE_ID_NOT_FOUND"


def test_source_item_id_mismatch_is_dropped():
    ev = evidence("ev1", "src1", "Bộ Công an xác nhận kế hoạch mới.")
    # LLM cited the right evidence text but claimed the wrong source_item_id.
    extraction = ClusterFactExtraction(
        facts=[
            fact("f1", [citation("ev1", "src2", "Bộ Công an xác nhận kế hoạch mới")])
        ]
    )

    grounded, diagnostics = ground_facts(extraction, [ev])

    assert grounded == []
    assert diagnostics[0].code == "SOURCE_ITEM_MISMATCH"


def test_partial_citation_survival_recomputes_source_ids_from_survivors_only():
    ev1 = evidence("ev1", "src1", "Công ty A thiệt hại 10 tỷ đồng.")
    ev2 = evidence("ev2", "src2", "Công ty A thiệt hại 10 tỷ đồng theo báo cáo.")
    extraction = ClusterFactExtraction(
        facts=[
            fact(
                "f1",
                [
                    citation("ev1", "src1", "Công ty A thiệt hại 10 tỷ đồng"),
                    citation(
                        "ev2", "src2", "một câu không hề có trong evidence"
                    ),  # hallucinated quote
                ],
            )
        ]
    )

    grounded, diagnostics = ground_facts(extraction, [ev1, ev2])

    assert len(grounded) == 1
    assert grounded[0].source_item_ids == [
        "src1"
    ]  # src2's citation was dropped, never trusted
    assert any(d.code == "QUOTE_NOT_VERBATIM" for d in diagnostics)


def test_conflict_referencing_surviving_facts_is_kept():
    surviving_ids = {"f1", "f2"}
    conflict = ConflictCandidate(
        field="amount", fact_local_ids=["f1", "f2"], note="different amounts"
    )

    kept = ground_conflicts(
        ClusterFactExtraction(conflicts=[conflict]), surviving_ids, []
    )

    assert kept == [conflict]


def test_conflict_referencing_a_dropped_fact_is_removed():
    surviving_ids = {"f1"}
    conflict = ConflictCandidate(
        field="amount", fact_local_ids=["f1", "f2"], note="f2 got dropped by grounding"
    )
    diagnostics: list = []

    kept = ground_conflicts(
        ClusterFactExtraction(conflicts=[conflict]), surviving_ids, diagnostics
    )

    assert kept == []
    assert diagnostics[0].code == "CONFLICT_REFERENCES_UNKNOWN_FACT"


def test_conflict_with_fewer_than_two_facts_is_removed():
    conflict = ConflictCandidate(
        field="amount", fact_local_ids=["f1"], note="only one fact, not a real conflict"
    )

    kept = ground_conflicts(ClusterFactExtraction(conflicts=[conflict]), {"f1"}, [])

    assert kept == []


def test_unknown_with_verbatim_quote_is_kept():
    ev = evidence(
        "ev1", "src1", "Chính phủ thông qua hồ sơ đề án thành lập thành phố mới."
    )
    unknown = UnknownCandidate(
        source_item_id="src1",
        evidence_id="ev1",
        quote="thông qua hồ sơ đề án",
        note="chưa là kết quả cuối cùng",
    )

    kept = ground_unknowns(ClusterFactExtraction(unknowns=[unknown]), [ev], [])

    assert kept == [unknown]


def test_unknown_with_hallucinated_quote_is_dropped():
    ev = evidence(
        "ev1", "src1", "Chính phủ thông qua hồ sơ đề án thành lập thành phố mới."
    )
    unknown = UnknownCandidate(
        source_item_id="src1",
        evidence_id="ev1",
        quote="câu này không có trong evidence",
        note="bịa",
    )
    diagnostics: list = []

    kept = ground_unknowns(ClusterFactExtraction(unknowns=[unknown]), [ev], diagnostics)

    assert kept == []
    assert diagnostics[0].code == "UNKNOWN_NOT_GROUNDED"


def test_ground_extraction_end_to_end_drops_every_hallucinated_field():
    """Adversarial case: the LLM fabricates an entire response referencing
    evidence/source ids that were never in the input. Nothing should survive,
    proving the gate does not trust the model's own word on any field."""
    ev = evidence("ev1", "src1", "Cơ quan chức năng đang điều tra vụ việc.")
    extraction = ClusterFactExtraction(
        facts=[fact("f1", [citation("ev_fake", "src_fake", "câu bịa hoàn toàn")])],
        conflicts=[
            ConflictCandidate(field="amount", fact_local_ids=["f1", "f2"], note="")
        ],
        unknowns=[
            UnknownCandidate(
                source_item_id="src_fake",
                evidence_id="ev_fake",
                quote="câu bịa khác",
                note="",
            )
        ],
    )

    facts, conflicts, unknowns, diagnostics = ground_extraction(extraction, [ev])

    assert facts == []
    assert conflicts == []
    assert unknowns == []
    assert {d.code for d in diagnostics} == {
        "EVIDENCE_ID_NOT_FOUND",
        "FACT_DROPPED_NO_VALID_EVIDENCE",
        "CONFLICT_REFERENCES_UNKNOWN_FACT",
        "UNKNOWN_NOT_GROUNDED",
    }
