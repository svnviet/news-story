"""The span proposal every candidate provider returns."""

from dataclasses import dataclass


@dataclass
class RawCandidate:
    text: str
    start: int  # offset within EvidenceUnit.text
    end: int
    entity_type: str  # "PERSON" | "ORGANIZATION" | "LOCATION"
    source: str  # "dictionary" | "person_pattern" | "org_pattern" | "phrase" | "ner"
    score: float
    role_span: tuple[str, int, int] | None = (
        None  # (role_text, start, end), PERSON only
    )
    geo: dict | None = None
