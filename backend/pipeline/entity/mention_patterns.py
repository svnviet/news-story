"""What KIE has learnt from reviewed mentions, applied to the next ones.

A pattern is data: the words before (``left``) and after (``right``) a name, how the name around
it starts (``parent_head``) and the predicted type (``inner_type``); an empty condition matches
anything. It answers with a ``type`` and, when given, a ``role``. The most specific pattern wins;
equally specific patterns that disagree leave the prediction and mark it for review. Matching is
the same as KIE's: words and punctuation marks are tokens, "^" and "$" the ends of a sentence.
"""

import logging
import re
import threading
import time
import unicodedata

logger = logging.getLogger(__name__)

_CONDITIONS = ("left", "right", "parent_head", "inner_type")
_TOKEN = re.compile(r"\w+|[^\w\s]")


def _number(token: str) -> str:
    """A pattern is about "a number" or "a year", never about the one it happened to be learnt from."""
    if not token.isdigit():
        return token
    return "_year_" if 1900 <= int(token) <= 2099 else "_number_"


def _tokens(text: str | None) -> list[str]:
    return [_number(t) for t in _TOKEN.findall(unicodedata.normalize("NFC", text or "").casefold())]


def _matches(pattern: dict, row: dict, parent: str | None) -> bool:
    before, after = _tokens(row["left"]) or ["^"], _tokens(row["right"]) or ["$"]
    left, right = _tokens(pattern.get("left")), _tokens(pattern.get("right"))
    head = _tokens(pattern.get("parent_head"))
    return (before[len(before) - len(left):] == left
            and after[:len(right)] == right
            and (not head or _tokens(parent)[:len(head)] == head)
            and (not pattern.get("inner_type") or row["type"] == pattern["inner_type"]))


def _weight(pattern: dict) -> int:
    return sum(bool(pattern.get(condition)) for condition in _CONDITIONS)


def apply(row: dict, parent: str | None, patterns) -> None:
    """Give ``row`` the answer of the patterns that match it, inside ``parent`` if it has one."""
    matching = [p for p in patterns if _matches(p, row, parent)]
    if not matching:
        return
    top = max(map(_weight, matching))
    best = [p for p in matching if _weight(p) == top]
    if len({(p.get("type"), p.get("role")) for p in best}) > 1:
        row["uncertain"] = "PATTERNS_DISAGREE"
        return
    row.update({answer: best[0][answer] for answer in ("type", "role") if best[0].get(answer)})
    row["uncertain"] = None


def inner_names(name: str, patterns) -> list[tuple[str, str]]:
    """``(inner name, type)`` where a pattern says what follows ``parent_head`` in a longer name."""
    words = list(re.finditer(r"\S+", name))
    found = []
    for pattern in patterns:
        head, kind = _tokens(pattern.get("parent_head")), pattern.get("type")
        if not head or not kind or kind == "NONE":
            continue
        for i in range(1, len(words)):
            if _tokens(name[:words[i].start()]) == head:
                rest = name[words[i].start():]
                if all(word[:1].isupper() for word in rest.split()):
                    found.append((rest, kind))
    return found


_lock = threading.Lock()
_loader = None
_cached: list[dict] = []
_expires = 0.0
TTL_SECONDS = 600


def configure(loader) -> None:
    """``loader()`` returns the active patterns; called again every ten minutes."""
    global _loader, _cached, _expires
    with _lock:
        _loader, _cached, _expires = loader, [], 0.0


def get_patterns() -> list[dict]:
    global _cached, _expires
    with _lock:
        if _loader and time.monotonic() >= _expires:
            try:
                _cached = list(_loader())
            except Exception as exc:
                logger.warning("mention patterns not read, keeping the last: %s", type(exc).__name__)
            _expires = time.monotonic() + TTL_SECONDS
        return _cached
