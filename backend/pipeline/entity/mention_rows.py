"""One article's names as mention rows: where each is written, as what, inside which longer name.

A name may sit inside a name that sits inside another: ``parent`` is the nearest one. Names inside
a longer name that extraction does not list (a person in a school's name, a reviewed name, a word
of a person's name) are added here only, never to the article's entities. ``uncertain`` says why a
row should be reviewed.
"""

import re

from pipeline.entity import mention_patterns
from pipeline.preprocessing.institution_names import alternatives
from settings.constants import PERSON_OFFICE_TITLES, VN_PROVINCES, VN_SURNAMES
from settings.entity_lexicon import COUNTRIES

SUBJECT, PART_OF_NAME, NOT_A_NAME = "SUBJECT", "PART_OF_NAME", "NONE"
_PLACES = frozenset(VN_PROVINCES) | frozenset(COUNTRIES)
_WORD = re.compile(r"\w+")
_TITLED = re.compile(rf"(?i:{alternatives(PERSON_OFFICE_TITLES)})(?!\w)")
_CONTEXT_WORDS = 3


def _find(form: str, text: str) -> list[tuple[int, int]]:
    return [m.span() for m in re.finditer(rf"(?<!\w){re.escape(form)}(?!\w)", text)]


def _listed(entities: list[dict], text: str) -> list[dict]:
    found = []
    for entity in entities:
        forms = sorted({entity["canonical"], entity.get("text") or entity["canonical"]}, key=len, reverse=True)
        for form in forms:
            spans = _find(form, text)
            found += [{"start": a, "end": b, "text": form, "type": entity["type"], "role": entity.get("role")}
                      for a, b in spans]
            if spans:
                break
    return found


def _person_at_end(name: str) -> str | None:
    """"Nguyễn Trãi" of "Trường THPT Nguyễn Trãi": a surname and the capitalised words that end a name."""
    words = list(_WORD.finditer(name))
    for i in range(max(1, len(words) - 4), len(words) - 1):
        tail = [w.group() for w in words[i:]]
        written = name[words[i].start():]
        if (tail[0] in VN_SURNAMES and all(w[0].isupper() and not w.isupper() for w in tail)
                and not any(written.startswith(place) for place in _PLACES)):
            return written
    return None


def _inside(holder: dict, approved: dict, patterns):
    """``(start, end, type)`` of names written inside ``holder`` that may not be entities."""
    name = holder["text"]
    if holder["type"] == "PERSON":
        for place in _PLACES:  # a word of the name, not the country or province
            yield from ((a, b, NOT_A_NAME) for a, b in _find(place, name))
        return
    if holder["type"] != "ORGANIZATION":
        return
    for surface, (kind, _) in approved.items():
        if surface in name:
            yield from ((a, b, kind) for a, b in _find(surface, name))
    for surface, kind in mention_patterns.inner_names(name, patterns):
        yield from ((a, b, kind) for a, b in _find(surface, name))
    person = _person_at_end(name)
    if person:
        yield len(name) - len(person), len(name), "PERSON"


def _with_inner(found: list[dict], text: str, approved: dict, patterns) -> list[dict]:
    taken = {(f["start"], f["end"]) for f in found}
    queue = list(found)
    while queue:  # an added name may itself hold another
        holder = queue.pop()
        for a, b, kind in _inside(holder, approved, patterns):
            start, end = holder["start"] + a, holder["start"] + b
            if (start, end) in taken or end - start >= holder["end"] - holder["start"]:
                continue
            taken.add((start, end))
            added = {"start": start, "end": end, "text": text[start:end], "type": kind, "role": None}
            found.append(added)
            queue.append(added)
    return found


def _context(text: str, start: int, end: int) -> dict:
    """The words just before and after a name, punctuation kept ("Ảnh:")."""
    before, after = list(_WORD.finditer(text[:start])), list(_WORD.finditer(text[end:]))
    cut = before[-_CONTEXT_WORDS].start() if len(before) >= _CONTEXT_WORDS else 0
    stop = end + after[_CONTEXT_WORDS - 1].end() if len(after) >= _CONTEXT_WORDS else len(text)
    return {"left": text[cut:start].strip()[-80:], "right": text[end:stop].strip()[:80]}


def _word_of_a_name(row: dict, holder: dict) -> bool:
    """A place, or one word, inside a name that is nothing but a person's name ("Đức" in "Đức Tâm")."""
    if holder["type"] == NOT_A_NAME:
        return True
    return (holder["type"] == "PERSON" and not _TITLED.match(holder["text"])
            and (row["type"] in ("LOCATION", NOT_A_NAME) or " " not in row["text"] and row["type"] == "PERSON"))


def _unit_rows(entities, text: str, approved: dict, patterns) -> list[dict]:
    found = _with_inner(_listed(entities, text), text, approved, patterns)
    spans = [(f["start"], f["end"]) for f in found]
    # longest first, so that a name is there before the names written inside it
    found.sort(key=lambda f: (f["start"] - f["end"], f["start"]))
    for index, row in enumerate(found):
        length = row["end"] - row["start"]
        holders = [(h["end"] - h["start"], i) for i, h in enumerate(found[:index])
                   if h["start"] <= row["start"] and row["end"] <= h["end"] and h["end"] - h["start"] > length]
        row["parent"] = min(holders)[1] if holders else None
        parent = None if row["parent"] is None else found[row["parent"]]
        doubt = None
        if parent:
            row["role"] = PART_OF_NAME
            if _word_of_a_name(row, parent):
                row["type"] = NOT_A_NAME
            elif parent["type"] == "PERSON" or (
                    parent["type"] == "ORGANIZATION" and row["type"] == "PERSON" and row["text"] not in approved):
                doubt = "INNER_NAME"  # a person a school is named after, or a "person" that is not only a name
        elif row["role"] == PART_OF_NAME:
            doubt = "CAPITALS_ONLY"  # no longer name was extracted, only its capitals suggest one
        if spans.count((row["start"], row["end"])) > 1:
            doubt = "TWO_TYPES"
        row.update(role=row["role"] or SUBJECT, uncertain=doubt, **_context(text, row["start"], row["end"]))
        mention_patterns.apply(row, parent and parent["text"], patterns)
    return found


def numbered(units):
    """``(number, unit)``: the number that, with the section, names a unit of the article. A unit's
    own ``sentence_index`` starts again in each paragraph and is shared by the chunks of a sentence."""
    seen: dict[str, int] = {}
    for unit in units:
        seen[unit.section] = seen.get(unit.section, -1) + 1
        yield seen[unit.section], unit


def mention_rows(entities: list[dict], units, approved: dict | None = None, patterns=()) -> list[dict]:
    """``entities`` of the article and its evidence ``units``; ``parent`` indexes an earlier row.
    ``approved`` is ``{name: (type, canonical)}``, ``patterns`` what KIE has learnt from reviews."""
    rows = []
    for number, unit in numbered(units):
        base = len(rows)
        for row in _unit_rows(entities, unit.text, approved or {}, patterns):
            parent = None if row["parent"] is None else base + row["parent"]
            rows.append({"field": unit.section, "sentence": number, **row, "parent": parent})
    return rows
