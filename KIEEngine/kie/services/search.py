"""Exact, spelling and meaning search, kept apart in the answer."""

from .text import key


class SearchService:
    def __init__(self, db, semantic):
        self.db, self.semantic = db, semantic

    def search(self, query: str, limit: int = 10) -> dict:
        query, limit = key(query), max(1, min(limit, 50))
        result = {
            "exact": self.db.all("SELECT canonical_text AS text, status FROM phrases WHERE normalized_text = %s",
                                 (query,)),
            "spelling": self.db.all(
                "SELECT canonical_text AS text, status, similarity(normalized_text, %s) AS score FROM phrases "
                "WHERE normalized_text %% %s AND normalized_text <> %s ORDER BY score DESC LIMIT %s",
                (query, query, query, limit)),
            "semantic": [],
            "contexts": self.db.all(
                "SELECT sentence_text FROM phrase_contexts WHERE to_tsvector('simple', sentence_text) "
                "@@ phraseto_tsquery('simple', %s) LIMIT %s", (query, limit)),
        }
        if self.semantic.model_name:
            vector = "[" + ",".join(f"{v:.6f}" for v in self.semantic.embed([query])[0]) + "]"
            result["semantic"] = self.db.all(
                "SELECT p.canonical_text AS text, p.status, 1 - (e.embedding <=> %s::vector) AS score "
                "FROM phrase_embeddings e JOIN phrases p ON p.id = e.phrase_id WHERE e.model = %s "
                "AND p.status <> 'rejected' AND p.normalized_text <> %s ORDER BY e.embedding <=> %s::vector LIMIT %s",
                (vector, self.semantic.model_name, query, vector, limit))
        return result

    def priority(self, limit: int = 50) -> list[dict]:
        return self.db.all(
            "SELECT p.canonical_text AS text, f.priority_score, f.labels FROM phrase_profiles f "
            "JOIN phrases p ON p.id = f.phrase_id ORDER BY f.priority_score DESC LIMIT %s",
            (max(1, min(limit, 200)),))
