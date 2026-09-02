import math

from pipeline.preprocessing import VietnameseNormalizer
from repositories import GoogleTrendMatchRepository, GoogleTrendRepository
from settings.config import GOOGLE_TRENDS_MATCH_THRESHOLD


class GoogleTrendMatcher:
    def __init__(self, db):
        self.trends = GoogleTrendRepository(db)
        self.matches = GoogleTrendMatchRepository(db)
        self.normalizer = VietnameseNormalizer()

    def best_trend(self, item):
        title = item.title_enriched or self.normalizer.normalize(item.title_raw)
        title_tokens = set(title.important_tokens or title.tokens)
        best = None
        for trend in self.trends.list(geo="VN", active=True, limit=100):
            keyword = self.normalizer.normalize(trend["keyword"])
            keyword_tokens = set(keyword.important_tokens or keyword.tokens)
            if not keyword_tokens:
                continue
            overlap = title_tokens & keyword_tokens
            phrase_match = keyword.normalized in title.normalized
            coverage = len(overlap) / len(keyword_tokens)
            precision = len(overlap) / max(1, len(title_tokens))
            score = 1.0 if phrase_match else round(0.8 * coverage + 0.2 * precision, 4)
            # One-token trends are highly ambiguous and require an exact
            # normalized phrase instead of token coincidence.
            if len(keyword_tokens) == 1 and not phrase_match:
                continue
            if score < GOOGLE_TRENDS_MATCH_THRESHOLD:
                continue
            candidate = {
                "trend": trend,
                "score": score,
                "matched_terms": sorted(overlap),
            }
            if not best or candidate["score"] > best["score"]:
                best = candidate
        return best

    def cluster_ids(self, trend_id):
        return self.matches.cluster_ids_for_trend(trend_id)

    def record(self, trend_match, cluster_id, source_item_id, clusters):
        trend = trend_match["trend"]
        self.matches.upsert(
            trend=trend,
            cluster_id=cluster_id,
            source_item_id=source_item_id,
            match_score=trend_match["score"],
            matched_terms=trend_match["matched_terms"],
        )
        keywords = self.matches.keywords_for_cluster(cluster_id)
        traffic = max(
            [trend.get("approx_traffic_value", 0)]
            + [
                item.get("traffic_value", 0)
                for item in self.matches.collection.find(
                    {"cluster_id": cluster_id, "active": True}
                )
            ]
        )
        traffic_score = min(100.0, 20.0 * math.log10(max(1, traffic)))
        signal_score = round(0.7 * trend_match["score"] * 100 + 0.3 * traffic_score, 2)
        clusters.update(
            cluster_id,
            {
                "trend_keywords": keywords,
                "google_trends": {
                    "matched": True,
                    "signal_score": signal_score,
                    "max_traffic": traffic,
                    "keywords": keywords,
                    "algorithm_version": "google-trend-signal-v1",
                },
            },
        )
