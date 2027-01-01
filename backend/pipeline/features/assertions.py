"""What extraction already says happened or holds, as assertions for KIE.

Events and offices point to mention rows. Facts of a sheet carry only their structured parts: most
facts are a sentence of an article, which is never sent.
"""

import re
import unicodedata

from pipeline.entity.mention_rows import numbered

_MAX_VALUE = 200
_PARTICIPANTS = ("PERSON", "ORGANIZATION", "LOCATION")
_CLAUSE_END = re.compile(r"[,;:.!?]")
_WORD = re.compile(r"\w+")
_NEGATION_GAP = 2  # "chưa chính thức ban hành": words that may stand between a negation and its action


def _any_of(words) -> re.Pattern | None:
    """Whole words of a list from the database, longest first; None when the list is empty."""
    joined = "|".join(re.escape(word) for word in sorted(words or (), key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{joined})(?!\w)", re.IGNORECASE) if joined else None


def _clause_start(text: str, end: int) -> int:
    start = 0
    for found in _CLAUSE_END.finditer(text, 0, end):
        start = found.end()
    return start


def _written(phrase: str, text: str, words: dict):
    """Where the action is first written and meant: not inside a phrase that means something else
    ("bán phá giá"), and not negated ("chưa ban hành")."""
    excluded = _any_of(words.get("NOT_ACTION"))
    other = [m.span() for m in excluded.finditer(text)] if excluded else []
    negation = _any_of(words.get("NEGATION"))
    for found in re.finditer(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.IGNORECASE):
        if any(a <= found.start() and found.end() <= b for a, b in other):
            continue
        no = list(negation.finditer(text, _clause_start(text, found.start()), found.start())) if negation else []
        if no and len(_WORD.findall(text[no[-1].end():found.start()])) <= _NEGATION_GAP:
            continue
        return found
    return None


def _code(text: str) -> str:
    """"mức tiền" -> "MUC_TIEN": a type code is data, in the letters KIE accepts."""
    plain = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore")
    return re.sub(r"[^A-Z0-9]+", "_", plain.decode().upper()).strip("_0123456789")[:40]


def _point(role: str, row: dict) -> dict:
    return {"role": role, "mention": {key: row[key] for key in ("field", "sentence", "start", "end", "text")}}


def _voice(text: str, start: int, names: list[dict], words: dict) -> tuple[int, int] | str:
    """"active", where the passive word is, or "unclear". The passive is read only when nothing but
    names stands between its word and the action ("ông A bị Công an khởi tố"): "được phép đầu tư" and
    "bị cơ quan điều tra khởi tố" leave the roles open rather than guessed."""
    passive = _any_of(words.get("PASSIVE"))
    if passive is None:
        return "unclear"  # without the words that make a sentence passive, nothing says who did what
    markers = list(passive.finditer(text, _clause_start(text, start), start))
    if not markers:
        return "active"
    marker = markers[-1]
    between = list(text[marker.end():start])
    for name in names:
        for i in range(max(name["start"], marker.end()), min(name["end"], start)):
            between[i - marker.end()] = " "
    return "unclear" if "".join(between).strip() else (marker.start(), marker.end())


def _role(row: dict, written, voice, text: str, words: dict) -> str | None:
    before, after = row["end"] <= written.start(), row["start"] >= written.end()
    if not before and not after:
        return None
    if voice == "unclear":
        return "PARTICIPANT"
    if voice == "active":
        return "AGENT" if before else "PATIENT"
    if before:
        return "PATIENT" if row["end"] <= voice[0] else "AGENT"
    by = _any_of(words.get("PASSIVE_AGENT"))
    said = text[written.end():row["start"]].rstrip()
    return "AGENT" if by and any(m.end() == len(said) for m in by.finditer(said)) else "PARTICIPANT"


def _event(event: dict, rows: list[dict], units, phrases: dict, words: dict) -> dict | None:
    """The names beside the action, in the sentence where the action is written."""
    action = (event["action"], event["event_type"])
    field = (event.get("evidence") or [{}])[0].get("field")
    for number, unit in ((n, u) for n, u in numbered(units) if u.section == field):
        for phrase in sorted((p for p, found in phrases.items() if found == action), key=len, reverse=True):
            written = _written(phrase, unit.text, words)
            if not written:
                continue
            arguments = [{"role": "ACTION", "value": event["action"]}]
            here = [r for r in sorted(rows, key=lambda r: r["start"])
                    if (r["field"], r["sentence"]) == (field, number) and r["parent"] is None
                    and r["type"] in _PARTICIPANTS]
            voice = _voice(unit.text, written.start(), here, words)
            for row in here:
                role = "LOCATION" if row["type"] == "LOCATION" else _role(row, written, voice, unit.text, words)
                if role:
                    arguments.append(_point(role, row))
            if len(arguments) > 1:
                return {"kind": "EVENT", "type": _code(event["event_type"]), "arguments": arguments[:20]}
    return None


def _offices(rows: list[dict], units, mentions: list[dict], words: dict):
    """A person with the office written beside the name, and the organisations named in the office."""
    where = {unit.evidence_id: (unit.section, number) for number, unit in numbered(units)}
    for mention in mentions:
        place = where.get(mention.get("evidence_id"))
        if not mention.get("role_mentions") or str(mention["entity_type"]) != "PERSON" or not place:
            continue
        here = [r for r in rows if (r["field"], r["sentence"]) == place]
        person = next((r for r in here if (r["start"], r["end"]) == (mention["start"], mention["end"])), None)
        if person is None:
            continue
        for office in mention["role_mentions"]:
            # "Ông", "Anh" say how a person is addressed, not what office they hold
            if len(office["text"]) > _MAX_VALUE or office["text"].casefold() in words.get("HONORIFIC", {}):
                continue
            arguments = [_point("PERSON", person), {"role": "ROLE", "value": office["text"]}]
            arguments += [_point("ORGANIZATION", r) for r in here if r["type"] == "ORGANIZATION"
                          and office["start"] <= r["start"] and r["end"] <= office["end"]]
            yield {"kind": "RELATION", "type": "HOLDS_ROLE", "arguments": arguments[:20]}


def article_assertions(rows: list[dict], units, events: list[dict], mentions: list[dict],
                       phrases: dict, words: dict | None = None) -> list[dict]:
    """``rows`` are the mention rows sent for this article; ``phrases`` maps a written action to
    ``(action, event type)``; ``mentions`` are the sentence extractor's, with their offices;
    ``words`` is ``{kind: {word: value}}`` from KIE."""
    words = words or {}
    found = [_event(event, rows, units, phrases, words) for event in events]
    return [a for a in found if a] + list(_offices(rows, units, mentions, words))


def fact_assertions(sheet: dict) -> list[dict]:
    """The sheet's facts that have a predicate and something shorter than their sentence to say."""
    found = []
    for fact in (sheet.get("confirmed_facts") or []) + (sheet.get("single_source_facts") or []):
        kind = _code(fact.get("predicate") or "")
        arguments = [{"role": role, "value": str(fact[key])} for role, key in
                     (("SUBJECT", "subject"), ("VALUE", "value"), ("DOCUMENT_NUMBER", "document_number"))
                     if fact.get(key) and fact[key] != fact.get("sentence") and len(str(fact[key])) <= _MAX_VALUE]
        if not kind or not arguments:
            continue
        if fact.get("status"):
            arguments.append({"role": "STATUS", "value": fact["status"]})
        found.append({"kind": "FACT", "type": kind, "arguments": arguments})
    return found[:500]
