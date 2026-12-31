"""Patterns learnt from answers (table ``nlp.pattern``)."""

from .mention import type_id

_SELECT = (
    'SELECT p.id, p.left_words AS "left", p.right_words AS "right", p.parent_head, p.inner_type, '
    "t.code AS type, r.code AS role, p.proposed_by, p.status "
    "FROM nlp.pattern p JOIN nlp.type t ON t.id = p.type_id LEFT JOIN nlp.type r ON r.id = p.role_id "
)


class PatternRepository:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        return self.db.all(_SELECT + "ORDER BY p.id")

    def get(self, pattern_id: int) -> dict | None:
        return self.db.one(_SELECT + "WHERE p.id = %s", (pattern_id,))

    def upsert(self, pattern: dict) -> int:
        """Add a candidate, or change what an existing condition says. A changed answer is a
        candidate again, except where the pattern was disabled or a person set its status."""
        conditions = tuple(pattern[key] for key in ("left", "right", "parent_head", "inner_type"))
        with self.db.transaction() as connection:
            said = (type_id(connection, "entity", pattern["type"]), type_id(connection, "role", pattern["role"]))
            connection.execute(
                "INSERT INTO nlp.pattern AS kept (left_words, right_words, parent_head, inner_type, type_id, "
                "role_id, proposed_by) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (left_words, right_words, parent_head, inner_type) DO UPDATE SET "
                "type_id = excluded.type_id, role_id = excluded.role_id, proposed_by = excluded.proposed_by, "
                "status = 'candidate', status_by_type = '', status_by = '', updated_at = now() "
                "WHERE (kept.type_id, kept.role_id) IS DISTINCT FROM (excluded.type_id, excluded.role_id) "
                "AND kept.status <> 'disabled' AND kept.status_by_type <> 'HUMAN'",
                (*conditions, *said, pattern["proposed_by"]))
            return connection.execute(
                "SELECT id FROM nlp.pattern WHERE left_words = %s AND right_words = %s AND parent_head = %s "
                "AND inner_type = %s", conditions).fetchone()["id"]

    def set_status(self, pattern_id: int, status: str, reviewer_type: str, reviewer: str) -> bool:
        """False when a model would change what a person set."""
        with self.db.transaction() as connection:
            return connection.execute(
                "UPDATE nlp.pattern SET status = %s, status_by_type = %s, status_by = %s, updated_at = now() "
                "WHERE id = %s AND (%s = 'HUMAN' OR status_by_type <> 'HUMAN') RETURNING 1",
                (status, reviewer_type, reviewer, pattern_id, reviewer_type)).fetchone() is not None
