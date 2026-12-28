"""Phase 3: claims and the judgments on them. A claim is never deleted; a
rejected one stays as a record of a mistake. A prediction is not a label."""

VERDICTS = {"TRUE": "ACCEPTED", "FALSE": "REJECTED", "UNCERTAIN": "PENDING"}


class EvaluationService:
    def __init__(self, db):
        self.db = db

    def claim(self, subject_type, subject_id, predicate, object_id, source_type, object_type="value") -> str:
        return self.db.one(
            """
            INSERT INTO knowledge_claims (subject_type, subject_id, predicate, object_type, object_id, source_type)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (subject_type, subject_id, predicate, object_type, object_id)
            DO UPDATE SET predicate = EXCLUDED.predicate
            RETURNING id::text AS id
            """, (subject_type, subject_id, predicate, object_type, object_id, source_type))["id"]

    def judge(self, claim_id, judgment, reviewer_type, reviewer_id, reason="", confidence=None) -> str:
        """The latest human verdict decides; without one, the latest of anyone."""
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO knowledge_judgments (claim_id, judgment, reviewer_type, reviewer_id, reason, confidence) "
                "VALUES (%s, %s, %s, %s, %s, %s)", (claim_id, judgment, reviewer_type, reviewer_id, reason, confidence))
            deciding = connection.execute(
                "SELECT judgment FROM knowledge_judgments WHERE claim_id = %s "
                "ORDER BY (reviewer_type = 'HUMAN') DESC, created_at DESC LIMIT 1", (claim_id,)).fetchone()
            status = VERDICTS[deciding["judgment"]]
            connection.execute("UPDATE knowledge_claims SET status = %s WHERE id = %s", (status, claim_id))
        return status

    def evidence(self, claim_id, evidence_type, source_id, excerpt="") -> None:
        self.db.execute(
            "INSERT INTO knowledge_evidence (claim_id, evidence_type, source_id, excerpt) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING", (claim_id, evidence_type, source_id, excerpt[:500]))
