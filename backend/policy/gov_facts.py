"""Turn a government document into fact-sheet facts. Pure: no DB, no network.

A gov document is a primary source: what it says IS the fact, so every fact is
`confirmed` regardless of how many outlets repeat it. This is not the news
fact path (sentence per fact, corroboration across sources). A document is
read by structure: its articles ("Điều N."), its effective date, its issuing
body, and the sentences that carry money, percentages and deadlines.

Each fact keeps the exact sentence it came from so a script can quote it, and
has the same shape as FactSheetService's facts so the rest of the pipeline
(timeline, ranking, script plan) does not need to know where it came from.
"""

import re
from datetime import datetime

CONFIDENCE = 0.95
BASIS = "primary_document"
MAX_SENTENCE = 400
MAX_PER_KIND = {"amount": 10, "deadline": 3}
MAX_DEADLINE_SENTENCE = 260

_ARTICLE = re.compile(r"(?<!\w)Điều\s+(\d{1,3})\s*[.:]\s*([^\n.]{3,160})")
_SENTENCE_SPLIT = re.compile(r"(?<=[.;])\s+")
_MONEY = re.compile(r"\d[\d\.,]*\s*(?:triệu\s+|tỷ\s+|nghìn\s+)?(?:đồng|đ\b|%|lần)")
# A deadline is worth a fact only when it names a date. "trong thời hạn 05 ngày
# làm việc kể từ ngày nhận hồ sơ" is procedure, not news.
_DEADLINE = re.compile(r"(?:chậm nhất|trước ngày|có hiệu lực|kể từ ngày\s+\d)", re.IGNORECASE)
_DATE = re.compile(r"(?<!\d)(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?!\d)")
_DATE_WORDS = re.compile(r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})", re.IGNORECASE)


# Vietnamese function words. Real prose has plenty of them; text pulled from a
# scanned or font-encoded PDF ("xcfursAncNEANr/dc coNc uda") has almost none.
_FUNCTION_WORDS = re.compile(
    r"\b(?:của|và|các|được|trong|quy định|thực hiện|theo|này|cho|có|là|không|đối với|tổ chức|người)\b",
    re.IGNORECASE,
)
MIN_FUNCTION_WORD_RATIO = 0.05


def is_readable(text: str) -> bool:
    """False for OCR/PDF-encoding garbage: facts quoted from it would be nonsense."""
    words = re.findall(r"\w+", text or "")
    if len(words) < 30:
        return bool(words)
    return len(_FUNCTION_WORDS.findall(text)) / len(words) >= MIN_FUNCTION_WORD_RATIO


def _first_date(text: str) -> str:
    match = _DATE.search(text) or _DATE_WORDS.search(text)
    return "/".join(match.groups()) if match else ""

# Article heading keyword -> (predicate, who it is about). Add a row, not a branch.
ARTICLE_KINDS = (
    ("phạm vi điều chỉnh", "pham_vi", "Phạm vi điều chỉnh"),
    ("đối tượng áp dụng", "doi_tuong", "Đối tượng áp dụng"),
    ("hiệu lực thi hành", "hieu_luc", "Hiệu lực thi hành"),
    ("điều khoản chuyển tiếp", "chuyen_tiep", "Điều khoản chuyển tiếp"),
    ("điều kiện", "dieu_kien", "Điều kiện"),
    ("mức", "muc", "Mức áp dụng"),
)
_STATUS_TEXT = {
    "hieu_luc": "Đang có hiệu lực",
    "chua_hieu_luc": "Đã ban hành, chưa có hiệu lực",
    "du_thao": "Dự thảo",
}


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(_clean(text)) if s.strip()]


def _articles(text: str) -> list[tuple[str, str, str]]:
    """[(number, heading, body)] in document order."""
    matches = list(_ARTICLE.finditer(text))
    out = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        # PDF text is often flattened, so the heading cannot be told from the
        # body: keep both together instead of cutting the heading mid-phrase.
        out.append((match.group(1), _clean(match.group(2)), text[match.start(2):end]))
    return out


def _iso(token: str) -> str | None:
    """"01/11/2026" -> "2026-11-01", the format the news fact path uses for event_time."""
    try:
        day, month, year = (int(p) for p in token.split("/"))
        return datetime(year, month, day).date().isoformat()
    except ValueError:
        return None


def _fact(subject: str, predicate: str, value: str, sentence: str, item: dict, **extra) -> dict:
    normalized = extra.get("normalized_value", "")
    return {
        "subject": subject,
        "predicate": predicate,
        "value": value[:MAX_SENTENCE],
        "normalized_value": normalized,
        "sentence": sentence[:MAX_SENTENCE],
        "citation_source_item_ids": [str(item["_id"])],
        "independent_source_count": 1,  # honest count; the status below is what marks it authoritative
        "confidence": CONFIDENCE,
        "status": "confirmed",
        "basis": BASIS,
        "document_number": item.get("document_number"),
        "event_time": _iso(extra.get("normalized_value") or normalized),
        "temporal_status": "UNKNOWN",
        **{k: v for k, v in extra.items() if k != "normalized_value"},
    }


def _date_token(value) -> str:
    return value.strftime("%d/%m/%Y") if isinstance(value, datetime) else ""


def extract_facts(item: dict, full_text: str = "") -> list[dict]:
    """Facts of one gov document item (a gov_items row plus its text)."""
    number = item.get("document_number") or "văn bản"
    extraction = item.get("extraction") or {}
    # Unreadable text is dropped, not quoted: the header facts stay, the news
    # attached to the cluster supplies the rest.
    text = full_text if is_readable(full_text) else ""
    facts: list[dict] = []

    body = _clean(extraction.get("issuing_body"))
    if body:
        facts.append(_fact(number, "co_quan_ban_hanh", body, f"{body} ban hành {number}", item))

    effective = extraction.get("effective_date")
    status = _STATUS_TEXT.get(item.get("status"))
    if effective or status:
        value = status or "Chưa rõ hiệu lực"
        token = _date_token(effective)
        if token:
            value += f"; hiệu lực từ {token}"
        facts.append(_fact(
            number, "trang_thai_hieu_luc", value, _clean(item.get("title")), item,
            normalized_value=token,
        ))

    for key, predicate, label in ARTICLE_KINDS:
        for art_number, heading, art_body in _articles(text):
            if key in heading.lower():
                first = _sentences(art_body)[:2]
                if first:
                    sentence = " ".join(first)
                    facts.append(_fact(
                        label, predicate, sentence, f"Điều {art_number}. {sentence}", item,
                        normalized_value=_first_date(sentence), article=art_number,
                    ))
                break  # the first matching article is the one that defines it

    amounts = [s for s in _sentences(text) if _MONEY.search(s) and len(s) < MAX_SENTENCE]
    for sentence in amounts[: MAX_PER_KIND["amount"]]:
        facts.append(_fact(number, "muc_tien", sentence, sentence, item, value_type="amount"))
    deadlines = [
        s for s in _sentences(text)
        if _DEADLINE.search(s) and _first_date(s) and len(s) < MAX_DEADLINE_SENTENCE
    ]
    for sentence in deadlines[: MAX_PER_KIND["deadline"]]:
        facts.append(_fact(number, "thoi_han", sentence, sentence, item, normalized_value=_first_date(sentence)))

    seen, unique = set(), []
    for fact in facts:
        key = (fact["predicate"], fact["sentence"][:120])
        if key not in seen:
            seen.add(key)
            unique.append(fact)
    return unique
