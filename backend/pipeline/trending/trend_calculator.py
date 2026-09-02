import math
from datetime import datetime, timedelta, timezone

from settings.config import (
    CATEGORY_PRIORITY,
    FRESHNESS_HALF_LIFE_HOURS,
    GOOGLE_TRENDS_WEIGHT,
    TrendWeights,
)


class TrendCalculator:
    def calculate(
        self,
        memberships: list[dict],
        category_id: str | None = None,
        previous_score: float = 0,
        now: datetime | None = None,
        google_trends_score: float = 0,
    ) -> dict:
        now = now or datetime.now(timezone.utc)
        active = [m for m in memberships if m.get("active", True)]
        sources = {m.get("source_id") for m in active}
        independent_sources = {
            m.get("syndication_group_id") or m.get("source_id") for m in active
        }
        times = [m.get("published_at") or m.get("assigned_at") for m in active]
        times = [t for t in times if t]
        if times and times[0].tzinfo is None:
            now = now.replace(tzinfo=None)
        recent = sum(t >= now - timedelta(hours=1) for t in times)
        baseline = sum(
            now - timedelta(hours=7) <= t < now - timedelta(hours=1) for t in times
        )
        components = {
            "source_count_score": min(100.0, len(independent_sources) * 25.0),
            "velocity_score": min(100.0, recent * 50.0 / max(1, baseline / 6)),
            "freshness_score": (
                100
                * math.pow(
                    0.5,
                    ((now - max(times)).total_seconds() / 3600)
                    / FRESHNESS_HALF_LIFE_HOURS,
                )
                if times
                else 0
            ),
            "source_diversity_score": min(100.0, len(sources) * 25.0),
            "update_frequency_score": min(
                100.0, sum(t >= now - timedelta(hours=3) for t in times) * 20.0
            ),
            "category_priority_score": CATEGORY_PRIORITY.get(category_id or "", 50.0),
        }
        score = (
            TrendWeights.SOURCE_COUNT * components["source_count_score"]
            + TrendWeights.VELOCITY * components["velocity_score"]
            + TrendWeights.FRESHNESS * components["freshness_score"]
            + TrendWeights.SOURCE_DIVERSITY * components["source_diversity_score"]
            + TrendWeights.UPDATE_FREQUENCY * components["update_frequency_score"]
            + TrendWeights.CATEGORY_PRIORITY * components["category_priority_score"]
        )
        organic_score = round(max(0, min(100, score)), 2)
        score = (
            round(
                (1 - GOOGLE_TRENDS_WEIGHT) * organic_score
                + GOOGLE_TRENDS_WEIGHT * google_trends_score,
                2,
            )
            if google_trends_score > 0
            else organic_score
        )
        level = (
            "breaking"
            if score >= 85
            else (
                "hot"
                if score >= 70
                else (
                    "trending" if score >= 50 else "rising" if score >= 30 else "normal"
                )
            )
        )
        return {
            "score": score,
            "organic_score": organic_score,
            "google_trends_score": round(google_trends_score, 2),
            "google_trends_weight": (
                GOOGLE_TRENDS_WEIGHT if google_trends_score > 0 else 0.0
            ),
            "level": level,
            "components": {k: round(v, 2) for k, v in components.items()},
            "score_version": "trend-v2-google",
            "computed_at": now,
            "previous_score": previous_score,
            "score_change": round(score - previous_score, 2),
        }
