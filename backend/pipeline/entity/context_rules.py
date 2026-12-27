"""Words whose meaning depends on their neighbours ("Anh": Britain or a pronoun).

The reader is fixed; senses, conditions and word lists are data
(``entity_context_*`` collections). The rule with the most conditions wins, and
on a tie "other" wins. Without ``configure`` nothing changes and nothing is
recorded. Every decision is counted per (word, neighbours) so that unsettled
and frequent contexts can be reviewed.
"""

import logging
import random
import re
import threading
import time
import unicodedata

logger = logging.getLogger(__name__)

COUNTRY, OTHER = "country", "other"
_TTL_SECONDS = 600
_FLUSH_SIZE = 200
_FLUSH_SECONDS = 60
# A rule this reliable (lower bound of its precision) is only spot-checked.
TRUSTED = 0.85
_SPOT_CHECK = 0.02
_MAX_TEXT = 600


def _in(value: str, names, classes: dict) -> bool:
    names = classes.get(names, []) if isinstance(names, str) else names
    return value.casefold() in {n.casefold() for n in names}


def _listed_with(c, name, classes):
    return any(
        re.search(rf"(?<!\w){re.escape(n)}\s*(,|và)\s*$", c["before"])
        or re.match(rf"\s*(,|và)\s*{re.escape(n)}(?!\w)", c["after"])
        for n in classes.get(name, [])
    )


CONDITIONS = {
    "lowercase": lambda c, v, k: c["word"].islower(),
    "capitalised": lambda c, v, k: c["word"][:1].isupper(),
    "prev_in": lambda c, v, k: _in(c["prev"], v, k),
    "next_in": lambda c, v, k: _in(c["next"], v, k),
    "prev_word": lambda c, v, k: bool(re.search(rf"(?<!\w){re.escape(v)}\W*$", c["before"])),
    "next_word": lambda c, v, k: c["next"] == v,
    "after_dash": lambda c, v, k: bool(re.search(r"[-–]\s*$", c["before"])),
    "prev_capitalised": lambda c, v, k: c["prev"][:1].isupper(),
    "next_capitalised": lambda c, v, k: c["next"][:1].isupper(),
    "prev_word_is_lowercase_or_none": lambda c, v, k: not c["prev"][:1].isupper(),
    "sentence_start": lambda c, v, k: not c["before"].strip(),
    "in_list_after": lambda c, v, k: bool(re.search(rf"{re.escape(v)}[^.;]*,\s*$", c["before"])),
    "in_brackets": lambda c, v, k: c["before"].rstrip().endswith("(") and c["after"].lstrip().startswith(")"),
    "listed_with": _listed_with,
}


def context(text: str, start: int, length: int) -> dict:
    before, word, after = text[:start], text[start:start + length], text[start + length:]
    prev = re.search(r"(\w+)[ \t]+$", before)  # same phrase only
    nxt = re.match(r"[ \t]+(\w+)", after)
    return {"word": word, "before": before, "after": after,
            "prev": prev.group(1) if prev else "", "next": nxt.group(1) if nxt else ""}


class RuleSet:
    def __init__(self, data: dict | None = None):
        data = data or {}
        self.classes = data.get("classes") or {}
        self.words = data.get("words") or {}

    def decide(self, word: str, text: str, start: int) -> tuple[str, str | None, dict]:
        """(sense, id of the deciding rule or None for the default, context)."""
        entry, c = self.words[word], context(text, start, len(word))
        hits = [
            rule for rule in entry["rules"]
            if rule.get("status", "active") == "active" and rule["when"]
            and all(name in CONDITIONS and CONDITIONS[name](c, value, self.classes)
                    for name, value in rule["when"].items())
        ]
        if not hits:
            return entry["default"], None, c
        best = max(hits, key=lambda r: (len(r["when"]), r["sense"] == OTHER))
        return best["sense"], best["id"], c


_lock = threading.Lock()
_loader = _writer = None
_rules = RuleSet()
_loaded_at = 0.0
_buffer: dict[str, dict] = {}
_flushed_at = time.monotonic()


def configure(loader, writer=None) -> None:
    """``loader()`` returns ``{classes, words}``; ``writer(cases)`` stores them."""
    global _loader, _writer, _rules, _loaded_at
    with _lock:
        _loader, _writer, _rules, _loaded_at = loader, writer, RuleSet(), 0.0
        _buffer.clear()


def _current() -> RuleSet:
    global _rules, _loaded_at
    if _loader is None or time.monotonic() - _loaded_at < _TTL_SECONDS:
        return _rules
    with _lock:
        if time.monotonic() - _loaded_at >= _TTL_SECONDS:
            try:
                _rules = RuleSet(_loader())
            except Exception as exc:  # extraction must not depend on this
                logger.warning("context rules not loaded: %s", type(exc).__name__)
            _loaded_at = time.monotonic()
    return _rules


def case_key(word: str, c: dict) -> str:
    return "|".join((word, c["prev"].casefold(), c["word"], c["next"].casefold()))


def _record(rules: RuleSet, word, text, start, sense, rule_id, c) -> None:
    if _writer is None:
        return
    rule = next((r for r in rules.words[word]["rules"] if r["id"] == rule_id), None)
    review = rule is None or rule.get("trust", 0) < TRUSTED or random.random() < _SPOT_CHECK
    left = max(0, start - _MAX_TEXT // 2)
    with _lock:
        record = _buffer.setdefault(case_key(word, c), {
            "key": case_key(word, c), "word": word, "text": text[left:left + _MAX_TEXT],
            "start": start - left, "guess": sense, "rule": rule_id, "seen": 0, "review": False,
        })
        record["seen"] += 1
        record["review"] = record["review"] or review
        due = len(_buffer) >= _FLUSH_SIZE or time.monotonic() - _flushed_at >= _FLUSH_SECONDS
    if due:
        flush()


def flush() -> None:
    global _flushed_at
    with _lock:
        records, writer = list(_buffer.values()), _writer
        _buffer.clear()
        _flushed_at = time.monotonic()
    if not records or writer is None:
        return
    try:
        writer(records)
    except Exception as exc:
        logger.warning("context cases not stored: %s", type(exc).__name__)


def country_words() -> dict:
    """``{canonical country name: word}`` for the words that have rules."""
    return {entry["canonical"]: word for word, entry in _current().words.items()}


def is_country(word: str, text: str, start: int) -> bool:
    rules = _current()
    if word not in rules.words:
        return True
    sense, rule_id, c = rules.decide(word, text, start)
    _record(rules, word, text, start, sense, rule_id, c)
    return sense == COUNTRY


def mentions_country(canonical: str, text: str, names=()) -> bool:
    """False only when the ambiguous word occurs, never means the country, and
    no other name of that country (``names``) is in the text."""
    word = country_words().get(canonical)
    if not word:
        return True
    text = unicodedata.normalize("NFC", text)
    if any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I)
           for name in names if name.casefold() != word):
        return True
    answers = [is_country(word, text, m.start())
               for m in re.finditer(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.I)]
    return not answers or any(answers)
