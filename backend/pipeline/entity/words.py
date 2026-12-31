"""The words extraction reads, kept by KIE: ``{kind: {word: value}}``, read again every ten minutes.

A kind KIE holds nothing of is left to what story-api did before it asked.
"""

import logging
import threading
import time
import unicodedata

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_loader = None
_cached: dict[str, dict[str, str]] = {}
_expires = 0.0
TTL_SECONDS = 600


def configure(loader) -> None:
    """``loader()`` returns rows of ``kind``, ``word`` and ``value``."""
    global _loader, _cached, _expires
    with _lock:
        _loader, _cached, _expires = loader, {}, 0.0


def get_words() -> dict[str, dict[str, str]]:
    global _cached, _expires
    with _lock:
        if _loader and time.monotonic() >= _expires:
            try:
                found: dict[str, dict[str, str]] = {}
                for row in _loader():
                    word = unicodedata.normalize("NFC", row["word"]).casefold()
                    found.setdefault(row["kind"], {})[word] = row.get("value") or ""
                _cached = found
            except Exception as exc:
                logger.warning("words not read, keeping the last: %s", type(exc).__name__)
            _expires = time.monotonic() + TTL_SECONDS
        return _cached


def actions(fallback: dict) -> dict:
    """``{written action: (action, event type)}``."""
    kept = {word: tuple(value.split(":", 1)) for word, value in get_words().get("ACTION", {}).items()
            if ":" in value}
    return kept or fallback
