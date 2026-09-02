"""Unified public API for entity extraction and resolution.

Entity *linking* (resolving a mention to a canonical registry entity_id
across articles) and the cluster entity projection/backfill built on top of
it were removed with the structured intelligence_* pipeline -- see
planning/facts-llm-migration.md. This package now only extracts/resolves
mentions within a single article (EntityPipeline/EntityService), which is
what features/article_extraction.py still uses in production.
"""

from .constants import Boundary, ContextRule, EntityType, Position
from .context_matcher import (
    ContextMatcher,
    ContextRuleManager,
    InMemoryRuleStore,
    RuleMatch,
    RuleStore,
)
from .pipeline import EntityPipeline
from .providers import DictionaryProvider, NerProvider, PatternProvider, RawCandidate
from .resolver import EntityTypeResolver
from .semantics import EntitySemanticResolver, EntitySubtype
from .service import EntityResult, EntityService

__all__ = [
    "Boundary",
    "ContextMatcher",
    "ContextRule",
    "ContextRuleManager",
    "DictionaryProvider",
    "EntityPipeline",
    "EntityResult",
    "EntitySemanticResolver",
    "EntityService",
    "EntitySubtype",
    "EntityType",
    "EntityTypeResolver",
    "InMemoryRuleStore",
    "NerProvider",
    "PatternProvider",
    "Position",
    "RawCandidate",
    "RuleMatch",
    "RuleStore",
]
