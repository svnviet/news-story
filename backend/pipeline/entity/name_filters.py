"""Read from the way a name is written whether it is one, and what it is doing there.

Every rule reads the article itself, so it applies only when all the places a name is written agree.
A name written only in a picture credit is still a name: it is kept, with the role ``PHOTO_CREDIT``.
A place written only inside a longer name is still that place, with the role ``PART_OF_NAME``.
Names the reviewed dictionary approves are never dropped by the single-word rules.
"""

import re

from settings.constants import VN_PROVINCES, VN_SURNAMES
from settings.entity_lexicon import COUNTRIES, NAMED_BODIES
from pipeline.preprocessing.institution_names import alternatives
from settings.constants import INSTITUTION_HEADS, PERSON_OFFICE_TITLES

# "Chủ tịch UBND tỉnh": an office of an institution, with no name in it.
_OFFICE_OF = re.compile(
    rf"^(?i:{alternatives(PERSON_OFFICE_TITLES)})\s+(?:{alternatives(INSTITUTION_HEADS)})(?!\w)")
# "(Ảnh: Công an Nghệ An)", "- Ảnh: TRẦN MAI": who made the picture, not who is in the story.
_CREDIT = re.compile(r"(?<!\w)(?:ảnh|đồ họa)\s*:\s*[^).\n]*", re.IGNORECASE)
# Degrees written before a name: "PGS.TS", "ThS.BS CKII", "NSƯT".
_DEGREES = re.compile(r"^(?:(?:PGS|GS|TS|ThS|BSCKII|BSCKI|BS|CKII|CKI|NSƯT|NSND)(?!\w)[.\s]*)+")
_SENTENCE_START = re.compile(r"(?:^|[.!?:…\"“‘'(\-–]\s*)$", re.MULTILINE)


def strip_degrees(name: str) -> str:
    return _DEGREES.sub("", name).strip() or name


def _spans(name: str, text: str) -> list[tuple[int, int]]:
    return [m.span() for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE)]


def _within(spans, outer) -> bool:
    return all(any(a <= start and end <= b for a, b in outer) for start, end in spans)


_BODY = re.compile(rf"(?:{alternatives(tuple(NAMED_BODIES) + tuple(INSTITUTION_HEADS))}) ")
_PLACES = frozenset(VN_PROVINCES) | frozenset(COUNTRIES)


def _capitalised_before(text: str, start: int) -> bool:
    """Two capitalised words right before: "Chương trình Tin Dùng |Việt Nam"."""
    words = re.split(r"[^\S\n]+", text[max(0, start - 40):start].rstrip(" "))[-2:]
    if text[start - 1:start] != " " or len(words) != 2 or " ".join(words) in _PLACES:
        return False  # "Tuyên Quang Bắc Ninh" is a list of places, not one name
    return all(w.isalpha() and w[0].isupper() for w in words)


def _brand_in_a_country(name: str) -> bool:
    """"Herbalife Việt Nam": a word no Vietnamese family name, written without accents, then a country."""
    for country in COUNTRIES:
        if name.endswith(" " + country):
            head = name[: -len(country)].split()
            return head[0].title() not in VN_SURNAMES and all(word.isascii() for word in head)
    return False


def _as_organisations(entities: list[dict], approved) -> list[dict]:
    """Ministries, bodies and brands taken for people, turned back into organisations."""
    held = {e["canonical"] for e in entities if e["type"] == "ORGANIZATION"}
    result = []
    for entity in entities:
        name = entity["canonical"]
        words = name.split()
        body = _BODY.match(name) and words[1:2] not in (["trưởng"], ["phó"]) and not _OFFICE_OF.match(name) \
            and not name.startswith(PERSON_OFFICE_TITLES)
        if entity["type"] == "PERSON" and name not in approved and (body or _brand_in_a_country(name)):
            if name in held:
                continue
            held.add(name)
            entity = {**entity, "type": "ORGANIZATION"}
        result.append(entity)
    return result


def keep_names(entities: list[dict], text: str, approved=()) -> list[dict]:
    """``entities`` without the names ``text`` shows to be noise, picture credits marked with a
    ``role``. Places pass untouched: many reach the list under another spelling than the article's."""
    credits = [m.span() for m in _CREDIT.finditer(text)]
    entities = _as_organisations(entities, approved)
    organisations = {e["canonical"] for e in entities if e["type"] == "ORGANIZATION"}
    spans = {name: _spans(name, text) for name in organisations}
    people = [s for e in entities if e["type"] == "PERSON" and " " in e["canonical"]
              and not _OFFICE_OF.match(e["canonical"]) for s in _spans(e["canonical"], text)]
    kept = []
    for entity in entities:
        kind, name = entity["type"], entity["canonical"]
        if kind == "LOCATION":
            # "Đức" in "Nguyễn Đức Tâm" is part of a person's name, not the country.
            written = _spans(name, text)
            inner = [s for s in people if s[1] - s[0] > len(name)]
            if written and inner and _within(written, inner):
                continue
        elif kind == "PERSON" and _OFFICE_OF.match(name):
            continue
        if kind == "LOCATION":
            written = _spans(name, text)
            longer = [s for other in organisations if other != name for s in spans[other]
                      if s[1] - s[0] > len(name)]
            if written and all(_capitalised_before(text, a) or _within([(a, b)], longer) for a, b in written):
                entity = {**entity, "role": "PART_OF_NAME"}
        if kind == "LOCATION" or name in approved:
            kept.append(entity)
            continue
        found = spans.get(name) or _spans(name, text)
        if not found:
            # Written nowhere as one piece: two lines glued together, unless the dictionary renamed it.
            if "entity_dictionary" not in entity.get("methods", ()):
                continue
        elif kind == "PERSON":
            if name in organisations:
                continue
            written = [text[a:b] for a, b in found]
            if " " not in name and (
                all(len(w) > 1 and w.isupper() for w in written)  # "DHL", "ESA"
                or all(_SENTENCE_START.search(text[:a]) for a, _ in found)  # "Bằng", "Đợt"
            ):
                continue
        elif kind == "ORGANIZATION":
            longer = [s for other in organisations if other != name and _spans(name, other)
                      for s in spans[other]]
            if longer and _within(found, longer):
                continue
        if found and credits and _within(found, credits):
            entity = {**entity, "role": "PHOTO_CREDIT"}
        kept.append(entity)
    return kept
