"""Minimal deterministic, test-owned builders for direct production contracts."""

import hashlib
from datetime import datetime, timezone

from story_intelligence.domain.evidence import EntityMention, EvidenceUnit
from story_intelligence.domain.source_item import SourceItem

FIXED_TIME = datetime(2026, 8, 7, 7, 0, tzinfo=timezone.utc)


def source_snapshot(*, fixture_id: str, title: str, summary: str = "", body: str = "") -> SourceItem:
    return SourceItem(
        _id=fixture_id,
        source_item_key=f"key:{fixture_id}",
        source_id="fixture-source",
        canonical_url=f"https://fixtures.invalid/{fixture_id}",
        title_raw=title,
        summary_raw=summary,
        content_text=body,
        published_at=FIXED_TIME,
    )


def evidence_unit(*, fixture_id: str, text: str, section: str = "body", start_offset: int = 0) -> EvidenceUnit:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return EvidenceUnit(
        evidence_id=f"ev_{fixture_id}",
        source_item_id=f"source_{fixture_id}",
        section=section,
        paragraph_index=0,
        sentence_index=0,
        text=text,
        start_offset=start_offset,
        end_offset=start_offset + len(text),
        content_hash=f"sha256:{digest}",
        article_content_hash=f"sha256:{digest}",
        extractor_version="fixture-evidence-v1",
    )


def entity_mention(
    evidence: EvidenceUnit,
    *,
    fixture_id: str,
    surface: str,
    entity_type: str,
    entity_id: str | None = None,
    occurrence: int = 0,
) -> EntityMention:
    starts, cursor = [], 0
    while (start := evidence.text.find(surface, cursor)) >= 0:
        starts.append(start)
        cursor = start + len(surface)
    start = starts[occurrence]
    return EntityMention(
        mention_id=f"em_{fixture_id}",
        evidence_id=evidence.evidence_id,
        source_item_id=evidence.source_item_id,
        text=surface,
        start=start,
        end=start + len(surface),
        article_start=evidence.start_offset + start,
        article_end=evidence.start_offset + start + len(surface),
        entity_type=entity_type,
        boundary_status="resolved",
        type_status="resolved",
        validation_status="valid",
        entity_id=entity_id,
        link_status="resolved" if entity_id else "unresolved",
        extractor_version="fixture-entity-v1",
    )
