"""Versioned Vietnamese article extraction for matching and explanation."""

import hashlib
import html
import logging
import re
import unicodedata
from datetime import datetime, timezone

from bson import ObjectId
from pipeline.entity import EntityPipeline, context_rules, mention_sink, observer
from pipeline.entity.mention_patterns import get_patterns
from pipeline.entity.mention_rows import mention_rows
from pipeline.entity.name_filters import keep_names, strip_degrees
from pipeline.features.assertions import article_assertions
from pipeline.entity.words import actions, get_words
from services.knowledge_bridge import context_verdicts
from pipeline.entity.vocabulary import TYPES, get_vocabulary
from pipeline.geocoding.geo_resolver import GeoResolver
from pipeline.preprocessing import VietnameseKeywordExtractor, VietnameseNormalizer
from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder
from pipeline.preprocessing.title_matcher import normalize_title_for_match
from underthesea import ner

logger = logging.getLogger(__name__)

# Evidence units and Entity mentions are the primary structured outputs.
# The versioned legacy key remains temporarily for migration compatibility.
ARTICLE_EXTRACTION_VERSION = 8

ENTITY_TYPE_MAP = {"PER": "PERSON", "ORG": "ORGANIZATION", "LOC": "LOCATION"}
PRODUCT_TERMS = {
    "máy điều hòa": "PRODUCT",
    "hàng hóa chống nóng": "PRODUCT_GROUP",
    "sản phẩm làm mát": "PRODUCT_GROUP",
    "quạt điện": "PRODUCT",
    "ô tô": "PRODUCT",
    "xe điện": "PRODUCT",
    "điện thoại": "PRODUCT",
    "chất bán dẫn": "PRODUCT",
    "hàng dệt may": "PRODUCT_GROUP",
    "dầu thô": "COMMODITY",
    "vàng": "COMMODITY",
    "căn hộ": "PRODUCT",
    "trái phiếu": "FINANCIAL_PRODUCT",
    "thuốc": "PRODUCT",
    "thực phẩm": "PRODUCT_GROUP",
    "dịch vụ": "SERVICE",
}
ACTION_MAP = {
    "tăng nhu cầu": ("demand_increase", "market_demand"),
    "thu hút khách": ("demand_increase", "market_demand"),
    "hút khách": ("demand_increase", "market_demand"),
    "tăng giá": ("price_increase", "price_increase"),
    "giảm giá": ("price_decrease", "price_decrease"),
    "xuất khẩu": ("export", "export"),
    "nhập khẩu": ("import", "import"),
    "ra mắt": ("launch", "product_launch"),
    "thoái vốn": ("divest", "investment"),
    "đầu tư": ("invest", "investment"),
    "phân phối": ("distribute", "market_activity"),
    "cung cấp": ("supply", "market_activity"),
    "khai mạc": ("open", "meeting"),
    "công bố": ("announce", "announcement"),
    "ban hành": ("issue", "regulation"),
    "bán": ("sell", "market_activity"),
    "mua": ("buy", "market_activity"),
}
ARTICLE_EXTRACTION_TTL_DAYS = 30
_KIE_MAX_MENTIONS = 2000  # most KIE accepts for one article
GENERIC_KEYWORDS = {
    "thông tin",
    "sản phẩm",
    "người dân",
    "hiện nay",
    "mới nhất",
    "cho biết",
}


def _parts(text: str, size: int = 5000):
    """``text`` in pieces KIE accepts, cut at a line or a space so that no name is split."""
    while len(text) > size:
        cut = max(text.rfind("\n", 0, size), text.rfind(" ", 0, size))
        cut = cut if cut > 0 else size
        yield text[:cut]
        text = text[cut:].lstrip()
    if text:
        yield text


def send_to_kie(document: str, entities, units, events, mentions) -> bool:
    """The article's mentions and then what it asserts about them; whether the mentions arrived.
    Never breaks extraction."""
    version = f"article-v{ARTICLE_EXTRACTION_VERSION}"
    try:
        rows = mention_rows(entities, units, get_vocabulary().approved, get_patterns())
        rows = rows[:_KIE_MAX_MENTIONS]  # a parent comes before its child, so a cut list stays valid
        if not mention_sink.record(document, version, rows):
            return False
        assertions = article_assertions(rows, units, events, mentions, actions(ACTION_MAP), get_words())
        if assertions:
            mention_sink.record_assertions(document, version, assertions)
    except Exception:
        logger.exception("mentions of %s not sent", document)
        return False
    return True


class ArticleExtractionService:
    def __init__(self, db, keyword_extractor=None):
        self.db = db
        self.collection = db.article_extractions
        self.collection.create_index(
            [
                ("source_item_id", 1),
                ("input.input_hash", 1),
                ("processing.extractor_version", 1),
            ],
            unique=True,
        )
        self.collection.create_index("entities.entity_key")
        self.collection.create_index("products.normalized")
        self.collection.create_index("events.event_type")
        self.collection.create_index("keywords.normalized")
        # extractions are only read back to skip re-extracting the same item, so old
        # ones can expire: Mongo drops rows once created_at is older than the TTL.
        self.collection.create_index(
            "created_at",
            expireAfterSeconds=ARTICLE_EXTRACTION_TTL_DAYS * 86400,
            name="created_at_ttl",
        )
        self.normalizer = VietnameseNormalizer()
        self.geo_resolver = GeoResolver(db)
        self.keyword_extractor = keyword_extractor or VietnameseKeywordExtractor(
            top_n=12
        )
        self.evidence_builder = EvidenceUnitBuilder()
        self.entity = EntityPipeline()

    def extract_item(
        self, item: dict, snapshot: dict | None = None, persist=True
    ) -> dict:
        title = (item.get("title_raw") or "").strip()
        summary = (item.get("summary_raw") or "").strip()[:500]
        content = (snapshot or {}).get("text_content") or ""
        body = content.strip()
        extraction_text = self._plain("\n".join(value for value in (title, summary, body) if value))
        digest = hashlib.sha256(extraction_text.encode("utf-8")).hexdigest()
        existing = self.collection.find_one(
            {
                "source_item_id": item["_id"],
                "input.input_hash": digest,
                "processing.extractor_version": ARTICLE_EXTRACTION_VERSION,
            }
        )
        if existing:
            return existing
        now = datetime.now(timezone.utc)
        extraction_id = ObjectId()
        evidence_units = self.evidence_builder.build(
            source_item_id=item["_id"],
            sections=[("title", title), ("summary", summary), ("body", body)],
            article_extraction_id=extraction_id,
            cluster_id=item.get("cluster_id"),
            max_units=None,
        )
        entity_mentions = self._mentions(evidence_units)
        entities = self._entities(extraction_text, entity_mentions)
        if persist:
            observer.observe(entities, extraction_text, get_vocabulary().approved)
            self.geo_resolver.persist(
                [
                    entity["geo"]
                    for entity in entities
                    if entity["type"] == "LOCATION" and entity.get("geo")
                ]
            )
        products = self._products(extraction_text, title)
        keywords = self._keywords(extraction_text, title, entities, products)
        event = self._event(title, summary, body, entities, products)
        document = {
            "_id": extraction_id,
            "source_item_id": item["_id"],
            "snapshot_id": (snapshot or {}).get("_id"),
            "input": {
                "source": "detail" if body else "rss",
                "input_hash": digest,
                "title": title,
                "text_length": len(extraction_text),
                "cleaned_article_text": extraction_text,
                "content_hash": f"sha256:{digest}",
            },
            "keywords": keywords,
            "entities": entities,
            "evidence_units": [unit.model_dump() for unit in evidence_units],
            "entity_mentions": entity_mentions,
            "products": products,
            "events": [event] if event else [],
            "main_action": event.get("action") if event else None,
            "topic": {
                "label": self._topic_label(title, keywords, products),
                "category_id": item.get("category_id"),
                "confidence": keywords[0]["score"] if keywords else 0.4,
            },
            "processing": {
                "extractor": "underthesea-rules",
                "extractor_version": ARTICLE_EXTRACTION_VERSION,
                "status": "completed",
                "warnings": [] if body else ["RSS_ONLY"],
                "dependency_parser": "unavailable",
            },
            "published_at": item.get("published_at"),
            "created_at": now,
        }
        if persist:
            self.collection.insert_one(document)
            send_to_kie(str(item["_id"]), entities, evidence_units, document["events"], entity_mentions)
        return document

    @staticmethod
    def _plain(text: str) -> str:
        """Feeds carry HTML entities ("&nbsp;") that would otherwise split or join names."""
        return html.unescape(text).replace("\xa0", " ")

    def _mentions(self, evidence_units) -> list[dict]:
        return [mention.model_dump() for unit in evidence_units for mention in self.entity.extract(unit)]

    def _entities(self, text: str, mentions: list[dict] | None = None) -> list[dict]:
        text = self._plain(text)
        if mentions is None:
            mentions = self._mentions(self.evidence_builder.build(
                source_item_id=ObjectId(), article_extraction_id=ObjectId(), cluster_id=None,
                sections=[("body", text)], max_units=None))
        found = {}
        enriched = self.normalizer.normalize(text)
        for entity_type, values in (
            ("PERSON", enriched.entities.people),
            ("ORGANIZATION", enriched.entities.organizations),
            ("LOCATION", enriched.entities.locations),
        ):
            for value in values:
                self._add_entity(found, value, entity_type, 0.90, "rule_entity")
        for location in self.geo_resolver.find_mentions(
            text, enriched.entities.locations
        ):
            self._add_entity(
                found,
                location["canonical_name"],
                "LOCATION",
                0.94 if location["source"] == "project_aliases" else 0.88,
                "geo_resolver",
                geo=location,
            )
        # Underthesea complements the conservative rule extractor for names
        # and organizations. Locations use the curated dictionary above to
        # avoid known BIO false positives on long Vietnamese noun phrases.
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            if not sentence.strip():
                continue
            try:
                tagged = ner(sentence)
            except Exception:
                continue
            current, current_type = [], None
            for token, _pos, _chunk, label in tagged + [("", "", "", "O")]:
                if label.startswith("B-") or label == "O":
                    if current and current_type in {"PER", "ORG"}:
                        self._add_entity(
                            found,
                            " ".join(current),
                            ENTITY_TYPE_MAP[current_type],
                            0.75,
                            "underthesea_ner",
                        )
                    current, current_type = [], None
                if label.startswith(("B-", "I-")):
                    label_type = label.split("-", 1)[1]
                    if current_type in (None, label_type):
                        current_type = label_type
                        current.append(token)
        # The sentence-level extractor finds far more people and organisations than the
        # rules and the tagger above. Its places are too noisy to take.
        for mention in mentions:
            kind = str(getattr(mention["entity_type"], "value", mention["entity_type"]))
            if (kind in ("PERSON", "ORGANIZATION") and mention.get("semantic_scope") == "standalone"
                    and mention.get("validation_status") == "valid"):
                self._add_entity(found, mention["text"], kind, 0.70, "mention_pipeline")
        for key, entity in list(found.items()):
            if entity["type"] == "PERSON" and strip_degrees(entity["canonical"]) != entity["canonical"]:
                del found[key]
                self._add_entity(found, strip_degrees(entity["canonical"]), "PERSON",
                                 entity["score"], entity["methods"][0])
        return keep_names(self._apply_vocabulary(text, found), text, get_vocabulary().approved)

    def _apply_vocabulary(self, text: str, found: dict) -> list[dict]:
        names = {kind: [] for kind in TYPES}
        for entity in found.values():
            names.setdefault(entity["type"], []).append(entity["canonical"])
        names = self._drop_by_context(text, names)
        allowed = get_vocabulary().apply(text, names)
        by_name = {(e["type"], e["canonical"]): e for e in found.values()}
        result = {}
        for kind, values in allowed.items():
            for value in values:
                entity = by_name.get((kind, value))
                if entity:
                    result[entity["entity_key"]] = entity
                else:  # added or renamed by the dictionary
                    self._add_entity(result, value, kind, 0.95, "entity_dictionary")
        return [
            entity for entity in result.values()
            if entity["type"] != "LOCATION" or context_rules.mentions_country(
                entity["canonical"], text, (entity.get("geo") or {}).get("aliases") or ())
        ]

    @staticmethod
    def _drop_by_context(text: str, names: dict) -> dict:
        """A name goes only when KIE's rules say FALSE for every place it is written here."""
        # each name is asked about in every part of the text that writes it
        items = [{"name": n, "type": kind, "text": part}
                 for part in _parts(text) for kind, values in names.items() for n in values
                 if n.casefold() in part.casefold()]
        if not items:
            return names
        verdicts = context_verdicts(items)
        if not verdicts:
            return names
        return {
            kind: [n for n in values
                   if not (verdicts.get((kind, n)) and set(verdicts[(kind, n)]) == {"FALSE"})]
            for kind, values in names.items()
        }

    def _add_entity(self, found, text, entity_type, score, method, geo=None):
        normalized = self._slug(text)
        key = f"{entity_type.lower()}:{normalized}"
        if key not in found or found[key]["score"] < score:
            found[key] = {
                "text": text,
                "canonical": text,
                "entity_key": key,
                "type": entity_type,
                "score": score,
                "methods": [method],
            }
            if geo:
                found[key]["geo"] = {
                    "geo_id": geo["geo_id"],
                    "canonical_name": geo["canonical_name"],
                    "type": geo["type"],
                    "country_code": geo.get("country_code"),
                    "matched_alias": geo["matched_alias"],
                    "source": geo["source"],
                    "aliases": geo.get("aliases", []),
                    "aliases_normalized": geo.get("aliases_normalized", []),
                }

    def _products(self, text: str, title: str) -> list[dict]:
        normalized = normalize_title_for_match(text)
        normalized_title = normalize_title_for_match(title)
        products = []
        for term, product_type in PRODUCT_TERMS.items():
            normalized_term = normalize_title_for_match(term)
            if re.search(rf"(?<!\w){re.escape(normalized_term)}(?!\w)", normalized):
                products.append(
                    {
                        "text": term,
                        "normalized": self._slug(term),
                        "type": product_type,
                        "score": 0.88 if normalized_term in normalized_title else 0.72,
                        "methods": [
                            "product_dictionary",
                            (
                                "title_match"
                                if normalized_term in normalized_title
                                else "content_match"
                            ),
                        ],
                    }
                )
        return products

    def _keywords(self, text, title, entities, products) -> list[dict]:
        candidates = self.keyword_extractor.extract(f"{title}. {title}. {text}")
        candidates.extend(product["text"] for product in products)
        candidates.extend(entity["canonical"] for entity in entities)
        output, seen = [], set()
        normalized_title = normalize_title_for_match(title)
        normalized_stopwords = {
            normalize_title_for_match(word) for word in self.keyword_extractor.stopwords
        }
        for phrase in candidates:
            normalized = self._slug(phrase)
            words = normalized.replace("-", " ").split()
            if (
                normalized in seen
                or not normalized
                or normalized in {self._slug(value) for value in GENERIC_KEYWORDS}
                or (words and words[0] in normalized_stopwords)
            ):
                continue
            if len(words) < 2 and not any(
                entity["entity_key"].endswith(normalized) for entity in entities
            ):
                continue
            seen.add(normalized)
            in_title = normalize_title_for_match(phrase) in normalized_title
            is_product = any(
                product["normalized"] == normalized for product in products
            )
            is_entity = any(
                entity["entity_key"].endswith(normalized) for entity in entities
            )
            score = min(
                0.98, 0.50 + 0.25 * in_title + 0.15 * is_product + 0.10 * is_entity
            )
            methods = ["phrase_ranking"]
            if in_title:
                methods.append("title_phrase")
            if is_product:
                methods.append("product_bonus")
            if is_entity:
                methods.append("entity_bonus")
            output.append(
                {
                    "text": phrase,
                    "normalized": normalized,
                    "score": round(score, 2),
                    "methods": methods,
                }
            )
        return sorted(
            output, key=lambda keyword: (-keyword["score"], -len(keyword["normalized"]))
        )[:10]

    def _event(self, title, summary, lead, entities, products):
        # Lead text often mentions side stories and produces false actions.
        # Phase 1 only trusts title/summary; dependency parsing can safely add
        # lead relations in a later extractor version.
        for field, value in (("title", title), ("summary", summary)):
            normalized = unicodedata.normalize("NFC", value).casefold()
            for phrase, (action, event_type) in sorted(
                actions(ACTION_MAP).items(), key=lambda pair: len(pair[0]), reverse=True
            ):
                needle = unicodedata.normalize("NFC", phrase).casefold()
                match = re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", normalized)
                if not match:
                    continue
                before, after = normalized[: match.start()], normalized[match.end() :]
                if needle == "bán" and after.lstrip().startswith("kết"):
                    continue
                return {
                    "event_type": event_type,
                    "subject": before.strip() or None,
                    "action": action,
                    "object": after.strip() or None,
                    "products": [product["normalized"] for product in products],
                    "locations": [
                        entity["entity_key"]
                        for entity in entities
                        if entity["type"] == "LOCATION"
                    ],
                    "confidence": 0.82 if field == "title" else 0.68,
                    "evidence": [{"field": field, "text": value}],
                }
        return None

    @staticmethod
    def _topic_label(title: str, keywords: list[dict], products: list[dict]) -> str:
        if products:
            best_product = max(products, key=lambda product: product["score"])
            return best_product["text"]
        for keyword in keywords:
            if (
                "title_phrase" in keyword["methods"]
                and len(keyword["normalized"].split("-")) >= 2
            ):
                return keyword["text"]
        return keywords[0]["text"] if keywords else title

    @staticmethod
    def _slug(text: str) -> str:
        return normalize_title_for_match(text).replace(" ", "-")
