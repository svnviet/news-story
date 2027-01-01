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

# A flat AUTO_MERGE_THRESHOLD lets a same-day "roundup" cluster (many
# articles sharing generic occasion phrasing, e.g. every "dip le 2.9"
# holiday piece from one publisher) rack up dozens of unrelated members --
# each pair clears 0.52 on shared boilerplate alone long before any pair is
# actually the same story (see cluster 05009bf1: 50 members, avg pairwise
# 0.56, topics ranging from weather to football to a drug-counterfeiting
# story). From CLUSTER_SIZE_RAMP_START_COUNT members onward, the effective
# merge/support bar (see ClusterService._size_scaled_merge_threshold) rises
# by RAMP_INITIAL_STEP plus RAMP_STEP per member beyond that, capped at
# RAMP_MAX -- applies to both new-member merge decisions and the retroactive
# per-pair "support" check in evaluate_cluster, so a cluster that already
# over-grew gets flagged review_required on its next verification pass.
CLUSTER_SIZE_RAMP_START_COUNT = _int_env("SI_CLUSTER_SIZE_RAMP_START_COUNT", 6)
CLUSTER_SIZE_RAMP_INITIAL_STEP = _float_env("SI_CLUSTER_SIZE_RAMP_INITIAL_STEP", 0.03)
CLUSTER_SIZE_RAMP_STEP = _float_env("SI_CLUSTER_SIZE_RAMP_STEP", 0.005)
CLUSTER_SIZE_RAMP_MAX = _float_env("SI_CLUSTER_SIZE_RAMP_MAX", 0.70)

# Fact eligibility of a cluster member (ClusterService.evaluate_cluster). The
# bar above only decides who joins a cluster and is deliberately low; a member
# whose best partner scores under the *fact* bar still belongs to the cluster
# (nothing about merging changes) but contributes no facts to its fact sheet.
# The fact bar is the size-scaled merge bar plus a margin once the cluster is
# big enough to collect off-topic stragglers. No review queue: a straggler is
# simply switched off for facts. A cluster whose enabled core is smaller than
# FACT_CORE_MIN_MEMBERS has no usable facts and is not picked for video.
FACT_BAR_MARGIN = _float_env("SI_FACT_BAR_MARGIN", 0.05)
FACT_BAR_START_COUNT = _int_env("SI_FACT_BAR_START_COUNT", 6)
FACT_BAR_MAX = _float_env("SI_FACT_BAR_MAX", 0.72)
FACT_CORE_MIN_MEMBERS = _int_env("SI_FACT_CORE_MIN_MEMBERS", 3)

# §6 candidate finding
# Raised from 48h (2 days) to 14 days 2026-10-24: auto-close to "closed"
# (CLUSTER_INACTIVITY_HOURS) essentially never fires in practice (almost
# every story_clusters doc observed is stuck at status="developing" no
# matter its age), so a slow-moving story -- e.g. a policy/legislative
# cluster that only gets a follow-up article every several days -- kept
# spawning a near-duplicate new cluster instead of merging into its own
# still-"developing", just-dormant-for-a-few-days one. A wider default
# window lets find_candidates see those older dormant clusters again;
# AUTO_MERGE_THRESHOLD/entity+content similarity still gate whether a
# candidate actually merges, so this only grows the candidate pool, not
# the merge rate directly.
CANDIDATE_WINDOW_HOURS_DEFAULT = _int_env("SI_WINDOW_HOURS_DEFAULT", 24 * 14)
CANDIDATE_WINDOW_HOURS_EXTENDED = _int_env("SI_WINDOW_HOURS_EXTENDED", 24 * 7)
# category_id slugs that get the extended 7-day window; inert today since category_id is
# essentially never populated (see plan doc) -- activates automatically once enrichment lands.
# NOTE: now narrower than the new default above (14d > 7d) -- extended was
# meant to be the *wider* window for noisier categories, but the default
# overtook it when the default was raised. Left as-is for now since
# EXTENDED_WINDOW_CATEGORIES is already inert (category_id unpopulated);
# revisit both constants together once category_id enrichment lands.
EXTENDED_WINDOW_CATEGORIES = {
    "thien-tai",
    "vu-an",
    "chinh-sach",
    "chien-tranh",
    "the-thao",
    "kinh-doanh",
}
MAX_CANDIDATES = _int_env("SI_MAX_CANDIDATES", 200)
# One story: two shared fact sentences or two rare names (pipeline/clustering/link_evidence.py).
LINK_MIN_SENTENCES = _int_env("SI_LINK_MIN_SENTENCES", 2)
LINK_MIN_NAMES = _int_env("SI_LINK_MIN_NAMES", 2)
LINK_SHARE = float(os.getenv("SI_LINK_SHARE", "0.3"))
# A name KIE has seen more often than this is too common to link on.
LINK_COMMON_SEEN = _int_env("SI_LINK_COMMON_SEEN", 100)
# Merge pass (pipeline/clustering/merge_pass.py): articles further apart than this do not link two
# clusters; a key or title word carried by more clusters than this does not propose a pair.
MERGE_MAX_GAP_HOURS = _int_env("SI_MERGE_MAX_GAP_HOURS", 72)
MERGE_RARE_TOKEN_MAX = _int_env("SI_MERGE_RARE_TOKEN_MAX", 40)

# Keyword-indexed candidate retrieval (CandidateFinder). The recency path above
# only ever sees the MAX_CANDIDATES most recently active clusters of a
# category, which in busy categories covers just a few hours; an article whose
# cluster is older (but still inside the window below) was never compared.
# The index path asks Mongo for clusters sharing title tokens with the article,
# so the window can be long without scanning everything. Slow-moving legal /
# policy stories get a month, every other category a week.
INDEX_WINDOW_HOURS_DEFAULT = _int_env("SI_INDEX_WINDOW_HOURS_DEFAULT", 24 * 7)
INDEX_WINDOW_HOURS_LONG = _int_env("SI_INDEX_WINDOW_HOURS_LONG", 24 * 30)
LONG_WINDOW_CATEGORIES = {"phap-luat", "vu-an", "chinh-sach"}
INDEX_SCAN_LIMIT = _int_env("SI_INDEX_SCAN_LIMIT", 3000)
INDEX_MAX_CANDIDATES = _int_env("SI_INDEX_MAX_CANDIDATES", 150)
INDEX_MIN_SHARED_TOKENS = _int_env("SI_INDEX_MIN_SHARED_TOKENS", 2)

# A pair this close in title is the same article syndicated or re-headlined:
# it may cross categories (publishers label the same piece differently) and a
# multi-member cluster needs only that one eligible near-duplicate to join.
NEAR_DUPLICATE_TITLE = _float_env("SI_NEAR_DUPLICATE_TITLE", 0.90)
# Shared rare anchor (a specific number or a named person) lowers the title bar
# that counts as semantic evidence from 0.55 to this value.
ANCHOR_TITLE_THRESHOLD = _float_env("SI_ANCHOR_TITLE_THRESHOLD", 0.45)
# Optional embedding evidence; empty model name = disabled (default).
EMBEDDING_MODEL = os.environ.get("SI_EMBEDDING_MODEL", "").strip()
EMBEDDING_SIMILARITY_THRESHOLD = _float_env("SI_EMBEDDING_SIMILARITY_THRESHOLD", 0.85)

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

# Cluster grouping (pipeline/grouping/) -- combining same-event clusters
# into one long-form video when no single cluster has enough fact-sheet
# material on its own. A seed cluster's candidate pool is any other open
# cluster in the same category active within GROUP_WINDOW_DAYS of it;
# GROUP_MATCH_THRESHOLD is the entity/keyword-overlap score (0..1, same
# scale as clustering's own similarity) a candidate must clear to be
# proposed as a member. Separate from AUTO_MERGE_THRESHOLD/REVIEW_THRESHOLD
# above -- those score one new ARTICLE against a cluster's member articles;
# this scores already-recomputed CLUSTER-level aggregates (entities/
# candidate_tokens) against each other, a coarser signal appropriate for a
# human-reviewed proposal rather than an automatic merge.
GROUP_WINDOW_DAYS = _int_env("SI_GROUP_WINDOW_DAYS", 365)
GROUP_MATCH_THRESHOLD = _float_env("SI_GROUP_MATCH_THRESHOLD", 0.35)
GROUP_MAX_CANDIDATES = _int_env("SI_GROUP_MAX_CANDIDATES", 50)

# Follow-up detection (pipeline/grouping/followup_matcher.py) -- same
# same-event entity+keyword blended Jaccard as ClusterGroupMatcher, scored
# against CLOSED clusters instead of open ones, to flag a resurfacing
# story against its own earlier occurrence for a human to review. Signal
# only -- never auto-merges/auto-blocks. Starting values, recalibrate once
# real flags are visible in prod.
FOLLOWUP_WINDOW_DAYS = _int_env("SI_FOLLOWUP_WINDOW_DAYS", 730)
FOLLOWUP_MATCH_THRESHOLD = _float_env("SI_FOLLOWUP_MATCH_THRESHOLD", 0.30)
FOLLOWUP_MAX_CANDIDATES = _int_env("SI_FOLLOWUP_MAX_CANDIDATES", 50)

# Topic/related-issue grouping (pipeline/grouping/topic_matcher.py) --
# keyword/candidate_tokens-only Jaccard (deliberately no entity component:
# different real-world events sharing a theme should not share people/
# orgs/locations) at a lower threshold than same-event matching. Expect
# more false positives than GROUP_MATCH_THRESHOLD by design -- that's
# exactly why topic_series proposals stay human-reviewed (see
# GroupProposalWorker._propose_topic_groups). Starting values, recalibrate.
TOPIC_WINDOW_DAYS = _int_env("SI_TOPIC_WINDOW_DAYS", 60)
TOPIC_MATCH_THRESHOLD = _float_env("SI_TOPIC_MATCH_THRESHOLD", 0.20)
TOPIC_MAX_CANDIDATES = _int_env("SI_TOPIC_MAX_CANDIDATES", 50)

# Legal case dossier (pipeline/legal_case/) -- runs inside the same
# GroupProposalWorker tick as cluster grouping. For a recent cluster in a
# LEGAL_CASE_CATEGORIES category, finds the other clusters covering the same
# case (IDF-weighted title-token overlap, any category/status, wider than
# same_event grouping because a case is covered as news, profiles, legal
# commentary and precedents in different categories) and files their facts
# into a fixed set of case slots, reporting which required slots are thin.
# Starting values, recalibrate against real dossiers.
LEGAL_CASE_CATEGORIES = tuple(
    c.strip()
    for c in os.environ.get("SI_LEGAL_CASE_CATEGORIES", "phap-luat").split(",")
    if c.strip()
)
LEGAL_CASE_WINDOW_DAYS = _int_env("SI_LEGAL_CASE_WINDOW_DAYS", 14)
# Send article_title + images[{url, caption, credit}] with each StoryPlan image
# source. Leave off until the video service accepts the fields
# (docs/vimo-story-plan-image-captions.md).
# Knowledge Intelligence Engine. Empty: story-api uses its own dictionary only.
KIE_URL = os.environ.get("KIE_URL", "").strip()
KIE_API_KEY = os.environ.get("KIE_API_KEY", "").strip()
# Send StoryPlan.narrative_template (a suggested outline) for templates that define
# narrative_outline. Off until the video and script services accept the field.
STORY_PLAN_NARRATIVE_TEMPLATE = os.environ.get(
    "SI_STORY_PLAN_NARRATIVE_TEMPLATE", "false"
).strip().lower() in ("1", "true", "yes", "on")
STORY_PLAN_IMAGE_CAPTIONS = os.environ.get(
    "SI_STORY_PLAN_IMAGE_CAPTIONS", "false"
).strip().lower() in ("1", "true", "yes", "on")
# Download-check every image before it is attached to a cluster: an image that
# 404s, is blocked, is not an image or is a 1x1 pixel is not attached.
IMAGE_PROBE_ENABLED = os.environ.get(
    "SI_IMAGE_PROBE_ENABLED", "true"
).strip().lower() in ("1", "true", "yes", "on")
IMAGE_PROBE_WORKERS = _int_env("SI_IMAGE_PROBE_WORKERS", 8)
LEGAL_CASE_MIN_SCORE = _float_env("SI_LEGAL_CASE_MIN_SCORE", 0.25)
LEGAL_CASE_MIN_OVERLAP = _int_env("SI_LEGAL_CASE_MIN_OVERLAP", 4)
LEGAL_CASE_MAX_RELATED = _int_env("SI_LEGAL_CASE_MAX_RELATED", 40)
LEGAL_CASE_MAX_SEEDS_PER_TICK = _int_env("SI_LEGAL_CASE_MAX_SEEDS_PER_TICK", 10)
LEGAL_CASE_REBUILD_MIN_MINUTES = _int_env("SI_LEGAL_CASE_REBUILD_MIN_MINUTES", 60)
