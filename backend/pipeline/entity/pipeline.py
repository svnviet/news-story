import hashlib
import re
from dataclasses import replace

from domain.evidence import EntityMention, EvidenceUnit, RoleMention
from settings.constants import PERSON_NER_BLOCKLIST, VN_STOPWORDS

from .providers import DictionaryProvider, NerProvider, PatternProvider
from .resolver import EntityTypeResolver
from .semantics import EntitySemanticResolver

PIPELINE_VERSION = "entity-extractor-2.9"

# See _validate: an uncorroborated NER-only mention longer than this is almost
# always a mistagged clause, not a real entity name, on short headline text.
_NER_ONLY_MAX_WORDS = 3
_NER_LOCATION_FALSE_POSITIVE = re.compile(
    r"^\W*(?:"
    r"(?:sáng|chiều|tối|trưa|ngày|tháng|năm|tuổi|hiệp|cuối năm|đầu năm)\b|"
    r"h\s+ngày\b|H\d+$|"
    r"h?\d+h?\d*\s+ngày\b|"
    r"\d[\d.,-]*\s*(?:%$|(?:tỷ|triệu|nghìn|USD|NDT|m3|độ C|CCN|đợt|MAX|ĐVHC)\b)|"
    r"(?:số|trên|khoản nợ|bão số)\s*\d|"
    r"(?:dự án|địa bàn|cá thể|nghi thức|chương trình|chữ)\b|"
    r"(?:quý\s+[ivx]+|lớp\s+\d+|tuần\s+khai\s+quật|đài\s+thọ\s+\d+)\b|"
    r"(?:adn|vneid|world\s+cup|chủ\s+tịch\s+fifa)\b|"
    r"(?:sàn|ma\s+túy|trang\s+trại)\s+\S+|"
    r"(?:triệu tập|tài xế|cạnh bé|trước Bầy)\b"
    r")",
    re.IGNORECASE,
)


class EntityPipeline:
    """EvidenceUnit -> [candidate providers] -> boundary/type resolution ->
    mention validator -> EntityMention list. This is layers A-G of the design
    report. Layer H is optional: without an injected conservative linker every
    mention remains unresolved, preserving the existing behavior.
    The versioned class name remains temporarily for compatibility. Production
    callers import EntityPipeline or EntityService from pipeline.entity.
    """

    def __init__(
        self, providers=None, resolver=None, semantic_resolver=None, linker=None
    ):
        self.providers = (
            providers
            if providers is not None
            else [DictionaryProvider(), PatternProvider(), NerProvider()]
        )
        self.resolver = resolver or EntityTypeResolver()
        self.semantic_resolver = semantic_resolver or EntitySemanticResolver()
        self.linker = linker

    def extract(
        self, evidence: EvidenceUnit, diagnostics: list[dict] | None = None
    ) -> list[EntityMention]:
        raw = [
            candidate
            for provider in self.providers
            for candidate in provider.find(evidence)
        ]
        raw = self._sanitize_candidates(evidence.text, raw, diagnostics)
        raw = self.resolver.expand_boundaries(evidence.text, raw)
        raw = self._sanitize_candidates(evidence.text, raw, diagnostics)
        units = self._resolve_spans(evidence.text, raw)
        units = self._validate(evidence, units)
        mentions = self._to_mentions(evidence, units)
        return self.linker.link(mentions) if self.linker is not None else mentions

    @staticmethod
    def _sanitize_candidates(text, candidates, diagnostics=None):
        clean = []
        for candidate in candidates:
            if (
                candidate.start < 0
                or candidate.end <= candidate.start
                or candidate.end > len(text)
            ):
                if diagnostics is not None:
                    diagnostics.append(
                        {
                            "code": "INVALID_ENTITY_SPAN",
                            "text": candidate.text,
                            "start": candidate.start,
                            "end": candidate.end,
                            "source": candidate.source,
                        }
                    )
                continue
            start, end = candidate.start, candidate.end
            if candidate.source == "ner":
                leading_connector = re.match(r"(?:và|của|về)\s+", text[start:end], re.I)
                if leading_connector:
                    start += leading_connector.end()
            while end > start and (
                text[end - 1].isspace() or re.match(r"[,.;:!?]", text[end - 1])
            ):
                end -= 1
            if candidate.entity_type == "ORGANIZATION":
                connector = re.search(r"\s+(?:và|của|về)$", text[start:end], re.I)
                if connector:
                    end = start + connector.start()
                clause_tail = re.search(
                    r"\s+(?:Trong đó|qua các thời kỳ|đầu thú|thực hiện|\d+ năm gần đây)$",
                    text[start:end],
                    re.I,
                )
                if clause_tail:
                    end = start + clause_tail.start()
            if end <= start:
                continue
            clean.append(replace(candidate, text=text[start:end], start=start, end=end))
        return clean

    # -- layer E/F: boundary + type resolution -----------------------------

    def _resolve_spans(self, text: str, raw_candidates) -> list[dict]:
        grouped: dict[tuple[int, int], list] = {}
        for candidate in raw_candidates:
            grouped.setdefault((candidate.start, candidate.end), []).append(candidate)
        units = [
            self.resolver.resolve(text, span, group) for span, group in grouped.items()
        ]
        units.sort(key=lambda unit: (unit["start"], -(unit["end"] - unit["start"])))
        return self._resolve_overlaps(units)

    @staticmethod
    def _overlaps(a: dict, b: dict) -> bool:
        return a["start"] < b["end"] and b["start"] < a["end"]

    @staticmethod
    def _contains(outer: dict, inner: dict) -> bool:
        same_span = (outer["start"], outer["end"]) == (inner["start"], inner["end"])
        return (
            outer["start"] <= inner["start"]
            and inner["end"] <= outer["end"]
            and not same_span
        )

    @classmethod
    def _is_legitimate_nesting(cls, a: dict, b: dict) -> bool:
        # Containment only means "two distinct co-located entities" (design
        # report: "to chuc chua dia danh") when the *contained* span is a
        # LOCATION. Any other different-typed containment (e.g. a truncated
        # PERSON candidate that is a strict prefix of a longer ORGANIZATION
        # candidate over the same starting text) is a boundary disagreement
        # about the same entity, not two entities -- resolved by score/span
        # in the caller instead of being kept as nested.
        if (
            cls._contains(a, b)
            and a["entity_type"] == "ORGANIZATION"
            and b["entity_type"] == "LOCATION"
        ):
            return True
        if (
            cls._contains(b, a)
            and b["entity_type"] == "ORGANIZATION"
            and a["entity_type"] == "LOCATION"
        ):
            return True
        return False

    def _resolve_overlaps(self, units: list[dict]) -> list[dict]:
        # Resolve every incompatible overlap deterministically. Processing the
        # strongest/longest spans first avoids iteration-order-dependent results;
        # legitimate nested locations remain eligible to coexist with containers.
        kept: list[dict] = []
        ranked = sorted(
            units,
            key=lambda unit: (
                -unit["score"],
                -(unit["end"] - unit["start"]),
                unit["start"],
                unit["end"],
            ),
        )
        for unit in ranked:
            conflicts = [
                existing
                for existing in kept
                if self._overlaps(unit, existing)
                and not (
                    unit["entity_type"] != existing["entity_type"]
                    and self._is_legitimate_nesting(unit, existing)
                )
            ]
            if conflicts:
                unit_key = (unit["score"], unit["end"] - unit["start"])
                if any(
                    unit_key == (other["score"], other["end"] - other["start"])
                    for other in conflicts
                ):
                    for other in conflicts:
                        other["boundary_status"] = "ambiguous"
                continue
            kept.append(unit)
        kept.sort(key=lambda unit: (unit["start"], -(unit["end"] - unit["start"])))
        self._link_nesting(kept)
        return kept

    @staticmethod
    def _link_nesting(units: list[dict]) -> None:
        for inner in units:
            if inner["entity_type"] != "LOCATION":
                continue
            container = min(
                (
                    outer
                    for outer in units
                    if outer is not inner
                    and outer["entity_type"] != inner["entity_type"]
                    and EntityPipeline._contains(outer, inner)
                ),
                key=lambda outer: outer["end"] - outer["start"],
                default=None,
            )
            if container is not None:
                inner["nested_within"] = container
                inner["semantic_scope"] = "embedded_in_organization"
                inner["eligible_for_cluster_location"] = False
                inner["eligible_for_event_location"] = False

    # -- layer G: mention validator (fail-closed) ---------------------------

    def _validate(self, evidence: EvidenceUnit, units: list[dict]) -> list[dict]:
        valid = []
        for unit in units:
            text = evidence.text[unit["start"] : unit["end"]]
            if not text or text != evidence.text[unit["start"] : unit["end"]]:
                continue
            if text.casefold() in VN_STOPWORDS:
                continue
            role = unit["role_span"]
            if role and role[1] < unit["end"] and role[2] > unit["start"]:
                continue  # role span must never overlap the entity's own span
            # NER is the only provider with no gazetteer/regex backing it, and on
            # short headline text it occasionally tags a whole clause as one
            # entity (observed on the mapping_fixture corpus, e.g. "xep hang khi
            # gia vang SJC" tagged LOCATION end-to-end). A corroborated mention
            # (dictionary and/or pattern agree) is trusted at any length; an
            # NER-only mention beyond a plausible entity length is dropped.
            if unit["sources"] == ["ner"] and len(text.split()) > _NER_ONLY_MAX_WORDS:
                continue
            if (
                unit["sources"] == ["ner"]
                and unit["entity_type"] == "LOCATION"
                and _NER_LOCATION_FALSE_POSITIVE.search(text)
            ):
                continue
            if (
                unit["sources"] == ["ner"]
                and unit["entity_type"] == "PERSON"
                and text in PERSON_NER_BLOCKLIST
            ):
                continue
            if unit["entity_type"] == "LOCATION" and text in {"pháp", "lao"}:
                continue
            valid.append(unit)
        valid_spans = {(u["start"], u["end"]) for u in valid}
        for unit in valid:
            if unit["nested_within"] is not None:
                container_span = (
                    unit["nested_within"]["start"],
                    unit["nested_within"]["end"],
                )
                if container_span not in valid_spans:
                    unit["nested_within"] = None
                    unit["semantic_scope"] = "standalone"
                    unit["eligible_for_cluster_location"] = True
                    unit["eligible_for_event_location"] = True
        return valid

    # -- assembly -------------------------------------------------------

    def _to_mentions(
        self, evidence: EvidenceUnit, units: list[dict]
    ) -> list[EntityMention]:
        mention_ids = {
            (u["start"], u["end"]): self._mention_id(
                evidence, u["start"], u["end"], u["entity_type"]
            )
            for u in units
        }
        mentions = []
        for unit in units:
            role_mentions = []
            if unit["role_span"]:
                role_text, role_start, role_end = unit["role_span"]
                role_mentions.append(
                    RoleMention(text=role_text, start=role_start, end=role_end)
                )
            nested = unit["nested_within"]
            nested_id = (
                mention_ids[(nested["start"], nested["end"])] if nested else None
            )
            mentions.append(
                EntityMention(
                    mention_id=mention_ids[(unit["start"], unit["end"])],
                    evidence_id=evidence.evidence_id,
                    source_item_id=evidence.source_item_id,
                    text=evidence.text[unit["start"] : unit["end"]],
                    start=unit["start"],
                    end=unit["end"],
                    article_start=evidence.start_offset + unit["start"],
                    article_end=evidence.start_offset + unit["end"],
                    entity_type=unit["entity_type"],
                    entity_subtype=self.semantic_resolver.resolve_subtype(
                        evidence.text[unit["start"] : unit["end"]], unit["entity_type"]
                    ),
                    role_mentions=role_mentions,
                    candidate_sources=unit["sources"]
                    + [
                        f"context_rule:{rule_id}"
                        for rule_id in unit["context_rule_ids"]
                    ],
                    boundary_status=unit["boundary_status"],
                    nested_within_mention_id=nested_id,
                    semantic_scope=unit["semantic_scope"],
                    eligible_for_cluster_location=unit["eligible_for_cluster_location"],
                    eligible_for_event_location=unit["eligible_for_event_location"],
                    type_status=unit["type_status"],
                    validation_status="valid",
                    entity_id=None,
                    link_status="unresolved",
                    extractor_version=PIPELINE_VERSION,
                )
            )
        return mentions

    @staticmethod
    def _mention_id(
        evidence: EvidenceUnit, start: int, end: int, entity_type: str | None
    ) -> str:
        digest = hashlib.sha256(
            f"{evidence.evidence_id}|{start}|{end}|{entity_type}|{PIPELINE_VERSION}".encode()
        ).hexdigest()
        return f"em_{digest[:24]}"
