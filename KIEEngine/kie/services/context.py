"""2. Context Intelligence: how a word is used and how its senses are told apart."""

from .text import key


class ContextService:
    def __init__(self, repository):
        self.repository = repository

    def describe(self, word: str, examples: int = 10) -> dict | None:
        word = key(word)
        entry = self.repository.word(word)
        if not entry:
            return None
        return {**entry, "rules": self.repository.rules_for(word),
                "examples": self.repository.examples(word, examples)}
