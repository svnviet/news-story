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


# "Thông tư 53" as newspapers write it: kind word and number, no year or suffix.
_SHORT_REF = re.compile(
    r"\b(?P<kind>Nghị định|Thông tư|Luật|Nghị quyết|Quyết định)\s*(?:số\s*)?(?P<number>\d{1,4})\b(?!\s*/)",
    re.IGNORECASE,
)
_KIND_CANON = {kind.lower(): kind for kind in KIND_SUFFIX_PREFIX}

SHORT_REF_CONFIDENCE = 0.8


@dataclass(frozen=True)
class ShortRef:
    number: str  # "53"
    kind: str  # "Thông tư"
    evidence: str


def extract_short_refs(text: str, context: int = 140) -> list[ShortRef]:
    """References without year or suffix ("Thông tư 53"): too weak on their
    own, the caller must match them to a tracked document by date."""
    refs: dict[str, ShortRef] = {}
    for match in _SHORT_REF.finditer(text or ""):
        kind = _KIND_CANON.get(match.group("kind").lower())
        number = match.group("number")
        if not kind or f"{kind}|{number}" in refs:
            continue
        start = max(0, match.start() - context)
        evidence = " ".join(text[start : match.end() + context].split())
        refs[f"{kind}|{number}"] = ShortRef(number, kind, evidence)
    return list(refs.values())


def kind_matches(kind: str | None, suffix: str | None) -> bool:
    """True when a kind word is compatible with a document-number suffix."""
    prefix = KIND_SUFFIX_PREFIX.get(kind or "")
    return bool(prefix and suffix and suffix.startswith(prefix))


_WORD = re.compile(r"[^\W\d_]{4,}", re.UNICODE)
# Words every legal title or headline has; they say nothing about the subject.
_GENERIC = frozenset(
    "quy định về của các trong việc thực hiện hướng dẫn một số điều luật nghị định thông tư quyết định "
    "nghị quyết hoạt động áp dụng sửa đổi bổ sung ban hành theo đối với những được người".split()
)
MIN_SHARED_SUBJECT_WORDS = 2


def shares_subject(document_title: str, text: str) -> bool:
    """True when the text has at least two distinctive words of the document title."""
    title_words = {w for w in _WORD.findall(document_title.lower()) if w not in _GENERIC}
    text_words = set(_WORD.findall(text.lower()))
    return len(title_words & text_words) >= MIN_SHARED_SUBJECT_WORDS


# A citation is "focused" when the text around it restates most of the
# document's own title ("Thông tư 50/2026/TT-NHNN quy định về các giới hạn, tỷ
# lệ bảo đảm an toàn ..."). Articles that only mention the number in passing
# ("... cùng cơ chế từ Thông tư 50/2026/TT-NHNN ...") restate little or none.
FOCUSED_COVERAGE = 0.6


def title_coverage(document_title: str, text: str) -> float:
    """Share (0..1) of the document title's distinctive words found in text."""
    title_words = {w for w in _WORD.findall((document_title or "").lower()) if w not in _GENERIC}
    if not title_words:
        return 0.0
    return len(title_words & set(_WORD.findall((text or "").lower()))) / len(title_words)
