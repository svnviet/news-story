"""Find legal-document references ("Nghị định 335/2026/NĐ-CP") in free text."""

import re
from dataclasses import dataclass

# "Nghị định số 335/2026/NĐ-CP" or a bare "335/2026/NĐ-CP". Without the
# /SUFFIX a reference is only trusted when a document-kind word precedes it,
# otherwise dates like "5/2026" would match.
_REF = re.compile(
    r"(?:(?P<kind>Nghị định|Thông tư|Luật|Nghị quyết|Quyết định)\s*(?:số\s*)?)?"
    r"\b(?P<number>\d{1,4})/(?P<year>(?:19|20)\d{2})(?:/(?P<suffix>[A-ZĐ][A-ZĐ0-9\-]{1,12}))?"
)

# document kind word -> number suffix prefix used by government portals
KIND_SUFFIX_PREFIX = {
    "Nghị định": "NĐ",
    "Thông tư": "TT",
    "Luật": "QH",
    "Nghị quyết": "NQ",
    "Quyết định": "QĐ",
}

EXACT_CONFIDENCE = 0.95
KIND_ONLY_CONFIDENCE = 0.6


@dataclass(frozen=True)
class DocumentRef:
    number_year: str  # "335/2026"
    suffix: str | None  # "NĐ-CP"
    kind: str | None  # "Nghị định"
    evidence: str

    @property
    def full_number(self) -> str | None:
        return f"{self.number_year}/{self.suffix}" if self.suffix else None


def extract_document_refs(text: str, context: int = 140) -> list[DocumentRef]:
    """One DocumentRef per distinct reference, keeping the first quote."""
    refs: dict[str, DocumentRef] = {}
    for match in _REF.finditer(text or ""):
        kind, suffix = match.group("kind"), match.group("suffix")
        if not suffix and not kind:
            continue
        number_year = f"{match.group('number')}/{match.group('year')}"
        key = f"{number_year}/{suffix}" if suffix else f"{number_year}|{kind}"
        if key in refs:
            continue
        start = max(0, match.start() - context)
        evidence = " ".join(text[start : match.end() + context].split())
        refs[key] = DocumentRef(number_year, suffix, kind, evidence)
    return list(refs.values())


def kind_matches(kind: str | None, suffix: str | None) -> bool:
    """True when a kind word is compatible with a document-number suffix."""
    prefix = KIND_SUFFIX_PREFIX.get(kind or "")
    return bool(prefix and suffix and suffix.startswith(prefix))
