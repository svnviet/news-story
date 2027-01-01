import hashlib
import json
import logging
import re
from datetime import datetime, timezone

from pipeline.entity import mention_sink
from pipeline.features.assertions import fact_assertions
from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder

from .fact_entities import FactEntityAnnotator
from .fact_resolution_service import FACT_RESOLUTION_VERSION, FactResolutionService
from .llm_fact_grounder import ground_extraction
from .local_fact_extractor import LocalFactExtractor
from .place_guard import places_conflict

FACT_EXTRACTION_VERSION = "fact-extraction-v5-relevance-timeline"

_DATE_TOKEN = re.compile(
    r"^(?:(?P<day>\d{1,2})[/-](?P<month>\d{1,2})(?:[/-](?P<year>\d{2,4}))?"
    r"|(?P<day2>\d{1,2})\s+tháng\s+(?P<month2>\d{1,2}))$"
)

logger = logging.getLogger(__name__)


def send_fact_assertions(cluster_id: str, version: str, sheet: dict) -> None:
    """Never breaks a fact sheet. An empty list clears what an earlier revision said."""
    try:
        mention_sink.record_assertions(f"cluster:{cluster_id}", version, fact_assertions(sheet))
    except Exception:
        logger.exception("facts of cluster %s not sent", cluster_id)


class FactSheetService:
    def __init__(
        self, repository=None, extractor=None, resolver=None, entity_annotator=None
    ):
        self.repository = repository
        self.evidence = EvidenceUnitBuilder()
        self.extractor = extractor or LocalFactExtractor()
        self.resolver = resolver or FactResolutionService()
        self.entity_annotator = entity_annotator or FactEntityAnnotator()

    def generate(self, cluster: dict, items: list[dict], force: bool = False) -> dict:
        content_hash = self._build_content_hash(items)
        latest = self._get_latest(cluster["cluster_id"])
        if latest and latest.get("content_hash") == content_hash and not force:
            return latest

        evidence_units = self._build_evidence_units(items)
        extraction = self.extractor.extract(evidence_units)
        grounded_facts, conflicts, grounded_unknowns, diagnostics = ground_extraction(
            extraction, evidence_units
        )
        items_by_id = {str(item["_id"]): item for item in items}

        conflicting_facts, conflicted_local_ids = self._build_conflicting_facts(
            grounded_facts, conflicts, items_by_id
        )
        resolved_facts = self.resolver.resolve(
            [
                fact
                for fact in grounded_facts
                if fact.local_id not in conflicted_local_ids
            ],
            items_by_id=items_by_id,
            cluster=cluster,
        )
        confirmed, single = self._classify_facts(resolved_facts, set(), items_by_id)
        self.entity_annotator.annotate(confirmed + single)
        unknowns = self._build_unknowns(grounded_unknowns, items_by_id)
        sheet = self._build_sheet(
            cluster=cluster,
            items=items,
            latest=latest,
            content_hash=content_hash,
            confirmed=confirmed,
            single=single,
            conflicting_facts=conflicting_facts,
            unknowns=unknowns,
            diagnostics=diagnostics,
        )
        if not self.repository:
            return sheet
        created = self.repository.create(sheet)
        send_fact_assertions(cluster["cluster_id"], FACT_EXTRACTION_VERSION, sheet)
        return created

    @staticmethod
    def _build_content_hash(items: list[dict]) -> str:
        digest_input = [
            {
                "id": str(i["_id"]),
                "title": i.get("title_raw"),
                "summary": i.get("summary_raw"),
                "snapshot_hash": hashlib.sha256(
                    i.get("snapshot_text", "").encode()
                ).hexdigest(),
            }
            for i in items
        ]
        return hashlib.sha256(
            json.dumps(
                {"extraction_version": FACT_EXTRACTION_VERSION, "items": digest_input},
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()

    def _get_latest(self, cluster_id: str) -> dict | None:
        return self.repository.get_latest(cluster_id) if self.repository else None

    def _build_evidence_units(self, items: list[dict]) -> list:
        return [
            unit
            for item in items
            for unit in self.evidence.build(
                source_item_id=item["_id"],
                sections=[
                    ("title", item.get("title_raw", "")),
                    (
                        "summary",
                        (
                            ""
                            if item.get("snapshot_text")
                            else item.get("summary_raw", "")
                        ),
                    ),
                    ("body", item.get("snapshot_text", "")),
                ],
            )
        ]

    @staticmethod
    def _build_conflicting_facts(
        grounded_facts, conflicts, items_by_id: dict[str, dict]
    ) -> tuple[list[dict], set[str]]:
        local_id_to_fact = {gfact.local_id: gfact for gfact in grounded_facts}
        conflicting_facts = []
        conflicted_local_ids: set[str] = set()
        for conflict in conflicts:
            referenced = [
                local_id_to_fact[fid]
                for fid in conflict.fact_local_ids
                if fid in local_id_to_fact
            ]
            if len(referenced) < 2:
                continue
            conflicted_local_ids.update(gfact.local_id for gfact in referenced)
            by_value: dict[str, list] = {}
            for gfact in referenced:
                by_value.setdefault(gfact.value, []).append(gfact)
            all_source_ids = {
                items_by_id[sid]["source_id"]
                for gfact in referenced
                for sid in gfact.source_item_ids
                if sid in items_by_id
            }
            conflicting_facts.append(
                {
                    "field": conflict.field,
                    "values": [
                        {
                            "value": value,
                            "source_item_ids": [
                                str(items_by_id[sid]["_id"])
                                for gfact in facts_for_value
                                for sid in gfact.source_item_ids
                                if sid in items_by_id
                            ],
                        }
                        for value, facts_for_value in by_value.items()
                    ],
                    "independent_source_count": len(all_source_ids),
                    "status": "unresolved",
                }
            )

        return conflicting_facts, conflicted_local_ids

    @staticmethod
    def _classify_facts(
        grounded_facts, conflicted_local_ids: set[str], items_by_id: dict[str, dict]
    ) -> tuple[list[dict], list[dict]]:
        confirmed, single = [], []
        for gfact in grounded_facts:
            if gfact.local_id in conflicted_local_ids:
                continue
            source_ids = {
                items_by_id[sid]["source_id"]
                for sid in gfact.source_item_ids
                if sid in items_by_id
            }
            citation_ids = [
                str(items_by_id[sid]["_id"])
                for sid in gfact.source_item_ids
                if sid in items_by_id
            ]
            if not citation_ids:
                continue
            status = "confirmed" if len(source_ids) >= 2 else "single_source"
            (confirmed if status == "confirmed" else single).append(
                {
                    "subject": gfact.subject,
                    "predicate": gfact.predicate,
                    "value": gfact.value,
                    "normalized_value": gfact.normalized_value,
                    "sentence": gfact.sentence,
                    "citation_source_item_ids": citation_ids,
                    "independent_source_count": len(source_ids),
                    "confidence": 0.9 if status == "confirmed" else 0.6,
                    "status": status,
                    "fact_key": getattr(gfact, "fact_key", None),
                    "event_time": getattr(gfact, "event_time", None),
                    "temporal_status": getattr(gfact, "temporal_status", "UNKNOWN"),
                    "priority": {
                        "score": getattr(gfact, "priority_score", 0.0),
                        "level": getattr(gfact, "priority_level", "supporting"),
                        "reasons": getattr(gfact, "priority_reasons", []),
                    },
                }
            )
        # Preserve the resolver's relevance ranking. Corroboration breaks
        # ties, but must not replace semantic/event priority entirely.
        rank = lambda fact: (
            -fact["priority"]["score"],
            -fact["independent_source_count"],
        )
        confirmed.sort(key=rank)
        single.sort(key=rank)
        for index, fact in enumerate(confirmed + single, 1):
            fact["fact_id"] = f"fact_{index:03d}"
        return confirmed, single

    @staticmethod
    def _build_unknowns(grounded_unknowns, items_by_id: dict[str, dict]) -> list[dict]:
        unknowns, seen_unknowns = [], set()
        for unknown in grounded_unknowns:
            key = (str(unknown.source_item_id), unknown.quote)
            if key in seen_unknowns:
                continue
            seen_unknowns.add(key)
            item = items_by_id.get(str(unknown.source_item_id))
            if item is None:
                continue
            unknowns.append(
                {
                    "type": "pending_finality",
                    "source_item_id": item["_id"],
                    "sentence": unknown.quote,
                    "note": unknown.note,
                }
            )
        return unknowns

    def _build_sheet(
        self,
        *,
        cluster: dict,
        items: list[dict],
        latest: dict | None,
        content_hash: str,
        confirmed: list[dict],
        single: list[dict],
        conflicting_facts: list[dict],
        unknowns: list[dict],
        diagnostics,
    ) -> dict:
        now = datetime.now(timezone.utc)
        return {
            "cluster_id": cluster["cluster_id"],
            "revision": (latest or {}).get("revision", 0) + 1,
            "status": "draft" if confirmed or single else "insufficient_data",
            "event": {
                "title": cluster["canonical_title"],
                "category_id": cluster.get("category_id"),
                "started_at": cluster["first_published_at"],
                "last_updated_at": now,
            },
            "confirmed_facts": confirmed,
            "single_source_facts": single,
            "conflicting_facts": conflicting_facts,
            "unknowns": unknowns,
            "timeline": self._build_timeline(confirmed + single),
            "source_summary": [
                {
                    "source_id": i["source_id"],
                    "source_item_id": i["_id"],
                    "contribution": (
                        "Nội dung bài viết"
                        if i.get("snapshot_text")
                        else "Tiêu đề và mô tả RSS"
                    ),
                }
                for i in items
            ],
            # Additive-only field: dropped-citation/dropped-fact diagnostics
            # from the grounding gate, for operator visibility. No existing
            # consumer reads or requires this key.
            "grounding_diagnostics": [
                {
                    "code": d.code,
                    "message": d.message,
                    "fact_local_id": d.fact_local_id,
                    "evidence_id": d.evidence_id,
                }
                for d in diagnostics[:50]
            ],
            "content_hash": content_hash,
            "extraction_version": FACT_EXTRACTION_VERSION,
            "resolution_version": FACT_RESOLUTION_VERSION,
            "created_at": now,
            "updated_at": now,
        }

    @staticmethod
    def _build_timeline(facts: list[dict]) -> list[dict]:
        by_date: dict[str, dict] = {}
        for fact in facts:
            event_time = fact.get("event_time")
            if event_time:
                current = by_date.get(event_time)
                candidate_rank = (
                    fact.get("independent_source_count", 0),
                    (fact.get("priority") or {}).get("score", 0),
                )
                current_rank = (
                    (
                        current.get("independent_source_count", 0),
                        (current.get("priority") or {}).get("score", 0),
                    )
                    if current
                    else (-1, -1)
                )
                if candidate_rank > current_rank:
                    by_date[event_time] = fact
        timeline, seen, semantic_seen = [], set(), []
        for date, fact in sorted(by_date.items()):
            description = fact["sentence"]
            if (date, description) in seen:
                continue
            tokens = set(FactResolutionService._normalize(description).split())
            if any(
                len(tokens & previous) / max(1, len(tokens | previous)) >= 0.65
                and not places_conflict(description, previous_text)
                for previous, previous_text in semantic_seen
            ):
                continue
            seen.add((date, description))
            semantic_seen.append((tokens, description))
            timeline.append(
                {
                    "date": next(
                        (
                            token
                            for token in fact.get("normalized_value", "").split("|")
                            if _DATE_TOKEN.match(token)
                        ),
                        date,
                    ),
                    "event_time": date,
                    "description": description,
                    "fact_id": fact.get("fact_id"),
                    "source_item_ids": fact.get("citation_source_item_ids", []),
                    "independent_source_count": fact.get("independent_source_count", 0),
                    "temporal_status": fact.get("temporal_status", "UNKNOWN"),
                }
            )
        return timeline

    @staticmethod
    def _date_sort_key(token: str) -> tuple[int, int, int]:
        match = _DATE_TOKEN.match(token)
        day = match.group("day") or match.group("day2")
        month = match.group("month") or match.group("month2")
        year_raw = match.group("year")
        year = int(year_raw) if year_raw else 9999
        if year < 100:
            year += 2000
        return (year, int(month), int(day))
