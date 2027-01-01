"""Entity linking (views ``nlp.entity_link`` and ``nlp.mention_entity``)."""


class LinkRepository:
    def __init__(self, db):
        self.db = db

    def resolve(self, written: str, entity_type: str) -> str | None:
        row = self.db.one("SELECT entity FROM nlp.entity_link WHERE written = %s AND type = %s",
                          (written, entity_type))
        return row and row["entity"]

    def documents(self, name: str, entity_type: str, role: str | None = None, limit: int = 100,
                  offset: int = 0) -> dict:
        """The articles whose latest run mentions the entity, under any of its names."""
        entity = self.resolve(name, entity_type)
        if entity is None:
            return {"entity": None, "documents": []}
        rows = self.db.all(
            "SELECT r.document_id, count(*) AS mentions, "
            "array_remove(array_agg(DISTINCT ro.code), NULL) AS roles, array_agg(DISTINCT m.text) AS written "
            "FROM nlp.mention_entity me JOIN nlp.mention m ON m.id = me.mention_id "
            "JOIN nlp.run r ON r.id = m.run_id LEFT JOIN nlp.type ro ON ro.id = m.role_id "
            "LEFT JOIN nlp.answer a ON (a.document_id, a.field, a.sentence, a.start_pos, a.end_pos, a.text) "
            "= (r.document_id, m.field, m.sentence, m.start_pos, m.end_pos, m.text) "
            "LEFT JOIN nlp.type ar ON ar.id = a.role_id "
            "WHERE me.entity = %s AND me.type = %s "
            "AND r.id = (SELECT max(id) FROM nlp.run WHERE document_id = r.document_id) "
            "AND (%s::text IS NULL OR COALESCE(ar.code, ro.code) = %s) "
            "GROUP BY r.document_id ORDER BY r.document_id LIMIT %s OFFSET %s",
            (entity, entity_type, role, role, limit, offset))
        for row in rows:
            row["written"] = sorted(row["written"])
        return {"entity": {"name": entity, "type": entity_type}, "documents": rows}
