from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EvidenceUnit(BaseModel):
    """A single sentence-scoped, offset-addressable span of an article's stable
    cleaned text (title + summary + body lead, joined the same way
    ArticleExtractionService hashes them). Entity/fact extraction attaches to
    this unit instead of a bare string so every downstream claim can be traced
    back to an exact character range.
    """

    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)

    evidence_id: str
    source_item_id: Any
    article_extraction_id: Any | None = None
    cluster_id: str | None = None
    section: str  # "title" | "summary" | "body"
    paragraph_index: int
    sentence_index: int
    chunk_index: int = 0
    text: str
    start_offset: int
    end_offset: int
    previous_evidence_id: str | None = None
    next_evidence_id: str | None = None
    content_hash: str
    article_content_hash: str | None = None
    extractor_version: str


class RoleMention(BaseModel):
    """A title/role token adjacent to a PERSON mention, kept separate from the
    person's own span so a role is never merged into the name it precedes.
    """

    text: str
    start: int
    end: int


class EntityMention(BaseModel):
    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)

    mention_id: str
    evidence_id: str
    source_item_id: Any
    text: str
    start: int  # offset within EvidenceUnit.text
    end: int
    article_start: (
        int  # offset within the stable article text, independent of evidence lookup
    )
    article_end: int
    entity_type: str | None = None
    entity_subtype: str | None = None
    role_mentions: list[RoleMention] = Field(default_factory=list)
    candidate_sources: list[str] = Field(default_factory=list)
    boundary_status: str = "unresolved"
    # A different-typed mention whose span fully contains this one (e.g. a LOCATION
    # mention sitting inside an ORGANIZATION mention's span). Kept as two mentions
    # rather than picked/dropped -- see design report layer E.
    nested_within_mention_id: str | None = None
    semantic_scope: str = "standalone"
    eligible_for_cluster_location: bool = True
    eligible_for_event_location: bool = True
    type_status: str = "unresolved"
    validation_status: str = "pending"
    entity_id: str | None = None
    link_status: str = "unresolved"
    link_candidates: list[dict[str, Any]] = Field(default_factory=list)
    linker_version: str | None = None
    registry_version: str | None = None
    context_enrichment_version: str | None = None
    context_hints: dict[str, Any] = Field(default_factory=dict)
    canonical_name: str | None = None
    canonical_metadata: dict[str, Any] = Field(default_factory=dict)
    enrichment_version: str | None = None
    enrichment_status: str = "NOT_ENRICHED"
    enrichment_provenance: dict[str, Any] = Field(default_factory=dict)
    extractor_version: str
