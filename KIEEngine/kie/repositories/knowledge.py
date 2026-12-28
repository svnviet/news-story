_NODE = ("n.id::text AS id, n.parent_id::text AS parent_id, n.concept_id::text AS concept_id, "
         "n.node_type, n.name, n.description, n.status, n.version")


class KnowledgeRepository:
    """Concepts, the knowledge tree and relations between concepts."""

    def __init__(self, db):
        self.db = db

    def add_concept(self, name: str, definition: str, concept_type: str) -> str:
        return self.db.one(
            "INSERT INTO concepts (canonical_name, definition, concept_type) VALUES (%s, %s, %s) "
            "RETURNING id::text AS id", (name, definition, concept_type))["id"]

    def add_node(self, name: str, node_type: str, parent_id, concept_id, description: str) -> str:
        return self.db.one(
            "INSERT INTO knowledge_nodes (name, node_type, parent_id, concept_id, description) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id::text AS id",
            (name, node_type, parent_id, concept_id, description))["id"]

    def move_node(self, node_id: str, parent_id) -> bool:
        return self.db.one(
            "UPDATE knowledge_nodes SET parent_id = %s, version = version + 1 WHERE id = %s RETURNING id",
            (parent_id, node_id)) is not None

    def subtree(self, node_id: str) -> list[dict]:
        return self.db.all(
            f"SELECT {_NODE}, c.depth FROM knowledge_node_closure c JOIN knowledge_nodes n "
            "ON n.id = c.descendant_id WHERE c.ancestor_id = %s ORDER BY c.depth, n.name", (node_id,))

    def ancestors(self, node_id: str) -> list[dict]:
        return self.db.all(
            f"SELECT {_NODE}, c.depth FROM knowledge_node_closure c JOIN knowledge_nodes n "
            "ON n.id = c.ancestor_id WHERE c.descendant_id = %s AND c.depth > 0 ORDER BY c.depth", (node_id,))

    def add_relation(self, subject_id: str, predicate: str, object_id: str, evidence: str) -> None:
        self.db.execute(
            """
            INSERT INTO concept_relations AS r (subject_id, predicate, object_id, evidence)
            VALUES (%s, %s, %s, ARRAY[%s])
            ON CONFLICT (subject_id, predicate, object_id) DO UPDATE SET
                evidence = CASE WHEN %s = ANY(r.evidence) THEN r.evidence ELSE r.evidence || %s::text END
            """,
            (subject_id, predicate, object_id, evidence, evidence, evidence))

    def relations_of(self, concept_id: str) -> list[dict]:
        return self.db.all(
            "SELECT subject_id::text AS subject, predicate, object_id::text AS object, status, evidence "
            "FROM concept_relations WHERE subject_id = %s OR object_id = %s", (concept_id, concept_id))
