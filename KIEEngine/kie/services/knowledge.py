"""5. Knowledge Intelligence: concepts, the knowledge tree, relations."""

from .text import normalize


class KnowledgeService:
    def __init__(self, repository):
        self.repository = repository

    def add_concept(self, name: str, concept_type: str, definition: str = "") -> str:
        if not normalize(name):
            raise ValueError("a concept needs a name")
        return self.repository.add_concept(normalize(name), definition, concept_type)

    def add_node(self, name: str, node_type: str, parent_id=None, concept_id=None, description="") -> str:
        if not normalize(name):
            raise ValueError("a node needs a name")
        return self.repository.add_node(normalize(name), node_type, parent_id, concept_id, description)

    def move_node(self, node_id: str, parent_id=None) -> None:
        if not self.repository.move_node(node_id, parent_id):
            raise ValueError("unknown node")

    def subtree(self, node_id: str) -> list[dict]:
        return self.repository.subtree(node_id)

    def ancestors(self, node_id: str) -> list[dict]:
        return self.repository.ancestors(node_id)

    def relate(self, subject_id: str, predicate: str, object_id: str, evidence: str) -> None:
        if not evidence.strip():
            raise ValueError("a relation needs evidence")
        self.repository.add_relation(subject_id, predicate, object_id, evidence.strip())

    def neighbours(self, concept_id: str) -> list[dict]:
        return self.repository.relations_of(concept_id)
