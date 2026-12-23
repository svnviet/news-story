"""Is the capitalised word after an office title an institution, not a person?

"Giám đốc Công ty ABC", "Phó Chủ tịch UBND tỉnh", "Bí thư Tỉnh ủy": a rule that
reads "title + capitalised words" as "title + name" yields people called
"Công", "UBND" and "Tỉnh". Shared by both person extractors
(preprocessing/entity_extractor.py and pipeline/entity).
"""

import re

from settings.constants import INSTITUTION_HEADS, PERSON_OFFICE_TITLES, VN_PROVINCES
from settings.entity_lexicon import COUNTRIES


def alternatives(words) -> str:
    """Regex alternation, longest first so "Tổng cục" wins over "Tổng"."""
    return "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))


_AFTER_OFFICE_TITLE = re.compile(
    rf"(?<!\w)(?:{alternatives(PERSON_OFFICE_TITLES)})\s+$", re.IGNORECASE
)
_INSTITUTION_START = re.compile(rf"(?:{alternatives(INSTITUTION_HEADS)})(?!\w)")
_LOOKBEHIND_CHARS = 24  # longer than any office title plus spacing


# "Hồ Chí Minh" after a title is the man, not the city.
_PLACE_START = re.compile(
    rf"(?:{alternatives(set(VN_PROVINCES) - {'Hồ Chí Minh'} | set(COUNTRIES) - {'Anh', 'Đức', 'Nga', 'Mỹ', 'Ý', 'Áo', 'Lào', 'Pháp', 'Úc', 'Nhật'})})(?!\w)\s*"
)


def name_start_after_place(text: str, start: int) -> int:
    """Skip the place an office governs: "Chủ tịch Trung Quốc |Tập Cận Bình".
    Returns ``start`` unchanged when no office title comes before it."""
    place = _PLACE_START.match(text, start)
    if place and _AFTER_OFFICE_TITLE.search(text[max(0, start - _LOOKBEHIND_CHARS) : start]):
        return place.end()
    return start


def is_institution_after_title(text: str, start: int) -> bool:
    """True when an institution name starts at ``start`` right after an office
    title. Personal titles (Ông, Đại tá...) never count: a name follows those."""
    return bool(
        _INSTITUTION_START.match(text, start)
        and _AFTER_OFFICE_TITLE.search(text[max(0, start - _LOOKBEHIND_CHARS) : start])
    )
