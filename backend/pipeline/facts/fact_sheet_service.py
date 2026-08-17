import hashlib
import json
import re
from datetime import datetime, timezone

from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder
from settings import Config

from .llm_fact_extractor import LLMFactExtractor
from .llm_fact_grounder import ground_extraction
from .local_fact_extractor import LocalFactExtractor

# Bumped from "fact-extraction-v2" because fact identification/consolidation
# now comes from an LLM call (see llm_fact_extractor.py) instead of the old
# regex FactCandidateBuilder/FactDeduplicator/ContradictionDetector chain --
# forces a full re-extraction on first deploy since old content_hash-matched
# revisions were produced by different logic. See
# planning/facts-llm-migration.md.
FACT_EXTRACTION_VERSION = "fact-extraction-v3-llm"

_DATE_TOKEN = re.compile(
    r"^(?:(?P<day>\d{1,2})[/-](?P<month>\d{1,2})(?:[/-](?P<year>\d{2,4}))?"
    r"|(?P<day2>\d{1,2})\s+tháng\s+(?P<month2>\d{1,2}))$"
)


class FactSheetService:
    def __init__(self, repository=None, extractor=None):
        self.repository = repository
        self.evidence = EvidenceUnitBuilder()
        self.extractor = extractor or (
            LocalFactExtractor() if Config.FACT_EXTRACTION_MODE == "local" else LLMFactExtractor()
        )

    def generate(self, cluster: dict, items: list[dict], force: bool = False) -> dict:
        # Cost control: this check must happen BEFORE building evidence units
        # or calling the LLM (unlike the old regex pipeline, where the
        # equivalent check happened after the -- cheap -- candidate work).
        digest_input = [
            {
                "id": str(i["_id"]),
                "title": i.get("title_raw"),
                "summary": i.get("summary_raw"),
                "snapshot_hash": hashlib.sha256(i.get("snapshot_text", "").encode()).hexdigest(),
            }
            for i in items
        ]
        content_hash = hashlib.sha256(
            json.dumps(
                {"extraction_version": FACT_EXTRACTION_VERSION, "items": digest_input},
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        latest = self.repository.get_latest(cluster["cluster_id"]) if self.repository else None
        if latest and latest.get("content_hash") == content_hash and not force:
            return latest

        evidence_units = [
            unit
            for item in items
            for unit in self.evidence.build(
                source_item_id=item["_id"],
                sections=[
                    ("title", item.get("title_raw", "")),
                    ("summary", "" if item.get("snapshot_text") else item.get("summary_raw", "")),
                    ("body", item.get("snapshot_text", "")),
                ],
            )
        ]
        extraction = self.extractor.extract(evidence_units)
        grounded_facts, conflicts, grounded_unknowns, diagnostics = ground_extraction(extraction, evidence_units)

        items_by_id = {str(item["_id"]): item for item in items}

        local_id_to_fact = {gfact.local_id: gfact for gfact in grounded_facts}
        conflicting_facts = []
        conflicted_local_ids: set[str] = set()
        for conflict in conflicts:
            referenced = [local_id_to_fact[fid] for fid in conflict.fact_local_ids if fid in local_id_to_fact]
            if len(referenced) < 2:
                continue
            conflicted_local_ids.update(gfact.local_id for gfact in referenced)
            by_value: dict[str, list] = {}
            for gfact in referenced:
                by_value.setdefault(gfact.value, []).append(gfact)
            all_source_ids = {
                items_by_id[sid]["source_id"] for gfact in referenced for sid in gfact.source_item_ids if sid in items_by_id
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

        confirmed, single = [], []
        for gfact in grounded_facts:
            if gfact.local_id in conflicted_local_ids:
                continue
            source_ids = {items_by_id[sid]["source_id"] for sid in gfact.source_item_ids if sid in items_by_id}
            citation_ids = [str(items_by_id[sid]["_id"]) for sid in gfact.source_item_ids if sid in items_by_id]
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
                }
            )
        # Confirmed facts first, then by corroboration strength -- the old
        # fixed predicate-priority table doesn't apply to the LLM's free-form
        # Vietnamese predicate field.
        confirmed.sort(key=lambda fact: -fact["independent_source_count"])
        single.sort(key=lambda fact: -fact["independent_source_count"])
        for index, fact in enumerate(confirmed + single, 1):
            fact["fact_id"] = f"fact_{index:03d}"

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

        now = datetime.now(timezone.utc)
        sheet = {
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
                    "contribution": "Nội dung bài viết" if i.get("snapshot_text") else "Tiêu đề và mô tả RSS",
                }
                for i in items
            ],
            # Additive-only field: dropped-citation/dropped-fact diagnostics
            # from the grounding gate, for operator visibility. No existing
            # consumer reads or requires this key.
            "grounding_diagnostics": [
                {"code": d.code, "message": d.message, "fact_local_id": d.fact_local_id, "evidence_id": d.evidence_id}
                for d in diagnostics[:50]
            ],
            "content_hash": content_hash,
            "extraction_version": FACT_EXTRACTION_VERSION,
            "created_at": now,
            "updated_at": now,
        }
        return self.repository.create(sheet) if self.repository else sheet

    @staticmethod
    def _build_timeline(facts: list[dict]) -> list[dict]:
        dated = []
        for fact in facts:
            token = next((t for t in fact["normalized_value"].split("|") if t and _DATE_TOKEN.match(t)), None)
            if token:
                dated.append((FactSheetService._date_sort_key(token), token, fact["sentence"]))
        dated.sort(key=lambda entry: entry[0])
        timeline, seen = [], set()
        for _, date, description in dated:
            if (date, description) in seen:
                continue
            seen.add((date, description))
            timeline.append({"date": date, "description": description})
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
