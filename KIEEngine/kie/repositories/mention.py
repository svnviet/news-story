"""Mentions, the queue of uncertain ones and the answers to them (schema ``nlp``)."""


def type_id(connection, family: str, code: str | None) -> int | None:
    """The row of a type or role code, added when new."""
    if code is None:
        return None
    connection.execute("INSERT INTO nlp.type (family, code) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       (family, code))
    return connection.execute("SELECT id FROM nlp.type WHERE family = %s AND code = %s",
                              (family, code)).fetchone()["id"]


# the answer given to the occurrence that mention ``m`` of run ``r`` is
_ANSWER_OF_MENTION = (
    "LEFT JOIN nlp.answer a ON (a.document_id, a.field, a.sentence, a.start_pos, a.end_pos, a.text) "
    "= (r.document_id, m.field, m.sentence, m.start_pos, m.end_pos, m.text) "
)


_ANSWER_COLUMNS = (
    "a.document_id, a.field, a.sentence, a.start_pos, a.end_pos, a.text, t.code AS type, "
    "ro.code AS role, at.code AS answer_type, ar.code AS answer_role, a.reviewer_type, a.reviewer, "
    'a.parent_text, pt.code AS parent_type, a.left_text AS "left", a.right_text AS "right"'
)
_ANSWERS = (
    "nlp.answer a "
    "LEFT JOIN nlp.type t ON t.id = a.predicted_type_id "
    "LEFT JOIN nlp.type ro ON ro.id = a.predicted_role_id "
    "LEFT JOIN nlp.type at ON at.id = a.type_id LEFT JOIN nlp.type ar ON ar.id = a.role_id "
    "LEFT JOIN nlp.type pt ON pt.id = a.parent_type_id"
)
_OCCURRENCE = "a.document_id, a.field, a.sentence, a.start_pos, a.end_pos, a.text"


class MentionRepository:
    def __init__(self, db):
        self.db = db

    def save(self, document: str, pipeline_version: str, mentions: list[dict]) -> int:
        """Store one article's mentions, replacing an earlier run of the same version.

        ``parent`` is the index, earlier in ``mentions``, of the longer name a mention sits in.
        """
        with self.db.transaction() as connection:
            connection.execute("DELETE FROM nlp.run WHERE document_id = %s AND pipeline_version = %s",
                               (document, pipeline_version))
            run = connection.execute("INSERT INTO nlp.run (document_id, pipeline_version) VALUES (%s, %s) "
                                     "RETURNING id", (document, pipeline_version)).fetchone()["id"]
            ids = []
            for m in mentions:
                parent = None if m.get("parent") is None else ids[m["parent"]]
                ids.append(connection.execute(
                    "INSERT INTO nlp.mention (run_id, parent_id, field, sentence, start_pos, end_pos, text, "
                    "type_id, role_id, uncertain, left_text, right_text) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                    (run, parent, m["field"], m["sentence"], m["start"], m["end"], m["text"],
                     type_id(connection, "entity", m.get("type")), type_id(connection, "role", m.get("role")),
                     m.get("uncertain") or None, m.get("left", ""), m.get("right", ""))).fetchone()["id"])
        return len(ids)

    def find(self, text: str | None = None, role: str | None = None, document: str | None = None,
             start: int | None = None, inside: str | None = None, limit: int = 100) -> list[dict]:
        """``inside`` is the type of any enclosing name, however far out."""
        where, params = [], []
        for clause, value in (
                ("lower(m.text) = lower(%s)", text), ("ro.code = %s", role),
                ("r.document_id = %s", document), ("m.start_pos = %s", start),
                ("m.id IN (WITH RECURSIVE below AS ("
                 "SELECT c.id FROM nlp.mention c JOIN nlp.mention o ON o.id = c.parent_id "
                 "JOIN nlp.type ot ON ot.id = o.type_id WHERE ot.code = %s "
                 "UNION SELECT c.id FROM nlp.mention c JOIN below b ON c.parent_id = b.id) "
                 "SELECT id FROM below)", inside)):
            if value is not None:
                where.append(clause)
                params.append(value)
        rows = self.db.all(
            "SELECT m.id, r.document_id, m.field, m.sentence, m.start_pos, m.end_pos, m.text, t.code AS type, "
            "ro.code AS role, m.uncertain, p.text AS parent_text, pt.code AS parent_type, "
            "at.code AS answer_type, ar.code AS answer_role, a.reviewer_type, a.reviewer, "
            "me.entity AS entity_name, me.type AS entity_type "
            "FROM nlp.mention m JOIN nlp.run r ON r.id = m.run_id "
            "LEFT JOIN nlp.type t ON t.id = m.type_id LEFT JOIN nlp.type ro ON ro.id = m.role_id "
            "LEFT JOIN nlp.mention p ON p.id = m.parent_id LEFT JOIN nlp.type pt ON pt.id = p.type_id "
            + _ANSWER_OF_MENTION +
            "LEFT JOIN nlp.type at ON at.id = a.type_id LEFT JOIN nlp.type ar ON ar.id = a.role_id "
            "LEFT JOIN nlp.mention_entity me ON me.mention_id = m.id "
            + (f"WHERE {' AND '.join(where)} " if where else "")
            + "ORDER BY r.document_id, m.sentence, m.start_pos, m.id LIMIT %s", (*params, limit))
        ancestors = self._ancestors([row["id"] for row in rows])
        for row in rows:
            row["ancestors"] = ancestors.get(row["id"], [])
            row["depth"] = len(row["ancestors"])
            name, kind = row.pop("entity_name"), row.pop("entity_type")
            row["entity"] = {"name": name, "type": kind} if name else None
        return rows

    def _ancestors(self, ids: list[int]) -> dict[int, list[dict]]:
        """The enclosing names of each mention, outermost first."""
        found = {}
        for row in self.db.all(
                "WITH RECURSIVE up AS (SELECT id, parent_id, 1 AS level FROM nlp.mention WHERE id = ANY(%s) "
                "UNION ALL SELECT up.id, m.parent_id, up.level + 1 FROM up "
                "JOIN nlp.mention m ON m.id = up.parent_id) "
                "SELECT up.id, p.text, t.code AS type FROM up JOIN nlp.mention p ON p.id = up.parent_id "
                "LEFT JOIN nlp.type t ON t.id = p.type_id ORDER BY up.id, up.level DESC", (ids,)):
            found.setdefault(row["id"], []).append({"text": row["text"], "type": row["type"]})
        return found

    def queue(self, reviewer_type: str = "MODEL", limit: int = 50) -> list[dict]:
        """Uncertain mentions of each article's latest run that still want an answer from
        ``reviewer_type``; a person is also shown what only a model answered. Most repeated names first."""
        waiting = "a.document_id IS NULL" if reviewer_type == "MODEL" else \
            "(a.document_id IS NULL OR a.reviewer_type = 'MODEL')"
        return self.db.all(
            "SELECT m.id, r.document_id, m.field, m.sentence, m.start_pos, m.end_pos, m.text, t.code AS type, "
            "ro.code AS role, m.uncertain, p.text AS parent_text, pt.code AS parent_type, "
            'm.left_text AS "left", m.right_text AS "right", count(*) OVER (PARTITION BY lower(m.text)) AS seen, '
            "at.code AS answer_type, ar.code AS answer_role, a.reviewer_type AS answered_by "
            "FROM nlp.mention m JOIN nlp.run r ON r.id = m.run_id "
            "LEFT JOIN nlp.type t ON t.id = m.type_id LEFT JOIN nlp.type ro ON ro.id = m.role_id "
            "LEFT JOIN nlp.mention p ON p.id = m.parent_id LEFT JOIN nlp.type pt ON pt.id = p.type_id "
            + _ANSWER_OF_MENTION +
            "LEFT JOIN nlp.type at ON at.id = a.type_id LEFT JOIN nlp.type ar ON ar.id = a.role_id "
            "WHERE r.id IN (SELECT max(id) FROM nlp.run GROUP BY document_id) AND m.uncertain IS NOT NULL "
            f"AND {waiting} ORDER BY seen DESC, lower(m.text), m.id LIMIT %s", (limit,))

    def answer(self, mention_id: int, entity_type: str | None, role: str | None, reviewer_type: str,
               reviewer: str) -> bool | None:
        """Record a judgment; ``entity_type`` None means "cannot tell". A model never overwrites what
        a person answered (False). None: no such mention."""
        with self.db.transaction() as connection:
            if not connection.execute("SELECT 1 FROM nlp.mention WHERE id = %s", (mention_id,)).fetchone():
                return None
            # what was predicted stays as first judged: a later run may already apply the answer
            return connection.execute(
                "INSERT INTO nlp.answer AS kept (document_id, field, sentence, start_pos, end_pos, text, "
                "type_id, role_id, reviewer_type, reviewer, predicted_type_id, predicted_role_id, parent_text, "
                "parent_type_id, left_text, right_text) "
                "SELECT r.document_id, m.field, m.sentence, m.start_pos, m.end_pos, m.text, %s, %s, %s, %s, "
                "m.type_id, m.role_id, p.text, p.type_id, m.left_text, m.right_text "
                "FROM nlp.mention m JOIN nlp.run r ON r.id = m.run_id "
                "LEFT JOIN nlp.mention p ON p.id = m.parent_id WHERE m.id = %s "
                "ON CONFLICT (document_id, field, sentence, start_pos, end_pos, text) DO UPDATE SET "
                "type_id = excluded.type_id, role_id = excluded.role_id, "
                "reviewer_type = excluded.reviewer_type, reviewer = excluded.reviewer, updated_at = now() "
                "WHERE excluded.reviewer_type = 'HUMAN' OR kept.reviewer_type <> 'HUMAN' RETURNING 1",
                (type_id(connection, "entity", entity_type), type_id(connection, "role", role),
                 reviewer_type, reviewer, mention_id)).fetchone() is not None

    def answers(self, limit: int | None = None, offset: int = 0) -> list[dict]:
        """Answered occurrences: ``type``/``role`` were predicted, ``answer_*`` were judged."""
        return self.db.all(
            f"SELECT {_ANSWER_COLUMNS} FROM {_ANSWERS} ORDER BY {_OCCURRENCE} LIMIT %s OFFSET %s",
            (limit, offset))

    def judged(self, limit: int | None = None, offset: int = 0) -> list[dict]:
        """Answers that name a type, each with what the article's latest run says at that place
        (``present`` is None when the run no longer finds it)."""
        return self.db.all(
            f"SELECT {_ANSWER_COLUMNS}, now.* FROM {_ANSWERS} "
            "LEFT JOIN LATERAL (SELECT true AS present, nt.code AS now_type, nr.code AS now_role "
            "FROM nlp.mention m LEFT JOIN nlp.type nt ON nt.id = m.type_id "
            "LEFT JOIN nlp.type nr ON nr.id = m.role_id "
            "WHERE m.run_id = (SELECT max(id) FROM nlp.run WHERE document_id = a.document_id) "
            "AND (m.field, m.sentence, m.start_pos, m.end_pos, m.text) "
            "= (a.field, a.sentence, a.start_pos, a.end_pos, a.text) ORDER BY m.id LIMIT 1) now ON true "
            f"WHERE a.type_id IS NOT NULL ORDER BY {_OCCURRENCE} LIMIT %s OFFSET %s", (limit, offset))
