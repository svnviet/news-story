"""What waits for a label, and applying one. Every label is also kept as a claim
with its judgment, so it can be audited and nothing rejected is forgotten."""

KINDS = ("entity", "phrase")
TYPES = ("PERSON", "ORGANIZATION", "LOCATION")
STATUS = {"TRUE": "approved", "FALSE": "rejected", "UNCERTAIN": "candidate"}


class ReviewService:
    def __init__(self, db, evaluation):
        self.db, self.evaluation = db, evaluation

    def queue(self, kind: str, status: str = "candidate", limit: int = 50, query: str = "") -> list[dict]:
        if kind not in KINDS or status not in STATUS.values():
            raise ValueError("unknown kind or status")
        limit, like = max(1, min(limit, 200)), f"%{query}%"
        if kind == "entity":
            return self.db.all(
                "SELECT name AS key, name AS text, type, status, canonical, count AS frequency, examples, source "
                "FROM entities WHERE status = %s AND name ILIKE %s ORDER BY count DESC, name LIMIT %s",
                (status, like, limit))
        return self.db.all(
            """
            SELECT p.id::text AS key, p.canonical_text AS text, p.status, p.frequency, f.priority_score AS priority,
                   ARRAY(SELECT c.sentence_text FROM phrase_contexts c WHERE c.phrase_id = p.id
                         ORDER BY c.context_hash LIMIT 3) AS examples
              FROM phrases p LEFT JOIN phrase_profiles f ON f.phrase_id = p.id
             WHERE p.status = %s AND p.canonical_text ILIKE %s
             ORDER BY f.priority_score DESC NULLS LAST, p.frequency DESC LIMIT %s
            """, (status, like, limit))

    def label(self, kind: str, key: str, judgment: str, reviewer: str, entity_type: str = "",
              canonical: str = "") -> dict:
        """A person's label. It replaces whatever a model had decided."""
        if kind not in KINDS or judgment not in STATUS or not reviewer:
            raise ValueError("kind, judgment and reviewer are required")
        status = STATUS[judgment]
        if kind == "entity":
            if entity_type not in TYPES:
                raise ValueError("unknown entity type")
            canonical = canonical.strip() or None
            row = self.db.one(
                "UPDATE entities SET status = %s, canonical = %s, source = 'human' WHERE name = %s AND type = %s "
                "RETURNING name AS text", (status, None if canonical == key else canonical, key, entity_type))
            claim_id = f"{entity_type}:{key}"
        else:
            row = self.db.one("UPDATE phrases SET status = %s WHERE id = %s RETURNING canonical_text AS text",
                              (status, key))
            claim_id = key
        if not row:
            raise ValueError("unknown item")
        claim = self.evaluation.claim(kind, claim_id, "IS_VALID", "true", "HUMAN")
        self.evaluation.judge(claim, judgment, "HUMAN", reviewer)
        return {"kind": kind, "text": row["text"], "status": status}
