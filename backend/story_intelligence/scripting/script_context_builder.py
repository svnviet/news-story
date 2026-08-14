from story_intelligence.facts.fact_quality_validator import FactQualityValidator

from .vietnamese_time_formatter import VietnameseTimeFormatter


class ScriptContextBuilder:
    def __init__(self):
        self.time_formatter = VietnameseTimeFormatter()
        self.quality = FactQualityValidator()

    def build(self, fact_sheet: dict, content_context: dict | None = None) -> dict:
        source_names = {str(s["source_item_id"]): s["source_id"] for s in fact_sheet.get("source_summary", [])}
        event = fact_sheet["event"]
        source_ids = list(dict.fromkeys(s["source_id"] for s in fact_sheet.get("source_summary", [])))
        return {
            "event_title": event["title"],
            "event_time": self.time_formatter.format(event.get("started_at")),
            "independent_source_count": len(source_ids),
            "primary_source_name": source_ids[0] if source_ids else "nguồn tin",
            "confirmed": fact_sheet.get("confirmed_facts", []),
            "single": fact_sheet.get("single_source_facts", []),
            "conflicts": [c for c in fact_sheet.get("conflicting_facts", []) if self._valid_conflict(c)],
            "unknowns": [u for u in fact_sheet.get("unknowns", []) if self.quality.is_meaningful_unknown(u.get("question", ""))],
            "timeline": fact_sheet.get("timeline", []),
            "has_uncertainty": bool(fact_sheet.get("conflicting_facts") or fact_sheet.get("unknowns")),
            "source_names": source_names,
            "content_context": content_context or {},
        }

    @staticmethod
    def _valid_conflict(conflict: dict) -> bool:
        values = {str(value.get("value", "")).strip().lower() for value in conflict.get("values", [])}
        return (
            conflict.get("field") in {"victim_count", "amount", "percentage", "event_time", "location"}
            and len(values) >= 2
            and conflict.get("independent_source_count", 0) >= 2
        )
