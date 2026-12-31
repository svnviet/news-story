"""What extraction already says happened or holds, as assertions for KIE.

Events and offices point to mention rows. Facts of a sheet carry only their structured parts: most
facts are a sentence of an article, which is never sent.
"""

import re
import unicodedata

_MAX_VALUE = 200
_PARTICIPANTS = ("PERSON", "ORGANIZATION", "LOCATION")


def _code(text: str) -> str:
    """"mức tiền" -> "MUC_TIEN": a type code is data, in the letters KIE accepts."""
    plain = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore")
    return re.sub(r"[^A-Z0-9]+", "_", plain.decode().upper()).strip("_0123456789")[:40]


def _point(role: str, row: dict) -> dict:
    return {"role": role, "mention": {key: row[key] for key in ("field", "sentence", "start", "end", "text")}}


def _event(event: dict, rows: list[dict], units, phrases: dict) -> dict | None:
    """The names beside the action, in the sentence where the action is written."""
    action = (event["action"], event["event_type"])
    field = (event.get("evidence") or [{}])[0].get("field")
    for unit in (u for u in units if u.section == field):
        for phrase in sorted((p for p, found in phrases.items() if found == action), key=len, reverse=True):
            written = re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", unit.text, re.IGNORECASE)
            if not written:
                continue
            arguments = [{"role": "ACTION", "value": event["action"]}]
            for row in sorted(rows, key=lambda r: r["start"]):
                if ((row["field"], row["sentence"]) != (field, unit.sentence_index) or row["parent"] is not None
                        or row["type"] not in _PARTICIPANTS):
                    continue
                if row["type"] == "LOCATION":
                    arguments.append(_point("LOCATION", row))
                elif row["end"] <= written.start():
                    arguments.append(_point("SUBJECT", row))
                elif row["start"] >= written.end():
                    arguments.append(_point("OBJECT", row))
            if len(arguments) > 1:
                return {"kind": "EVENT", "type": _code(event["event_type"]), "arguments": arguments[:20]}
    return None


def _offices(rows: list[dict], units, mentions: list[dict]):
    """A person with the office written beside the name, and the organisations named in the office."""
    where = {unit.evidence_id: (unit.section, unit.sentence_index) for unit in units}
    for mention in mentions:
        place = where.get(mention.get("evidence_id"))
        if not mention.get("role_mentions") or str(mention["entity_type"]) != "PERSON" or not place:
            continue
        here = [r for r in rows if (r["field"], r["sentence"]) == place]
        person = next((r for r in here if (r["start"], r["end"]) == (mention["start"], mention["end"])), None)
        if person is None:
            continue
        for office in mention["role_mentions"]:
            if len(office["text"]) > _MAX_VALUE:
                continue
            arguments = [_point("PERSON", person), {"role": "ROLE", "value": office["text"]}]
            arguments += [_point("ORGANIZATION", r) for r in here if r["type"] == "ORGANIZATION"
                          and office["start"] <= r["start"] and r["end"] <= office["end"]]
            yield {"kind": "RELATION", "type": "HOLDS_ROLE", "arguments": arguments[:20]}


def article_assertions(rows: list[dict], units, events: list[dict], mentions: list[dict],
                       phrases: dict) -> list[dict]:
    """``rows`` are the mention rows sent for this article; ``phrases`` maps a written action to
    ``(action, event type)``; ``mentions`` are the sentence extractor's, with their offices."""
    found = [_event(event, rows, units, phrases) for event in events]
    return [a for a in found if a] + list(_offices(rows, units, mentions))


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
