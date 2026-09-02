"""Single public entry point for the Entity subsystem."""

from dataclasses import dataclass

from domain.evidence import EntityMention, EvidenceUnit

from .pipeline import EntityPipeline


@dataclass(frozen=True)
class EntityResult:
    mentions: tuple[EntityMention, ...]
    links: tuple[EntityMention, ...]
    canonical_entities: tuple[str, ...]
    diagnostics: tuple[dict, ...]


class EntityService:
    def __init__(self, pipeline=None):
        self.pipeline = pipeline or EntityPipeline()

    def process(
        self, evidence_units: list[EvidenceUnit] | tuple[EvidenceUnit, ...]
    ) -> EntityResult:
        diagnostics = []
        mentions = tuple(
            mention
            for evidence in evidence_units
            for mention in self.pipeline.extract(evidence, diagnostics=diagnostics)
        )
        return EntityResult(
            mentions=mentions,
            links=mentions,
            canonical_entities=tuple(
                sorted({item.entity_id for item in mentions if item.entity_id})
            ),
            diagnostics=tuple(diagnostics),
        )
