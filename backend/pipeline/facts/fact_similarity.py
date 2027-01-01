"""When two fact sentences say the same thing.

Three rules, in this order:

1. Names are read as reviewed: KIE's and the local dictionary's aliases become
   the canonical name ("Bộ GDĐT" -> "Bộ Giáo dục và Đào tạo").
2. Each side having a figure the other contradicts is a veto ("711 mã" /
   "712 mã"). Dates, ages and birth years are not figures, and a rounded value
   matches its precise one ("665" / "665,6").
3. Otherwise they are one fact when their words overlap enough (Jaccard), or
   when nearly all of the shorter sentence is inside the longer one.
"""

import re
from functools import lru_cache

from pipeline.entity.vocabulary import get_vocabulary

JACCARD_THRESHOLD = 0.65
CONTAINMENT_THRESHOLD = 0.80
# A very short sentence is "contained" in too much to count as a restatement.
MIN_CONTAINED_TOKENS = 8

_NOT_FIGURES = re.compile(
    r"(?<![\d/])\d{1,2}/\d{1,2}(?:/\d{2,4})?(?!\d)|\d{1,2}-\d{1,2}-\d{4}"
    r"|(?:ngày|sáng|trưa|chiều|tối|đêm)\s+\d{1,2}(?:[./\-]\d{1,4}){0,5}"
    r"|tháng\s+\d{1,2}(?:/\d{4})?|năm\s+\d{4}|\bsn\s+\d{4}|\d{1,3}\s+tuổi",
    re.IGNORECASE,
)
_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+(?!\d)")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


@lru_cache(maxsize=4)
def _alias_pattern(vocabulary):
    forms = {canonical: canonical for _, canonical in vocabulary.approved.values()}
    forms.update({surface: canonical for surface, (_, canonical) in vocabulary.approved.items()})
    if not forms:
        return None, forms
    # Longest first, canonical names included, so a short alias never rewrites part of a full name.
    alternatives = "|".join(map(re.escape, sorted(forms, key=len, reverse=True)))
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)"), forms


def canonical_names(sentence: str) -> str:
    pattern, forms = _alias_pattern(get_vocabulary())
    return pattern.sub(lambda match: forms[match.group()], sentence) if pattern else sentence


def figures(sentence: str) -> frozenset[str]:
    text = _NOT_FIGURES.sub(" ", sentence)
    text = _THOUSANDS.sub(lambda match: match.group().replace(".", ""), text)
    return frozenset(number.replace(",", ".") for number in _NUMBER.findall(text))


def _same_value(a: str, b: str) -> bool:
    precise, rough = (a, b) if len(a.partition(".")[2]) >= len(b.partition(".")[2]) else (b, a)
    places = len(rough.partition(".")[2])
    if places == len(precise.partition(".")[2]):
        return float(a) == float(b)
    step = 10**-places
    # Rounded or cut off: 599,12 -> 599, 665,6 -> 665 or 666.
    return 0 <= float(precise) - float(rough) < step or abs(float(precise) - float(rough)) <= step / 2


def figures_conflict(left: frozenset[str], right: frozenset[str]) -> bool:
    def unmatched(these, those):
        return any(not any(_same_value(a, b) for b in those) for a in these)

    return unmatched(left, right) and unmatched(right, left)


def same_wording(left: set[str], right: set[str]) -> bool:
    shared, smaller = len(left & right), min(len(left), len(right))
    if not smaller:
        return False
    if shared / len(left | right) >= JACCARD_THRESHOLD:
        return True
    return smaller >= MIN_CONTAINED_TOKENS and shared / smaller >= CONTAINMENT_THRESHOLD
