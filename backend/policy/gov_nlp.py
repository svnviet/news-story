"""Gov-specific NLP: read a government document's title the way a lawyer would.

Gov documents are not news. Two of them are "about the same thing" when they
share a number, amend or implement the same base document, or carry the same
subject, not because their sentences resemble each other. Pure functions, no
DB, no network.
"""

import re
from dataclasses import dataclass, field

from policy.classifier import tokens
from policy.references import DocumentRef, extract_document_refs

# Leading phrase of the title -> how this document relates to the one it names.
RELATIONS = (
    ("amends", ("sửa đổi", "bổ sung")),
    ("replaces", ("thay thế", "bãi bỏ", "hết hiệu lực")),
    ("guides", ("hướng dẫn", "quy định chi tiết", "quy định chi tiết và hướng dẫn")),
)
_DATE_TEXT = re.compile(r"ngày\s+\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4}", re.IGNORECASE)
_NUMBER = re.compile(r"^\s*(\d{1,4})/((?:19|20)\d{2})/([A-ZĐ][A-ZĐ0-9\-]*)\s*$")
_SPACE = re.compile(r"\s+")
_FILLER = frozenset(
    "nghị định thông tư quyết định luật nghị quyết số của chính phủ thủ tướng quy định về một điều".split()
)


@dataclass(frozen=True)
class GovTitle:
    relation: str | None  # amends | replaces | guides | None
    targets: tuple[DocumentRef, ...]  # documents the title names (never the document itself)
    subject: frozenset[str]  # what the document is about, minus boilerplate
    kind: str | None  # Nghị định, Thông tư, ...


def normalize_number(number: str | None) -> str | None:
    """"397/2026/NĐ-CP" -> "397/2026/NĐ-CP" with spaces and case fixed; None if it is not a number."""
    match = _NUMBER.match(_SPACE.sub("", (number or "").upper().replace("Đ", "Đ")))
    return f"{match.group(1)}/{match.group(2)}/{match.group(3)}" if match else None


def number_key(number: str | None) -> str | None:
    """Number + year only ("397/2026"): the same document is cited with or without its suffix."""
    normalized = normalize_number(number)
    return "/".join(normalized.split("/")[:2]) if normalized else None


def parse_title(title: str, own_number: str | None = None) -> GovTitle:
    text = _SPACE.sub(" ", title or "").strip()
    lowered = text.lower()
    relation = next(
        (name for name, words in RELATIONS if any(lowered.startswith(w) for w in words)),
        None,
    )
    own = number_key(own_number)
    targets = tuple(r for r in extract_document_refs(text) if r.number_year != own)
    kind_match = re.search(r"\b(Nghị định|Thông tư|Luật|Nghị quyết|Quyết định)\b", text)
    cleaned = _DATE_TEXT.sub(" ", text)
    for ref in extract_document_refs(text):
        cleaned = cleaned.replace(ref.number_year, " ")
    subject = frozenset(t for t in tokens(cleaned) if t not in _FILLER and not t.isdigit())
    return GovTitle(relation, targets, subject, kind_match.group(1) if kind_match else None)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0
