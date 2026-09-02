"""All weights/thresholds/windows for story_intelligence, env-overridable.

Spec (docs/spec-arg-trend.md) repeatedly requires these not be hard-coded
inside the calculators themselves -- see §6, §7, §9.
"""

import os


def _float_env(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def _int_env(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


class SimilarityWeights:
    """§7 similarity_score weighted components (sum to 1.0)."""

    TITLE_TFIDF = _float_env("SI_W_TITLE_TFIDF", 0.50)
    # Full article evidence must be strong enough to recover the same event
    # when publishers choose substantially different headline angles.
    CONTENT = _float_env("SI_W_CONTENT", 0.80)
    ENTITY = _float_env("SI_W_ENTITY", 0.20)
    KEYWORD = _float_env("SI_W_KEYWORD", 0.15)
    CATEGORY = _float_env("SI_W_CATEGORY", 0.10)
    TIME = _float_env("SI_W_TIME", 0.05)


# §7 thresholds
# Calibrated against cross-publisher Vietnamese RSS headlines. The original
# 0.78/0.62 defaults only joined near-identical syndication copies because
# rule-based entity extraction is intentionally conservative in the MVP.
AUTO_MERGE_THRESHOLD = _float_env("SI_AUTO_MERGE_THRESHOLD", 0.52)
REVIEW_THRESHOLD = _float_env("SI_REVIEW_THRESHOLD", 0.42)
CLUSTER_COHESION_THRESHOLD = _float_env("SI_CLUSTER_COHESION_THRESHOLD", 0.42)

# §6 candidate finding
CANDIDATE_WINDOW_HOURS_DEFAULT = _int_env("SI_WINDOW_HOURS_DEFAULT", 48)
CANDIDATE_WINDOW_HOURS_EXTENDED = _int_env("SI_WINDOW_HOURS_EXTENDED", 24 * 7)
# category_id slugs that get the extended 7-day window; inert today since category_id is
# essentially never populated (see plan doc) -- activates automatically once enrichment lands.
EXTENDED_WINDOW_CATEGORIES = {
    "thien-tai",
    "vu-an",
    "chinh-sach",
    "chien-tranh",
    "the-thao",
    "kinh-doanh",
}
MAX_CANDIDATES = _int_env("SI_MAX_CANDIDATES", 200)

# rare-proper-noun heuristic boost applied to entity_similarity (§7.2)
RARE_ENTITY_BOOST_MULTIPLIER = _float_env("SI_RARE_ENTITY_BOOST", 1.15)


class TrendWeights:
    """§9 trend_score weighted components (sum to 1.0)."""

    SOURCE_COUNT = _float_env("SI_TW_SOURCE_COUNT", 0.30)
    VELOCITY = _float_env("SI_TW_VELOCITY", 0.25)
    FRESHNESS = _float_env("SI_TW_FRESHNESS", 0.15)
    SOURCE_DIVERSITY = _float_env("SI_TW_SOURCE_DIVERSITY", 0.15)
    UPDATE_FREQUENCY = _float_env("SI_TW_UPDATE_FREQUENCY", 0.10)
    CATEGORY_PRIORITY = _float_env("SI_TW_CATEGORY_PRIORITY", 0.05)


# Google Trends is an external demand signal. Kept fixed for the first
# rollout so schedules and editors cannot accidentally produce incomparable
# ranking profiles before shadow data has been reviewed.
GOOGLE_TRENDS_WEIGHT = 0.30
GOOGLE_TRENDS_MATCH_THRESHOLD = 0.65


# §9 trend level bands: (low, high inclusive, level)
TREND_LEVEL_BANDS = [
    (0, 29, "normal"),
    (30, 49, "rising"),
    (50, 69, "trending"),
    (70, 84, "hot"),
    (85, 100, "breaking"),
]

# category_id -> priority 0..100; empty until category_id enrichment actually lands broadly
CATEGORY_PRIORITY: dict[str, float] = {}
# Every currently-active source is trusted equally in this MVP -- no source has a track record yet.
SOURCE_TRUST_WEIGHT: dict[str, float] = {
    "vnexpress": 1.0,
    "nld": 1.0,
    "tuoitre": 1.0,
    "thanhnien": 1.0,
    "dantri": 1.0,
}

CLUSTER_INACTIVITY_HOURS = _int_env("SI_CLUSTER_INACTIVITY_HOURS", 72)
UPDATE_FREQUENCY_WINDOW_HOURS = _int_env(
    "SI_UPDATE_FREQUENCY_WINDOW_HOURS", 3
)  # §9 "3 giờ"
VELOCITY_RECENT_HOURS = _int_env("SI_VELOCITY_RECENT_HOURS", 1)  # §9 "1 giờ gần nhất"
VELOCITY_BASELINE_HOURS = _int_env(
    "SI_VELOCITY_BASELINE_HOURS", 6
)  # §9 "so với 6 giờ trước"
FRESHNESS_HALF_LIFE_HOURS = _float_env("SI_FRESHNESS_HALF_LIFE_HOURS", 6.0)

# §11.6
MIN_INDEPENDENT_SOURCES_FOR_CONFIRMED = _int_env("SI_MIN_SOURCES_CONFIRMED", 2)

# §17 originality validation
ORIGINALITY_COSINE_FAIL_THRESHOLD = _float_env("SI_ORIGINALITY_COSINE_FAIL", 0.88)
ORIGINALITY_CONSECUTIVE_TOKEN_FAIL = _int_env(
    "SI_ORIGINALITY_CONSECUTIVE_TOKEN_FAIL", 12
)
ORIGINALITY_NGRAM_REVIEW_THRESHOLD = _float_env("SI_ORIGINALITY_NGRAM_REVIEW", 0.6)

DEFAULT_TEMPLATE_ID = os.environ.get("SI_DEFAULT_TEMPLATE_ID", "short-news")
