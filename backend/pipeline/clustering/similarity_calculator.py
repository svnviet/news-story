import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime

from domain.source_item import SourceItem
from pipeline.preprocessing.title_matcher import normalize_title_for_match
from settings.config import (
    ANCHOR_TITLE_THRESHOLD,
    EMBEDDING_SIMILARITY_THRESHOLD,
    SimilarityWeights,
)
from sklearn.feature_extraction.text import HashingVectorizer, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

GENERIC_TOPIC_BIGRAMS = {
    "người dân",
    "phát hiện",
    "mới nhất",
    "hôm nay",
    "quốc gia",
    "tiêu biểu",
    "thông tin",
}

DATE_TOKEN = re.compile(r"^\d{1,2}/\d{1,2}(?:/\d{2,4})?$")
YEAR_TOKEN = re.compile(r"^(?:19|20)\d{2}$")


def numeric_anchors(tokens) -> set[str]:
    """Specific numbers (amounts, counts, ids) usable as same-event evidence.

    Bare dates, years and one/two digit numbers recur across unrelated stories
    and are excluded."""
    return {
        token
        for token in tokens
        if any(ch.isdigit() for ch in token)
        and sum(ch.isdigit() for ch in token) >= 3
        and not DATE_TOKEN.match(token)
        and not YEAR_TOKEN.match(token)
    }


SPORTS_MATCHUP_PREFIX = re.compile(
    r"^(?:nhan dinh(?: bong da)?|soi keo|du doan|truc tiep|lich thi dau|ket qua)\s+"
)
SPORTS_MATCHUP_SUFFIX = re.compile(
    r"\s+(?:tai|thuoc|o|luc|vao|ngay|vong|bang|giai|cup|mua giai)\b.*$"
)


@dataclass
class SimilarityResult:
    score: float
    title_tfidf_similarity: float
    title_char_similarity: float
    context_similarity: float
    content_similarity: float
    subject_similarity: float
    entity_similarity: float
    keyword_similarity: float
    category_similarity: float
    time_similarity: float
    shared_topic_phrases: list[str]
    reason_codes: list[str]
    contradictions: list[str]
    auto_merge_eligible: bool

    def model_dump(self) -> dict:
        return asdict(self)


def jaccard(left, right) -> float:
    a, b = {str(x).lower() for x in left}, {str(x).lower() for x in right}
    return len(a & b) / len(a | b) if a or b else 0.0


class SimilarityCalculator:
    def __init__(
        self,
        related_categories: dict[str, set[str]] | None = None,
        semantic=None,
    ):
        self.related_categories = related_categories or {}
        # Optional embedding provider (pipeline/clustering/semantic.py).
        if semantic is None:
            from .semantic import get_default_provider

            semantic = get_default_provider()
        self.semantic = semantic

    def calculate(self, left: SourceItem, right: SourceItem) -> SimilarityResult:
        left_text = normalize_title_for_match(left.title_raw)
        right_text = normalize_title_for_match(right.title_raw)
        word_score = self._vector_similarity(
            left_text, right_text, analyzer="word", ngram_range=(1, 2)
        )
        # Character n-grams recover Vietnamese word variants and minor spelling
        # differences while word n-grams keep the score event-specific.
        char_score = self._vector_similarity(
            left_text, right_text, analyzer="char_wb", ngram_range=(3, 5)
        )
        context_score = self._context_similarity(left, right)
        content_score = self._content_similarity(left, right)
        title_score = (
            0.60 * word_score + 0.30 * char_score + 0.10 * context_score
            if left.summary_raw and right.summary_raw
            else 0.65 * word_score + 0.35 * char_score
        )
        le = left.title_enriched.entities if left.title_enriched else None
        re = right.title_enriched.entities if right.title_enriched else None
        left_entities = (le.people + le.organizations + le.locations) if le else []
        right_entities = (re.people + re.organizations + re.locations) if re else []
        left_subjects = (le.people + le.organizations) if le else []
        right_subjects = (re.people + re.organizations) if re else []
        subject_score = jaccard(left_subjects, right_subjects)
        entity_score = jaccard(
            left_entities,
            right_entities,
        )
        keyword_score = jaccard(
            (
                left.title_enriched.important_tokens
                if left.title_enriched
                else left_text.split()
            ),
            (
                right.title_enriched.important_tokens
                if right.title_enriched
                else right_text.split()
            ),
        )
        # Keep Vietnamese accents for the exact-token merge rule. Accent-folded
        # vectors remain useful for fuzzy scoring, but folding here makes
        # unrelated words collide (notably "bán" and "Ban").
        left_token_sequence = [
            token.casefold()
            for token in (
                left.title_enriched.important_tokens
                if left.title_enriched
                else left_text.split()
            )
        ]
        right_token_sequence = [
            token.casefold()
            for token in (
                right.title_enriched.important_tokens
                if right.title_enriched
                else right_text.split()
            )
        ]
        shared_topic_bigrams = self._topic_bigrams(
            left_token_sequence
        ) & self._topic_bigrams(right_token_sequence)
        # A multi-word place such as "Hà Nội" must count as one entity signal,
        # not two topical tokens that can force unrelated local news together.
        location_tokens = {
            token
            for location in (
                (le.locations if le else []) + (re.locations if re else [])
            )
            for token in location.casefold().split()
        }
        shared_topic_bigrams = {
            bigram
            for bigram in shared_topic_bigrams
            if not set(bigram.split()) <= location_tokens
        }
        category_score = self._category(left.category_id, right.category_id)
        time_score = self.time_similarity(left.published_at, right.published_at)
        # Do not punish a pair merely because the lightweight extractor found
        # no entity, or because one RSS source has no normalized category.
        # Re-normalize the configured weights over components that can
        # actually provide evidence for this pair.
        components = [
            (SimilarityWeights.TITLE_TFIDF, title_score, True),
            (
                SimilarityWeights.CONTENT,
                content_score,
                bool(left.content_text and right.content_text),
            ),
            (
                SimilarityWeights.ENTITY,
                entity_score,
                bool(left_entities or right_entities),
            ),
            (SimilarityWeights.KEYWORD, keyword_score, True),
            (
                SimilarityWeights.CATEGORY,
                category_score,
                bool(left.category_id and right.category_id),
            ),
            (SimilarityWeights.TIME, time_score, True),
        ]
        available_weight = sum(
            weight for weight, _, available in components if available
        )
        score = (
            sum(weight * value for weight, value, available in components if available)
            / available_weight
        )
        # A named person covered by multiple publishers in the same news cycle
        # is often one developing story even when each headline highlights a
        # different development. Keep the 6-24h band reviewable instead of
        # silently merging it; the strongest time band may merge automatically.
        shared_person = jaccard(le.people if le else [], re.people if re else [])
        if shared_person and time_score >= 0.8:
            score = min(1.0, score + 0.06 * shared_person)
        # Organizations are much broader than people (for example a ministry),
        # so require actual topical text overlap before applying a small boost.
        elif (
            subject_score
            and max(title_score, context_score) >= 0.18
            and time_score >= 0.8
        ):
            score = min(1.0, score + 0.05 * subject_score)
        # A shared adjacent phrase inside the tightest news cycle is useful
        # event evidence. Independent token overlap was too permissive and
        # caused chain contamination via generic words such as "người dân".
        if (
            left.category_id
            and left.category_id == right.category_id
            and time_score == 1.0
            and shared_topic_bigrams
        ):
            score = min(1.0, score + min(0.06, 0.02 * len(shared_topic_bigrams)))

        contradictions = self._contradictions(
            left.title_raw, right.title_raw, le, re
        )
        if left.category_id == right.category_id == "the-thao":
            left_matchup = self._sports_matchup(left_text)
            right_matchup = self._sports_matchup(right_text)
            # League/round/template wording is context, not event identity.
            # Reversed home/away order is still the same match; another pair
            # is a hard contradiction and must never auto-merge.
            if left_matchup and right_matchup and left_matchup != right_matchup:
                contradictions.append("SPORTS_MATCHUP_CONFLICT")
        reason_codes = []
        if title_score >= 0.55:
            reason_codes.append("HIGH_TITLE_SIMILARITY")
        if content_score >= 0.72:
            reason_codes.append("HIGH_CONTENT_SIMILARITY")
        if context_score >= 0.65:
            reason_codes.append("HIGH_SUMMARY_SIMILARITY")
        if subject_score > 0:
            reason_codes.append("SHARED_MAIN_SUBJECT")
        if shared_topic_bigrams:
            reason_codes.append("SHARED_TOPIC_PHRASE")
        if time_score >= 0.8:
            reason_codes.append("CLOSE_PUBLICATION_TIME")
        if category_score == 1.0:
            reason_codes.append("SAME_CATEGORY")
        # A shared specific number or named person is rare evidence of the same
        # event, so it lowers the title bar (paraphrased headlines keep them).
        shared_anchors = sorted(
            numeric_anchors(left_token_sequence)
            & numeric_anchors(right_token_sequence)
        )
        if not shared_anchors and shared_person:
            shared_anchors = ["person"]
        if shared_anchors:
            reason_codes.append("SHARED_RARE_ANCHOR")
        embedding_score = None
        if self.semantic is not None and title_score >= 0.25:
            embedding_score = self.semantic.similarity(left_text, right_text)
            if embedding_score >= EMBEDDING_SIMILARITY_THRESHOLD:
                reason_codes.append("HIGH_EMBEDDING_SIMILARITY")
        strong_semantic_evidence = (
            title_score >= 0.55
            or (bool(shared_anchors) and title_score >= ANCHOR_TITLE_THRESHOLD)
            or content_score >= 0.72
            or context_score >= 0.65
            or (
                embedding_score is not None
                and embedding_score >= EMBEDDING_SIMILARITY_THRESHOLD
            )
        )
        event_anchor = (
            subject_score > 0 or bool(shared_topic_bigrams) or content_score >= 0.80
        )
        auto_merge_eligible = (
            strong_semantic_evidence and event_anchor and not contradictions
        )
        return SimilarityResult(
            score=round(score, 4),
            title_tfidf_similarity=title_score,
            title_char_similarity=char_score,
            context_similarity=context_score,
            content_similarity=content_score,
            subject_similarity=subject_score,
            entity_similarity=entity_score,
            keyword_similarity=keyword_score,
            category_similarity=category_score,
            time_similarity=time_score,
            shared_topic_phrases=sorted(shared_topic_bigrams),
            reason_codes=reason_codes,
            contradictions=contradictions,
            auto_merge_eligible=auto_merge_eligible,
        )

    @staticmethod
    def _contradictions(
        left_title: str, right_title: str, left_entities, right_entities
    ) -> list[str]:
        contradictions = []
        left_locations = {
            value.casefold()
            for value in (left_entities.locations if left_entities else [])
        }
        right_locations = {
            value.casefold()
            for value in (right_entities.locations if right_entities else [])
        }
        if (
            left_locations
            and right_locations
            and left_locations.isdisjoint(right_locations)
        ):
            contradictions.append("LOCATION_CONFLICT")
        opposite_actions = (
            ({"tăng"}, {"giảm"}, "ACTION_INCREASE_DECREASE"),
            ({"thắng"}, {"thua"}, "ACTION_WIN_LOSE"),
            ({"mở"}, {"đóng"}, "ACTION_OPEN_CLOSE"),
        )
        # Accents decide the word: without them "đồng" reads as "đóng",
        # "giám" as "giảm" and "tháng" as "thắng".
        left_words, right_words = (
            set(re.findall(r"\w+", unicodedata.normalize("NFC", text or "").casefold()))
            for text in (left_title, right_title)
        )
        for positive, negative, code in opposite_actions:
            if (left_words & positive and right_words & negative) or (
                left_words & negative and right_words & positive
            ):
                contradictions.append(code)
        return contradictions

    def _context_similarity(self, left: SourceItem, right: SourceItem) -> float:
        left_summary = normalize_title_for_match(left.summary_raw)
        right_summary = normalize_title_for_match(right.summary_raw)
        if not left_summary or not right_summary:
            return 0.0
        return self._vector_similarity(
            left_summary, right_summary, analyzer="char_wb", ngram_range=(3, 5)
        )

    @staticmethod
    def _sports_matchup(title: str) -> frozenset[str] | None:
        """Conservatively extract competitors from a normalized ``A vs B`` title."""
        if title.count(" vs ") != 1:
            return None
        left, right = title.split(" vs ", 1)
        left = SPORTS_MATCHUP_PREFIX.sub("", left).strip(" :-")
        right = SPORTS_MATCHUP_SUFFIX.sub("", right).strip(" :-")
        if not left or not right or len(left.split()) > 6 or len(right.split()) > 6:
            return None
        return frozenset((left, right))

    @staticmethod
    def _content_similarity(left: SourceItem, right: SourceItem) -> float:
        if not left.content_text or not right.content_text:
            return 0.0
        texts = [
            normalize_title_for_match(left.content_text),
            normalize_title_for_match(right.content_text),
        ]
        if not all(texts):
            return 0.0
        # Hashing keeps memory bounded while vectorizing the complete article;
        # no per-pair vocabulary fitting and no truncation are required.
        matrix = HashingVectorizer(
            analyzer="word",
            ngram_range=(1, 2),
            n_features=2**16,
            alternate_sign=False,
            norm="l2",
        ).transform(texts)
        return float(cosine_similarity(matrix[0], matrix[1])[0, 0])

    @staticmethod
    def _topic_bigrams(tokens: list[str]) -> set[str]:
        return {
            bigram
            for index in range(len(tokens) - 1)
            if (bigram := f"{tokens[index]} {tokens[index + 1]}")
            not in GENERIC_TOPIC_BIGRAMS
        }

    @staticmethod
    def _vector_similarity(left: str, right: str, **vectorizer_options) -> float:
        if not left or not right:
            return 0.0
        try:
            matrix = TfidfVectorizer(
                sublinear_tf=True, **vectorizer_options
            ).fit_transform([left, right])
            return float(cosine_similarity(matrix[0], matrix[1])[0, 0])
        except ValueError:
            return 0.0

    def _category(self, left: str | None, right: str | None) -> float:
        if left and left == right:
            return 1.0
        return (
            0.5
            if left and right and right in self.related_categories.get(left, set())
            else 0.0
        )

    @staticmethod
    def time_similarity(left: datetime, right: datetime) -> float:
        hours = abs((left - right).total_seconds()) / 3600
        return (
            1.0
            if hours < 2
            else (
                0.8 if hours < 6 else 0.5 if hours < 24 else 0.2 if hours <= 48 else 0.0
            )
        )
