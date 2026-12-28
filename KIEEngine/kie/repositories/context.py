class ContextRepository:
    def __init__(self, db):
        self.db = db

    def word(self, word: str) -> dict | None:
        return self.db.one(
            'SELECT word, canonical, default_sense AS "default" FROM context_words WHERE word = %s', (word,))

    def rules_for(self, word: str) -> list[dict]:
        return self.db.all(
            'SELECT id, word, sense, condition AS "when", status, trust, correct, wrong '
            "FROM context_rules WHERE word = %s ORDER BY id", (word,))

    def examples(self, word: str, limit: int) -> list[dict]:
        return self.db.all(
            'SELECT text, start_pos AS "start", verdict, reviewer FROM context_cases '
            "WHERE word = %s AND verdict IS NOT NULL ORDER BY key LIMIT %s", (word, limit))
