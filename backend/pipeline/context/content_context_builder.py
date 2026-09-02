"""Build compact, cited source context for script and video generation."""

import re

from pipeline.preprocessing.title_matcher import normalize_title_for_match

CONTENT_CONTEXT_VERSION = "content-context-v1"


class ContentContextBuilder:
    MAX_PASSAGES = 12
    MAX_PASSAGES_PER_SOURCE = 3
    MAX_PASSAGE_WORDS = 80

    def build(self, fact_sheet: dict, source_items: list[dict]) -> dict:
        event_title = fact_sheet.get("event", {}).get("title", "")
        topic_tokens = set(normalize_title_for_match(event_title).split())
        passages = []
        for item in source_items:
            candidates = [
                ("title", item.get("title_raw", "")),
                ("summary", item.get("summary_raw", "")),
            ]
            candidates.extend(
                ("detail", value)
                for value in self._sentences(item.get("snapshot_text", ""))
            )
            source_passages = []
            seen = set()
            for position, (field, text) in enumerate(candidates):
                clean = self._clean(text)
                normalized = normalize_title_for_match(clean)
                if not clean or normalized in seen:
                    continue
                seen.add(normalized)
                tokens = set(normalized.split())
                overlap = len(topic_tokens & tokens)
                if (
                    field != "title"
                    and topic_tokens
                    and overlap < min(2, len(topic_tokens))
                ):
                    continue
                score = overlap / max(1, len(topic_tokens))
                score += {"title": 0.30, "summary": 0.15, "detail": 0.10}[field]
                score += max(0, 0.05 - position * 0.002)
                source_passages.append(
                    {
                        "source_item_id": item.get("_id"),
                        "source_id": item.get("source_id"),
                        "canonical_url": item.get("canonical_url"),
                        "field": field,
                        "text": self._truncate(clean),
                        "relevance_score": round(min(score, 1.0), 3),
                    }
                )
            passages.extend(
                sorted(
                    source_passages,
                    key=lambda passage: (-passage["relevance_score"], passage["field"]),
                )[: self.MAX_PASSAGES_PER_SOURCE]
            )

        passages = self._deduplicate(passages)[: self.MAX_PASSAGES]
        facts = fact_sheet.get("confirmed_facts", []) + fact_sheet.get(
            "single_source_facts", []
        )
        return {
            "version": CONTENT_CONTEXT_VERSION,
            "event_title": event_title,
            "key_points": [
                {
                    "fact_id": fact.get("fact_id"),
                    "text": fact.get("sentence"),
                    "status": fact.get("status"),
                    "source_item_ids": fact.get("citation_source_item_ids", []),
                }
                for fact in facts
                if fact.get("sentence")
            ],
            "source_passages": passages,
            "source_count": len(
                {
                    item.get("source_id")
                    for item in source_items
                    if item.get("source_id")
                }
            ),
            "detail_source_count": len(
                {
                    item.get("source_id")
                    for item in source_items
                    if (item.get("snapshot_text") or "").strip()
                }
            ),
            "warnings": (
                []
                if any(passage["field"] == "detail" for passage in passages)
                else ["NO_RELEVANT_DETAIL"]
            ),
        }

    @staticmethod
    def _sentences(text: str) -> list[str]:
        return re.split(r"(?<=[.!?])\s+|[\r\n]+", text or "")

    @staticmethod
    def _clean(text: str) -> str:
        return re.sub(r"\s+", " ", str(text or "")).strip(" \t\r\n")

    def _truncate(self, text: str) -> str:
        words = text.split()
        return (
            text
            if len(words) <= self.MAX_PASSAGE_WORDS
            else " ".join(words[: self.MAX_PASSAGE_WORDS]).rstrip(" ,;:") + "…"
        )

    @staticmethod
    def _deduplicate(passages: list[dict]) -> list[dict]:
        output = []
        normalized_seen = []
        for passage in sorted(passages, key=lambda item: -item["relevance_score"]):
            normalized = normalize_title_for_match(passage["text"])
            tokens = set(normalized.split())
            if any(
                len(tokens & prior) / max(1, len(tokens | prior)) >= 0.85
                for prior in normalized_seen
            ):
                continue
            normalized_seen.append(tokens)
            output.append(passage)
        return output
