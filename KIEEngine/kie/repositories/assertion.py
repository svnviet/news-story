"""Events, relations and facts over mentions and entities (``nlp.assertion_set`` and below)."""

from .mention import type_id

# the last saved set of each document
_CURRENT = ("FROM nlp.assertion x JOIN nlp.assertion_set s ON s.id = x.set_id "
            "JOIN nlp.type t ON t.id = x.type_id ")
_LATEST_SET = "s.id = (SELECT max(id) FROM nlp.assertion_set WHERE document_id = s.document_id)"
# the entity an argument ``g`` of set ``s`` stands for; none when its mention rows disagree
_ENTITY = (
    "LEFT JOIN LATERAL (SELECT min(f.entity) AS entity, min(f.type) AS type FROM ("
    "SELECT l.entity, l.type FROM nlp.entity_link l WHERE l.written = g.entity_name AND l.type = g.entity_type "
    "UNION SELECT me.entity, me.type FROM nlp.mention m JOIN nlp.mention_entity me ON me.mention_id = m.id "
    "WHERE m.run_id = (SELECT max(id) FROM nlp.run WHERE document_id = s.document_id) "
    "AND (m.field, m.sentence, m.start_pos, m.end_pos, m.text) "
    "= (g.field, g.sentence, g.start_pos, g.end_pos, g.text)) f HAVING count(*) = 1) e ON true "
)


class AssertionRepository:
    def __init__(self, db):
        self.db = db

    def save(self, document: str, pipeline_version: str, assertions: list[dict]) -> int:
        """Replace the document's set of this version. Nothing is stored if a pointer leads nowhere."""
        with self.db.transaction() as connection:
            connection.execute("DELETE FROM nlp.assertion_set WHERE document_id = %s AND pipeline_version = %s",
                               (document, pipeline_version))
            saved = connection.execute(
                "INSERT INTO nlp.assertion_set (document_id, pipeline_version) VALUES (%s, %s) RETURNING id",
                (document, pipeline_version)).fetchone()["id"]
            for assertion in assertions:
                row = connection.execute(
                    "INSERT INTO nlp.assertion (set_id, type_id) VALUES (%s, %s) RETURNING id",
                    (saved, type_id(connection, assertion["kind"].lower(), assertion["type"]))).fetchone()["id"]
                for argument in assertion["arguments"]:
                    self._argument(connection, document, row, argument)
        return len(assertions)

    @staticmethod
    def _argument(connection, document: str, assertion_id: int, argument: dict) -> None:
        mention, entity = argument.get("mention") or {}, argument.get("entity") or {}
        where = tuple(mention.get(key) for key in ("field", "sentence", "start", "end", "text"))
        if mention and not connection.execute(
                "SELECT 1 FROM nlp.mention WHERE run_id = (SELECT max(id) FROM nlp.run WHERE document_id = %s) "
                "AND (field, sentence, start_pos, end_pos, text) = (%s, %s, %s, %s, %s)",
                (document, *where)).fetchone():
            raise ValueError("an argument names a mention that was not sent")
        if entity and not connection.execute(
                "SELECT 1 FROM nlp.entity_link WHERE written = %s AND type = %s",
                (entity["name"], entity["type"])).fetchone():
            raise ValueError("an argument names an unknown entity")
        connection.execute(
            "INSERT INTO nlp.argument (assertion_id, role_id, field, sentence, start_pos, end_pos, text, "
            "entity_name, entity_type, value) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (assertion_id, type_id(connection, "argument", argument["role"]), *where, entity.get("name"),
             entity.get("type"), argument.get("value")))

    def find(self, entity: tuple[str, str] | None = None, kind: str | None = None,
             assertion_type: str | None = None, document: str | None = None, limit: int = 100,
             offset: int = 0) -> list[dict]:
        where, params = [_LATEST_SET], []
        for clause, value in (("t.family = lower(%s)", kind), ("t.code = %s", assertion_type),
                              ("s.document_id = %s", document)):
            if value is not None:
                where.append(clause)
                params.append(value)
        if entity is not None:
            where.append(
                "x.id IN (SELECT g.assertion_id FROM nlp.argument g "
                "JOIN nlp.assertion x2 ON x2.id = g.assertion_id "
                "JOIN nlp.assertion_set s ON s.id = x2.set_id " + _ENTITY +
                "JOIN nlp.entity_link want ON want.entity = e.entity AND want.type = e.type "
                "WHERE want.written = %s AND want.type = %s)")
            params.extend(entity)
        rows = self.db.all(
            "SELECT x.id, s.document_id, s.pipeline_version, upper(t.family) AS kind, t.code AS type "
            + _CURRENT + f"WHERE {' AND '.join(where)} ORDER BY s.document_id, x.id LIMIT %s OFFSET %s",
            (*params, limit, offset))
        arguments = {row["id"]: [] for row in rows}
        for g in self.db.all(
                "SELECT g.assertion_id, ro.code AS role, g.field, g.sentence, g.start_pos, g.end_pos, g.text, "
                "g.value, e.entity, e.type AS entity_type FROM nlp.argument g "
                "JOIN nlp.assertion x ON x.id = g.assertion_id JOIN nlp.assertion_set s ON s.id = x.set_id "
                "JOIN nlp.type ro ON ro.id = g.role_id " + _ENTITY +
                "WHERE g.assertion_id = ANY(%s) ORDER BY g.id", (list(arguments),)):
            arguments[g["assertion_id"]].append({
                "role": g["role"],
                "mention": None if g["text"] is None else {
                    "field": g["field"], "sentence": g["sentence"], "start": g["start_pos"],
                    "end": g["end_pos"], "text": g["text"]},
                "entity": {"name": g["entity"], "type": g["entity_type"]} if g["entity"] else None,
                "value": g["value"]})
        return [{**row, "arguments": arguments[row["id"]]} for row in rows]
