"""Resolve grounded sentence facts into grouped, timed, ranked facts."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .llm_fact_grounder import GroundedFact
from .place_guard import places_conflict

FACT_RESOLUTION_VERSION = "fact-resolution-v3"

_DATE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?(?!\d)")
_QUESTION_PREFIXES = (
    "ai ",
    "cái gì ",
    "khi nào ",
    "ở đâu ",
    "vì sao ",
    "tại sao ",
    "bao giờ ",
)
_UNCERTAIN = ("có thể", "khả năng", "dự kiến", "ước tính", "dự báo")
_CHANGE = ("kết thúc", "chấm dứt", "kéo dài", "tiếp tục", "gia tăng", "suy giảm")
_NON_FACT_PATTERNS = (
    re.compile(r"\s[-–—]\s*(?:ảnh|photo)\s*:", re.IGNORECASE),
    re.compile(r"^(?:ảnh|hình)\s*(?:minh họa)?\s*:", re.IGNORECASE),
)
_REGIONS = {
    "mien bac": "mien_bac",
    "bac bo": "mien_bac",
    "ha noi": "ha_noi",
    "mien trung": "mien_trung",
    "trung bo": "mien_trung",
    "tay nguyen": "tay_nguyen",
    "nam bo": "nam_bo",
    "tp hcm": "tp_hcm",
    "tphcm": "tp_hcm",
}
_EVENTS = {
    "nang nong": "nang_nong",
    "mua dong": "mua_dong",
    "mua rao": "mua",
    "nhiet do": "nhiet_do",
    "gio giat": "gio_giat",
}
# Same threshold fact_sheet_service.py::_build_timeline already uses for its
# own near-duplicate skip -- reused here so the two dedup passes agree.
_PARAPHRASE_JACCARD_THRESHOLD = 0.65
_MIN_TOKENS_FOR_PARAPHRASE_MERGE = 4


@dataclass
class ResolvedFact:
    local_id: str
    fact_key: str
    subject: str
    predicate: str
    value: str
    normalized_value: str
    sentence: str
    source_item_ids: list[str] = field(default_factory=list)
    event_time: str | None = None
    temporal_status: str = "UNKNOWN"
    priority_score: float = 0.0
    priority_level: str = "supporting"
    priority_reasons: list[str] = field(default_factory=list)


class FactResolutionService:
    def resolve(
        self,
        facts: list[GroundedFact],
        *,
        items_by_id: dict[str, dict],
        cluster: dict,
    ) -> list[ResolvedFact]:
        candidates = [
            self._enrich(fact, items_by_id, cluster)
            for fact in facts
            if self._is_statement(fact.sentence)
        ]
        groups: dict[str, list[ResolvedFact]] = {}
        for fact in candidates:
            groups.setdefault(fact.fact_key, []).append(fact)
        merged_groups = self._merge_paraphrased_groups(list(groups.values()))
        resolved = [self._merge(group, cluster) for group in merged_groups]
        return sorted(
            resolved,
            key=lambda fact: (
                -fact.priority_score,
                fact.event_time or "9999",
                fact.fact_key,
            ),
        )

    def _enrich(
        self, fact: GroundedFact, items_by_id: dict[str, dict], cluster: dict
    ) -> ResolvedFact:
        normalized = self._normalize(fact.sentence)
        dates = self._resolve_dates(fact.sentence, fact.source_item_ids, items_by_id)
        event_time = dates[0] if dates else None
        signature = self._semantic_signature(
            normalized, event_time, self._normalize(cluster.get("canonical_title", ""))
        )
        identity = signature or normalized
        fact_key = f"fact:{hashlib.sha256(identity.encode()).hexdigest()[:20]}"
        as_of = self._as_of(fact.source_item_ids, items_by_id, cluster)
        temporal_status = self._temporal_status(event_time, as_of, normalized)
        score, level, reasons = self._priority(
            normalized,
            cluster_title=self._normalize(cluster.get("canonical_title", "")),
            source_count=len(set(fact.source_item_ids)),
            event_time=event_time,
        )
        return ResolvedFact(
            local_id=fact.local_id,
            fact_key=fact_key,
            subject=fact.subject,
            predicate=fact.predicate,
            value=fact.value,
            normalized_value="|".join(self._surface_dates(fact.sentence))
            or fact.normalized_value,
            sentence=fact.sentence,
            source_item_ids=list(dict.fromkeys(fact.source_item_ids)),
            event_time=event_time,
            temporal_status=temporal_status,
            priority_score=score,
            priority_level=level,
            priority_reasons=reasons,
        )

    @classmethod
    def _merge_paraphrased_groups(
        cls, groups: list[list[ResolvedFact]]
    ) -> list[list[ResolvedFact]]:
        """resolve() groups facts by exact fact_key first, but most cross-
        publisher paraphrases of the same claim never share one -- the
        normalized text differs by a word or two ("Bộ GTVT đề xuất..." vs
        "Bộ Giao thông Vận tải đề xuất...") and _semantic_signature() only
        catches a narrow set of weather/region patterns. Catch the rest the
        same way _build_timeline (fact_sheet_service.py) already dedupes its
        own timeline entries: Jaccard token overlap on _normalize()'d text
        at the same 0.65 threshold, so paraphrases collapse into one group
        with a combined source_item_ids -- letting _classify_facts() count
        it as "confirmed" instead of two separate single_source facts. Never
        touches sentence text itself: _merge() always keeps one group
        member's exact wording verbatim, it only widens which members feed
        into that pick."""
        merged: list[dict] = []
        for group in groups:
            representative = max(group, key=lambda fact: len(fact.sentence))
            tokens = set(cls._normalize(representative.sentence).split())
            target = None
            if len(tokens) >= _MIN_TOKENS_FOR_PARAPHRASE_MERGE:
                for bucket in merged:
                    union = tokens | bucket["tokens"]
                    if (
                        union
                        and len(tokens & bucket["tokens"]) / len(union)
                        >= _PARAPHRASE_JACCARD_THRESHOLD
                        and not any(
                            places_conflict(representative.sentence, member.sentence)
                            for member in bucket["members"]
                        )
                    ):
                        target = bucket
                        break
            if target is None:
                merged.append({"tokens": tokens, "members": list(group)})
            else:
                target["members"].extend(group)
        return [bucket["members"] for bucket in merged]

    def _merge(self, group: list[ResolvedFact], cluster: dict) -> ResolvedFact:
        head = max(
            group, key=lambda fact: (len(fact.source_item_ids), len(fact.sentence))
        )
        source_item_ids = list(
            dict.fromkeys(source for fact in group for source in fact.source_item_ids)
        )
        score, level, reasons = self._priority(
            self._normalize(head.sentence),
            cluster_title=self._normalize(cluster.get("canonical_title", "")),
            source_count=len(source_item_ids),
            event_time=head.event_time,
        )
        head.source_item_ids = source_item_ids
        head.priority_score = score
        head.priority_level = level
        head.priority_reasons = reasons
        if any(fact.temporal_status == "FUTURE_UNCERTAIN" for fact in group):
            head.temporal_status = "FUTURE_UNCERTAIN"
        return head

    @classmethod
    def _semantic_signature(
        cls, normalized: str, event_time: str | None, cluster_title: str
    ) -> str | None:
        regions = {value for phrase, value in _REGIONS.items() if phrase in normalized}
        # Prefer the broad event region when a sentence also names a city in
        # that region ("Hà Nội và nhiều tỉnh miền Bắc...").
        region = next(
            (
                value
                for value in ("mien_bac", "mien_trung", "tay_nguyen", "nam_bo")
                if value in regions
            ),
            None,
        )
        region = region or next(iter(sorted(regions)), None)
        events = {value for phrase, value in _EVENTS.items() if phrase in normalized}
        if "nang nong" in cluster_title and re.search(
            r"\b3[5-9](?:[.,]\d+)?\s*do\b", normalized
        ):
            events.add("nang_nong")
        # A sentence may mention the main heat event and a secondary evening
        # shower. Group it by the primary heat claim, not by every clause.
        event = next(
            (
                value
                for value in ("nang_nong", "mua_dong", "mua", "nhiet_do", "gio_giat")
                if value in events
            ),
            None,
        )
        if any(
            cls._normalize(value) in normalized for value in ("kết thúc", "chấm dứt")
        ):
            outcome = "terminal"
        elif any(
            cls._normalize(value) in normalized for value in ("tiếp tục", "kéo dài")
        ):
            outcome = "ongoing"
        elif "gia tang" in normalized or " tang " in f" {normalized} ":
            outcome = "increasing"
        elif " giam " in f" {normalized} ":
            outcome = "decreasing"
        else:
            outcome = "unspecified"
        if not region or not event:
            return None
        # Change/outcome terms distinguish "continues" from "ends" while
        # still consolidating paraphrases across publishers.
        return "|".join([region, event, outcome, event_time or "no_date"])

    @classmethod
    def _is_statement(cls, sentence: str) -> bool:
        text = sentence.strip()
        normalized = cls._normalize(text)
        if not text or text.endswith("?") or normalized.startswith(_QUESTION_PREFIXES):
            return False
        # Photo captions describe illustrative media and frequently refer to
        # an older event. They are not article claims and must never become a
        # fact or a timeline milestone.
        if any(pattern.search(text) for pattern in _NON_FACT_PATTERNS):
            return False
        # RSS related-link runs usually contain several title-case headlines
        # without sentence punctuation. They are navigation, not one fact.
        if len(text.split()) > 35 and not re.search(r"[.;:]", text):
            return False
        return True

    @classmethod
    def _resolve_dates(
        cls, sentence: str, source_item_ids: list[str], items_by_id: dict[str, dict]
    ) -> list[str]:
        reference_year = cls._reference_year(source_item_ids, items_by_id)
        result = []
        for match in _DATE.finditer(sentence):
            day, month, year_raw = (
                int(match.group(1)),
                int(match.group(2)),
                match.group(3),
            )
            if not 1 <= day <= 31 or not 1 <= month <= 12:
                continue
            year = int(year_raw) if year_raw else reference_year
            if year < 100:
                year += 2000
            try:
                result.append(
                    datetime(year, month, day, tzinfo=timezone.utc).date().isoformat()
                )
            except ValueError:
                continue
        return list(dict.fromkeys(result))

    @staticmethod
    def _surface_dates(sentence: str) -> list[str]:
        return [match.group(0) for match in _DATE.finditer(sentence)]

    @staticmethod
    def _reference_year(
        source_item_ids: list[str], items_by_id: dict[str, dict]
    ) -> int:
        for source_item_id in source_item_ids:
            published = items_by_id.get(str(source_item_id), {}).get("published_at")
            if isinstance(published, datetime):
                return published.year
        return datetime.now(timezone.utc).year

    @staticmethod
    def _as_of(
        source_item_ids: list[str], items_by_id: dict[str, dict], cluster: dict
    ) -> datetime:
        published = [
            items_by_id.get(str(source_item_id), {}).get("published_at")
            for source_item_id in source_item_ids
        ]
        values = [value for value in published if isinstance(value, datetime)]
        fallback = cluster.get("last_activity_at") or cluster.get("first_published_at")
        return (
            max(values)
            if values
            else (
                fallback
                if isinstance(fallback, datetime)
                else datetime.now(timezone.utc)
            )
        )

    @staticmethod
    def _temporal_status(
        event_time: str | None, as_of: datetime, normalized: str
    ) -> str:
        if not event_time:
            return "UNKNOWN"
        event_date = datetime.fromisoformat(event_time).date()
        as_of_date = as_of.date()
        if event_date < as_of_date:
            return "PAST"
        if event_date == as_of_date:
            return "CURRENT"
        return (
            "FUTURE_UNCERTAIN"
            if any(
                FactResolutionService._normalize(marker) in normalized
                for marker in _UNCERTAIN
            )
            else "FUTURE_CONFIRMED"
        )

    @classmethod
    def _priority(
        cls,
        normalized: str,
        *,
        cluster_title: str,
        source_count: int,
        event_time: str | None,
    ) -> tuple[float, str, list[str]]:
        score, reasons = 0.30, []
        if source_count >= 2:
            score += min(0.25, 0.10 * (source_count - 1))
            reasons.append("corroborated_sources")
        if event_time:
            score += 0.10
            reasons.append("explicit_event_time")
        title_tokens = set(cluster_title.split()) - {"va", "den", "tu", "ngay"}
        overlap = title_tokens & set(normalized.split())
        if len(overlap) >= 2:
            score += 0.20
            reasons.append("central_to_cluster")
        if any(cls._normalize(marker) in normalized for marker in _CHANGE):
            score += 0.15
            reasons.append("event_change")
        if any(cls._normalize(marker) in normalized for marker in _UNCERTAIN):
            score -= 0.05
            reasons.append("uncertain_language")
        score = round(max(0.0, min(1.0, score)), 3)
        level = (
            "primary" if score >= 0.7 else "important" if score >= 0.5 else "supporting"
        )
        return score, level, reasons

    @staticmethod
    def _normalize(text: str) -> str:
        value = "".join(
            char
            for char in unicodedata.normalize("NFD", text.casefold())
            if unicodedata.category(char) != "Mn"
        )
        value = value.replace("đ", "d")
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%]+", " ", value)).strip()
