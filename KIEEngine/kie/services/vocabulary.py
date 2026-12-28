"""1. Vocabulary Intelligence: phrases, their spellings, sightings and meanings."""

from .text import key, normalize

STATUSES = ("candidate", "approved", "rejected")


class VocabularyService:
    def __init__(self, repository):
        self.repository = repository

    def add(self, text: str, variants=(), status="candidate") -> bool:
        if status not in STATUSES:
            raise ValueError(f"unknown status: {status}")
        text = normalize(text)
        if not text:
            raise ValueError("empty phrase")
        forms = [(normalize(v), key(v)) for v in variants if normalize(v)]
        return self.repository.add(key(text), text, forms, status)

    def observe(self, text: str, sentence: str, start: int, document_id: str | None = None) -> None:
        """One sighting: ``text`` stands at ``start`` in ``sentence``."""
        end = start + len(text)
        if not normalize(text) or start < 0 or sentence[start:end] != text:
            raise ValueError("the phrase is not at that position of the sentence")
        self.repository.observe(key(text), normalize(text), sentence, start, end, document_id)

    def express(self, text: str, concept_id: str) -> None:
        """Record that a phrase can express a concept; it may express several."""
        if not self.repository.link(key(text), concept_id):
            raise ValueError("unknown phrase")

    def lookup(self, text: str) -> dict | None:
        return self.repository.find(key(text))

    def search(self, query: str, limit: int = 20) -> list[dict]:
        """Spelling likeness only; it says nothing about meaning."""
        return self.repository.search(key(query), max(1, min(limit, 100)))
