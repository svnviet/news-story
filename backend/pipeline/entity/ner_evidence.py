"""Does the sentence support what the NER model guessed?

On real articles about two thirds of the places only the model proposes are not
places ("can" from "bị can", "học kỳ 1", "mức 3"), and outside crime news half
of the people are not people ("Giải Bảy", "Camera"). A model-only mention is
therefore kept as `unverified` unless the text around it, or its own shape,
says what it is. Mentions backed by a rule or a gazetteer do not come here.
"""

import re

from settings import entity_lexicon as lex
from settings.constants import ORGANIZATION_KEYWORDS, VN_PROVINCES, VN_SURNAMES

from .phrases import CAPITALISED, alternatives, follows_a_name
from .word_segments import word_end

_ALL_CAPITALISED = re.compile(rf"{CAPITALISED}(?:[ \-]{CAPITALISED})*$")
_INITIALS = re.compile(r"(?:\w\.)+\w?\.?$|\w$")
_HEADED_PLACE = re.compile(
    # Only the head ignores case: the name itself must be capitalised.
    rf"(?i:{alternatives(lex.PLACE_HEADS)})\s?(?:{CAPITALISED}(?:[ \-]{CAPITALISED})*|\d{{1,3}}[A-Z]?)$"
)
_PLACE_HEAD_BEFORE = re.compile(rf"(?<!\w)(?:{alternatives(lex.PLACE_HEADS)})\s+$", re.IGNORECASE)
_AT_BEFORE = re.compile(r"(?<!\w)(?:tại|ở|đến|tới|gần|rời)\s+$", re.IGNORECASE)
_CUE_BEFORE = re.compile(rf"(?<!\w)(?:{alternatives(lex.PERSON_CUES)})\s+$", re.IGNORECASE)
_VERB_AFTER = re.compile(rf"\s+(?:{alternatives(lex.PERSON_VERBS)})(?!\w)")
_AGE_AFTER = re.compile(r"\s{0,2}[(,]?\s{0,2}(?:\d{1,2} tuổi|SN \d{4}|sinh năm \d{4})")
_NEAR = 24
_PLACES = (
    set(VN_PROVINCES)
    | set(lex.COUNTRIES)
    | set(lex.FOREIGN_CITIES)
    | set(lex.DOMESTIC_PLACES)
)
_NOT_NAMES = lex.NON_ENTITY_ACRONYMS | set(lex.KNOWN_ORGS) | set(lex.ORG_ACRONYMS) | lex.LUNAR_YEARS
_PLACE_WORD_BEFORE = re.compile(
    r"(?<!\w)(?:tại|ở|đến|tới|từ|sang|về|rời|của|và|với|nước|phía|người|tiếng|quân|"
    r"do|cho|thị trường|chính phủ|quân đội|theo|giữa|bởi|,)\s+$",
    re.IGNORECASE,
)


_NEXT_CAPITALISED = re.compile(rf" {CAPITALISED}")
# "Bộ trưởng Chiến tranh Mỹ Pete Hegseth": the country, then a name.
_STATE_WORD_BEFORE = re.compile(
    r"(?<!\w)(?:nước|phía|quân|quân đội|không quân|hải quân|chính phủ|quốc hội|"
    r"tổng thống|thủ tướng|ngoại trưởng|bộ trưởng|đại sứ|ngoại giao|quốc phòng|"
    r"chiến tranh|tài chính|nội vụ|tư pháp|năng lượng|thượng viện|hạ viện|người|"
    r"nghị sĩ|đội tuyển|tuyển)\s+$",
    re.IGNORECASE,
)


def _before(text, start):
    return text[max(0, start - _NEAR) : start]


def supports_person(text: str, start: int, end: int) -> bool:
    name = text[start:end]
    words = name.split()
    if not words or name in _NOT_NAMES or name in _PLACES:
        return False
    if words[0] in lex.NOT_NAME_WORDS and not _CUE_BEFORE.search(_before(text, start)):
        return False
    if not (_ALL_CAPITALISED.match(name) or _INITIALS.match(words[-1])):
        return False
    if len(words) >= 2 and words[0] in VN_SURNAMES and len(words) <= 5:
        return not _PLACE_HEAD_BEFORE.search(_before(text, start))
    return bool(
        _CUE_BEFORE.search(_before(text, start))
        or _VERB_AFTER.match(text, end)
        or _AGE_AFTER.match(text, end)
    )


_DASH_BEFORE = re.compile(r"[-–]\s*$")
_DASH_NAME_AFTER = re.compile(rf"\s*[-–]\s*({CAPITALISED})")


def is_person_typed_as_place(text: str, start: int, end: int) -> bool:
    """The model types many defendants LOCATION. Three or four capitalised
    words starting with a surname are a person, unless a place word stands in
    front or the name is one end of a street ("Lê Văn Lương - Tố Hữu")."""
    name = text[start:end]
    words = name.split()
    if not 3 <= len(words) <= 4 or words[0] not in VN_SURNAMES or name in _PLACES:
        return False
    if not _ALL_CAPITALISED.match(name) or name.isupper():
        return False
    before = _before(text, start)
    street_end = _DASH_NAME_AFTER.match(text, end)
    return not (
        _PLACE_HEAD_BEFORE.search(before)
        or _AT_BEFORE.search(before)
        or _DASH_BEFORE.search(before)
        or (street_end and street_end.group(1) in VN_SURNAMES)
    )


def supports_location(text: str, start: int, end: int) -> bool:
    name = text[start:end]
    if name in _NOT_NAMES or name.split()[0] in lex.NOT_NAME_WORDS:
        return False
    if name[-1].isdigit() and text[end : end + 1].isdigit():
        return False  # "Quốc lộ 3" cut out of "Quốc lộ 37"
    if name in _PLACES or _HEADED_PLACE.match(name):
        return True
    if not _ALL_CAPITALISED.match(name) or name.isupper():
        return False
    before = _before(text, start)
    if _PLACE_HEAD_BEFORE.search(before):
        return True
    words = name.split()
    looks_like_person = len(words) >= 3 and words[0] in VN_SURNAMES
    return bool(_AT_BEFORE.search(before)) and not looks_like_person


_GENERIC_BODIES = {
    word.casefold() for word in (*lex.NAMED_BODIES, *lex.PLACED_BODIES, *ORGANIZATION_KEYWORDS)
} - {"đảng", "quốc hội", "chính phủ"}
_NEXT_SYLLABLE = re.compile(r" ([^\W\d_]+)")


def supports_organization(text: str, start: int, end: int) -> bool:
    """False for a bare head ("Bộ" in "Bộ phim", "Sở" in "Sở hữu", "Bệnh viện")
    and for a name cut in the middle of a word ("Viện Hàn" + "lâm")."""
    name = text[start:end]
    if name.casefold() in _GENERIC_BODIES:
        return False
    head = name.split()[0]
    if head in ("Sở", "Bộ", "Trường", "Viện", "Đảng") and follows_a_name(text, start):
        return False  # the person "Vương Sở Nhiên"
    following = _NEXT_SYLLABLE.match(text, end)
    last = name.split()[-1]
    if following and following.group(1) in lex.NAME_COMPOUNDS.get(last, "").split():
        return False
    return word_end(text, end - len(last), end) == end


def is_part_of_a_name(text: str, start: int, end: int) -> bool:
    """A one-word country that is really a given name: "Nguyễn Đăng Đức", "xã
    Khâm Đức", "anh Đức"."""
    if text[start:end] not in lex.AMBIGUOUS_COUNTRIES:
        return False
    before = _before(text, start)
    if _NEXT_CAPITALISED.match(text, end) and not _STATE_WORD_BEFORE.search(before):
        return True  # "xã Đức Minh", "Mỹ Tâm", "Pháp Vân"
    if _PLACE_WORD_BEFORE.search(before):
        return False
    if _CUE_BEFORE.search(before):
        return True
    previous = re.search(r"([^\W\d_]+)\s+$", before)
    return bool(previous and previous.group(1)[0].isupper() and text[:start].count(" ") > 1)
