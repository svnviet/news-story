"""Build sourced facts from a government document. Pure: no DB, no network.

Every fact carries the exact quote it came from so a script can cite it and
a reviewer can verify it. Nothing here is generated or paraphrased.
"""

import re
from datetime import datetime

FACT_TYPES = (
    "co_quan_ban_hanh",
    "trang_thai_hieu_luc",
    "doi_tuong",
    "dieu_kien",
    "muc_tien",
    "thu_tuc",
)

# extraction field -> fact type (open/closed: add a row, not a branch)
FIELD_FACT_TYPES = {
    "beneficiaries_text": "doi_tuong",
    "conditions_text": "dieu_kien",
    "amount_text": "muc_tien",
    "procedure_text": "thu_tuc",
}

_MONEY = re.compile(r"\d[\d\.,]*\s*(?:triệu\s+)?(?:đồng|đ\b|%|lần)")
_MAX_QUOTE = 1200
MAX_MONEY_FACTS = 15
_STATUS_TEXT = {
    "hieu_luc": "Đang có hiệu lực",
    "chua_hieu_luc": "Đã ban hành, chưa có hiệu lực",
    "du_thao": "Dự thảo",
}


_VOWELS = set("aeiouyàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ")
_TOKEN = re.compile(r"[^\s]+")
MAX_BAD_TOKEN_RATIO = 0.2


def is_readable(text: str) -> bool:
    """False for scanned-PDF OCR garbage ("Tty theo mtc tlQ giern gi6 tr!").

    A Vietnamese syllable always has a vowel and never mixes digits or stray
    symbols into a word, so a high share of tokens that do is OCR noise.
    Short strings and numeric-only tokens are not judged."""
    tokens = [t.strip(".,;:()\"'") for t in _TOKEN.findall(text or "")]
    words = [t for t in tokens if sum(c.isalpha() for c in t) >= 2]
    if len(words) < 4:
        return True
    bad = 0
    for word in words:
        letters = [c for c in word if c.isalpha()]
        no_vowel = not any(c.lower() in _VOWELS for c in letters)
        digit_in_word = any(c.isdigit() for c in word) and len(letters) >= 2 and not word[0].isdigit()
        stray = any(c in "!?|~^*_" for c in word)
        mid_upper = any(c.isupper() for c in word[1:]) and not word.isupper()
        if no_vowel or digit_in_word or stray or mid_upper:
            bad += 1
    return bad / len(words) <= MAX_BAD_TOKEN_RATIO


def _clean(value: str) -> str:
    return " ".join((value or "").split())


def _date(value) -> str | None:
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y")
    return str(value)[:10] if value else None


def _fact(fact_type: str, content: str, item: dict, quote: str, field: str) -> dict:
    return {
        "type": fact_type,
        "content": content,
        "quote": quote[:_MAX_QUOTE],
        "source": {
            "kind": "gov_item",
            "gov_item_id": item["_id"],
            "document_number": item.get("document_number"),
            "url": item.get("canonical_url"),
            "pdf_url": item.get("pdf_url"),
            "field": field,
        },
    }


def build_facts(item: dict, full_text: str = "") -> list[dict]:
    extraction = item.get("extraction") or {}
    facts: list[dict] = []

    body = _clean(extraction.get("issuing_body"))
    if body:
        facts.append(_fact("co_quan_ban_hanh", f"{body} ban hành văn bản {item.get('document_number')}", item, body, "issuing_body"))

    effective = _date(extraction.get("effective_date"))
    status = _STATUS_TEXT.get(item.get("status"))
    if effective or status:
        content = status or "Chưa rõ hiệu lực"
        if effective:
            content += f"; hiệu lực từ {effective}"
        quote = _clean(item.get("title") or "")
        facts.append(_fact("trang_thai_hieu_luc", content, item, quote, "effective_date"))

    for field, fact_type in FIELD_FACT_TYPES.items():
        text = _clean(extraction.get(field))
        if text and is_readable(text):
            facts.append(_fact(fact_type, text[:300], item, text, field))

    # Money/percent sentences straight from the full text: the amount a
    # citizen receives is the fact most worth quoting verbatim.
    money = [s for s in re.split(r"(?<=[.;])\s+", _clean(full_text)) if _MONEY.search(s) and len(s) < 400 and is_readable(s)]
    for sentence in money[:MAX_MONEY_FACTS]:
        facts.append(_fact("muc_tien", sentence, item, sentence, "full_text"))
    return _dedupe(facts)


def _dedupe(facts: list[dict]) -> list[dict]:
    seen: set[tuple[str, str]] = set()
    unique = []
    for fact in facts:
        key = (fact["type"], fact["quote"][:120])
        if key not in seen:
            seen.add(key)
            unique.append(fact)
    return unique
