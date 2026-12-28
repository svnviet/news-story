"""Wires the six modules to one database."""

from dataclasses import dataclass

from .repositories.context import ContextRepository
from .repositories.entity import EntityRepository
from .repositories.knowledge import KnowledgeRepository
from .repositories.vocabulary import VocabularyRepository
from .services.context import ContextService
from .services.entity import EntityService
from .services.evaluation import EvaluationService
from .services.knowledge import KnowledgeService
from .services.retrieval import RetrievalService
from .services.review import ReviewService
from .services.search import SearchService
from .services.semantic import SemanticService
from .services.vocabulary import VocabularyService


@dataclass
class Engine:
    vocabulary: VocabularyService
    context: ContextService
    semantic: SemanticService
    entity: EntityService
    knowledge: KnowledgeService
    retrieval: RetrievalService
    evaluation: EvaluationService
    search: SearchService
    review: ReviewService
    db: object = None


def build_engine(db, embedding_model: str = "") -> Engine:
    """``db`` is a migrated ``kie.database.Database``."""
    vocabulary, entities = VocabularyRepository(db), EntityRepository(db)
    knowledge = KnowledgeRepository(db)
    semantic = SemanticService(embedding_model)
    return Engine(
        vocabulary=VocabularyService(vocabulary),
        context=ContextService(ContextRepository(db)),
        semantic=semantic,
        entity=EntityService(entities),
        knowledge=KnowledgeService(knowledge),
        retrieval=RetrievalService(vocabulary, entities),
        evaluation=EvaluationService(db),
        review=ReviewService(db, EvaluationService(db)),
        db=db,
        search=SearchService(db, semantic),
    )
