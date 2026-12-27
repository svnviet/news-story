"""The growing entity dictionary, applied after every extractor.

Rules find candidate names; this module corrects them with what has been
reviewed: approved terms (found whole, longest first), aliases, rejected terms
and a few static rules for known junk. Terms live in the ``entity_dictionary``
collection, so adding a word needs no code change or deploy. Without a
database (tests, tools) only the seed terms and static rules apply.
"""

import logging
import re
import threading
import time
import unicodedata

from settings.constants import VN_PROVINCES, VN_SURNAMES
from settings.entity_lexicon import COUNTRIES
from settings.entity_seed import (
    GENERIC_ORGANIZATIONS,
    JUNK_NAMES,
    LOCATION_ALIASES,
    NOT_PEOPLE,
    ORGANIZATION_TAIL_WORDS,
    SEED_TERMS,
)

logger = logging.getLogger(__name__)

TYPES = ("PERSON", "ORGANIZATION", "LOCATION")
_WORD = re.compile(r"[\wÀ-ỹ]+(?:[./&-][\wÀ-ỹ]+)*")


def words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFC", text or ""))


def _contains(outer: list[str], inner: list[str]) -> bool:
    size = len(inner)
    return any(outer[i : i + size] == inner for i in range(len(outer) - size + 1))


class Vocabulary:
    def __init__(self, records=()):
        self.approved: dict[str, tuple[str, str]] = {}  # surface -> (type, canonical)
        self.rejected: set[tuple[str, str]] = set()  # (type, surface)
        # Reviewed records come last so that they override the seed.
        for record in [*SEED_TERMS, *records]:
            name, kind = record["name"], record["type"]
            status = record.get("status", "approved")
            if status == "approved":
                self.approved[name] = (kind, record.get("canonical") or name)
                self.rejected.discard((kind, name))
            elif status == "rejected":
                self.rejected.add((kind, name))
                if self.approved.get(name, ("",))[0] == kind:
                    del self.approved[name]
        self._index: dict[str, list[tuple[list[str], str]]] = {}
        for surface in self.approved:
            tokens = words(surface)
            if tokens:
                self._index.setdefault(tokens[0], []).append((tokens, surface))
        for entries in self._index.values():
            entries.sort(key=lambda entry: -len(entry[0]))

    def find(self, text: str) -> list[str]:
        """Approved terms in ``text``, longest match first, without overlaps."""
        tokens, found, i = words(text), [], 0
        while i < len(tokens):
            for term, surface in self._index.get(tokens[i], ()):
                if tokens[i : i + len(term)] == term:
                    found.append(surface)
                    i += len(term)
                    break
            else:
                i += 1
        return found

    def apply(self, text: str, names: dict[str, list[str]]) -> dict[str, list[str]]:
        """Corrected copy of ``{type: [name, ...]}`` extracted from ``text``."""
        matched = self.find(text)
        matched_words = [words(surface) for surface in matched]
        result = {kind: [] for kind in names}
        for surface in matched:
            kind, canonical = self.approved[surface]
            if kind in result:
                result[kind].append(canonical)
        for kind, values in names.items():
            for value in values:
                cleaned = self._clean(kind, value, matched, matched_words)
                if cleaned:
                    result[kind].append(cleaned)
        return {kind: list(dict.fromkeys(values)) for kind, values in result.items()}

    def _clean(self, kind, value, matched, matched_words) -> str | None:
        name = unicodedata.normalize("NFC", value or "").strip(" ,.;:-–\"'“”()")
        if kind == "ORGANIZATION":
            parts = name.split()
            while len(parts) > 1 and parts[-1] in ORGANIZATION_TAIL_WORDS:
                parts.pop()
            name = " ".join(parts)
        if not name or name in JUNK_NAMES or (kind, name) in self.rejected:
            return None
        known = self.approved.get(name)
        if known:
            # A term approved under another type wins over the extractor.
            return known[1] if known[0] == kind else None
        tokens = words(name)
        for surface, term in zip(matched, matched_words):
            term_kind = self.approved[surface][0]
            # A piece of a longer term found in the same text: "Bộ Ngoại".
            if len(tokens) < len(term) and _contains(term, tokens):
                return None
            # The term with the next words glued on: "Quốc hội Trần Thanh Mẫn".
            rest = tokens[len(term) :]
            if (
                kind == term_kind == "ORGANIZATION"
                and tokens[: len(term)] == term
                and len(rest) > 1
                and rest[0] in VN_SURNAMES
            ):
                return self.approved[surface][1]
        if kind == "ORGANIZATION" and name in GENERIC_ORGANIZATIONS:
            return None
        if kind == "LOCATION":
            return LOCATION_ALIASES.get(name, name)
        if kind == "PERSON":
            # A single given name is real ("Ông Công"); these words are not.
            if name in NOT_PEOPLE or name in COUNTRIES:
                return None
            if name != "Hồ Chí Minh" and (name in VN_PROVINCES or name in LOCATION_ALIASES):
                return None
            if name.split()[0] in GENERIC_ORGANIZATIONS:
                return None
        return name


_lock = threading.Lock()
_loader = None
_cached: Vocabulary | None = None
_expires = 0.0
TTL_SECONDS = 600


def configure(loader) -> None:
    """``loader()`` returns the reviewed records; called again every ten minutes."""
    global _loader, _cached
    with _lock:
        _loader, _cached = loader, None


def get_vocabulary() -> Vocabulary:
    global _cached, _expires
    with _lock:
        if _cached is None or (_loader and time.monotonic() >= _expires):
            try:
                _cached = Vocabulary(_loader() if _loader else ())
            except Exception:
                logger.exception("entity dictionary not loaded; keeping the last one")
                _cached = _cached or Vocabulary()
            _expires = time.monotonic() + TTL_SECONDS
        return _cached
