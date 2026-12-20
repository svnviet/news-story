"""Which news facts belong in a gov cluster's fact sheet.

A gov cluster is rooted in a document; the facts of the news clusters attached
to it must be about that document, not about whatever else those articles say
(a karaoke story that cites a fines decree is full of karaoke sentences).
Topic-independent on purpose -- it works for pensions, fines, taxes, land and
whatever category is added next -- because it only looks at structure:

  A. the sentence names the document ("412/2026", "Nghị định 412", ...), or
  B. it uses at least MIN_SHARED_TITLE_WORDS distinctive words of the
     document's title AND carries a figure/date or a normative cue (effect,
     scope, amount, condition, procedure).

Pure functions, no I/O.
"""

import re

from policy.references import _GENERIC, _WORD, KIND_SUFFIX_PREFIX

MIN_SHARED_TITLE_WORDS = 2
# Boilerplate of legal titles that is too common to say "this is the document".
_EXTRA_GENERIC = frozenset({"hành", "chính", "lĩnh"})
_FIGURE = re.compile(r"\d")
NORMATIVE_CUES = (
    "có hiệu lực", "áp dụng", "được hưởng", "mức phạt", "bị phạt", "phạt tiền", "xử phạt", "đối tượng",
    "điều kiện", "hồ sơ", "thủ tục", "kể từ ngày", "từ ngày", "thời hạn", "mức", "trợ cấp", "hỗ trợ",
    "bắt buộc", "nghiêm cấm", "không được", "miễn", "giảm", "thuế", "phí",
)
_KIND_BY_PREFIX = {prefix: kind for kind, prefix in KIND_SUFFIX_PREFIX.items()}


def _title_words(title: str) -> set[str]:
    return {w for w in _WORD.findall((title or "").lower()) if w not in _GENERIC and w not in _EXTRA_GENERIC}


def cites_document(sentence: str, document_number: str) -> bool:
    """Full number, "412/2026", or "Nghị định (số) 412"."""
    text = (sentence or "").lower()
    number = (document_number or "").lower()
    if not number:
        return False
    if number in text:
        return True
    parts = number.split("/")
    if len(parts) < 2:
        return False
    serial, year = parts[0], parts[1]
    if f"{serial}/{year}" in text:
        return True
    kind = next((k for prefix, k in _KIND_BY_PREFIX.items() if len(parts) > 2 and parts[2].upper().startswith(prefix)), None)
    if kind:
        return re.search(rf"{kind.lower()}\s+(?:số\s+)?0*{re.escape(serial)}(?!\d)", text) is not None
    return False


def is_policy_fact(sentence: str, documents: list[dict]) -> bool:
    """`documents`: [{"document_number", "title"}] -- the documents of the gov cluster."""
    text = (sentence or "").lower()
    if not text.strip():
        return False
    if any(cites_document(text, d.get("document_number") or "") for d in documents):
        return True
    words = set(_WORD.findall(text))
    for document in documents:
        shared = _title_words(document.get("title") or "") & words
        if len(shared) >= MIN_SHARED_TITLE_WORDS and (
            _FIGURE.search(text) or any(cue in text for cue in NORMATIVE_CUES)
        ):
            return True
    return False
