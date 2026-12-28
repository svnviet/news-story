"""6. Knowledge Retrieval: the approved knowledge that concerns one text, so a
caller never has to load the whole store."""

import re
import time

from .text import key, normalize

_MAX_WORDS = 10


class RetrievalService:
    def __init__(self, vocabulary_repository, entity_repository, ttl_seconds: int = 600):
        self.vocabulary, self.entities = vocabulary_repository, entity_repository
        self.ttl, self._loaded_at, self._index = ttl_seconds, None, ({}, {})

    def _load(self):
        if self._loaded_at is not None and time.monotonic() - self._loaded_at < self.ttl:
            return self._index
        terms, names = {}, {}
        for term in self.vocabulary.approved():
            # only verified meanings are served; there may be several
            entry = {"text": term["text"],
                     "concepts": [c for c in term["concepts"] if c["status"] == "VERIFIED"]}
            for form in [term["text"], *term.get("variants", [])]:
                terms[key(form)] = entry
        for row in self.entities.approved():  # names match with their capitals
            names.setdefault(row["name"], []).append(
                {"type": row["type"], "canonical": row.get("canonical") or row["name"]})
        self._index, self._loaded_at = (terms, names), time.monotonic()
        return self._index

    def retrieve(self, text: str) -> dict:
        """Longest match first; a matched span is not matched again."""
        terms, names = self._load()
        text = normalize(text)
        words = list(re.finditer(r"[\w&.\-]*\w", text))
        found_terms, found_names, at = {}, {}, 0
        while at < len(words):
            for size in range(min(_MAX_WORDS, len(words) - at), 0, -1):
                span = text[words[at].start():words[at + size - 1].end()]
                if span in names:
                    found_names[span] = names[span]
                elif key(span) in terms:
                    found_terms[terms[key(span)]["text"]] = terms[key(span)]
                else:
                    continue
                at += size
                break
            else:
                at += 1
        return {"terms": list(found_terms.values()),
                "entities": [{"name": name, **row} for name, rows in found_names.items() for row in rows]}
