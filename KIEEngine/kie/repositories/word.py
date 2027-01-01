"""The words the extractor reads (table ``nlp.word``)."""

import unicodedata


class WordRepository:
    def __init__(self, db):
        self.db = db

    def active(self) -> list[dict]:
        return self.db.all("SELECT kind, word, value FROM nlp.word WHERE status = 'active' ORDER BY kind, word")

    def add(self, words: list[dict]) -> int:
        """How many are new. A word already there, disabled or not, is left as it is."""
        added = 0
        with self.db.transaction() as connection:
            for row in words:
                added += connection.execute(
                    "INSERT INTO nlp.word (kind, word, value, added_by) VALUES (%s, %s, %s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (row["kind"], unicodedata.normalize("NFC", row["word"]).strip().lower(), row["value"],
                     row["added_by"])).rowcount
        return added
