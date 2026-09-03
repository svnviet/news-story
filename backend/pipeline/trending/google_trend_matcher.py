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

    def backfill_from_news_items(self, trend, sources, memberships, clusters):
        """Reverse-match: a trend's own `news_items` (title+url straight from
        Google's Trending Now RSS feed) are frequently articles this side
        already scraped *before* the trend existed. best_trend()/record() only
        ever run from process_source_item, which short-circuits on an item
        that already has an active membership (see ClusterService) -- so
        without this, an already-clustered article whose trend appears later
        would never get linked. Exact canonical_url match only (score 1.0):
        it's Google's own attribution, nothing to score. Returns the number
        of clusters linked (0 if none of this trend's news_items are in our
        source_items collection yet, or none are clustered yet)."""
        linked = 0
        for news_item in trend.get("news_items") or []:
            url = news_item.get("url")
            if not url:
                continue
            raw = sources.get_by_canonical_url(url)
            if not raw:
                continue
            membership = memberships.get_active_for_item(raw["_id"])
            if not membership:
                continue
            trend_match = {"trend": trend, "score": 1.0, "matched_terms": []}
            self.record(trend_match, membership["cluster_id"], raw["_id"], clusters)
            sources.add_trend_keyword(raw["_id"], trend["keyword"])
            linked += 1
        return linked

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
