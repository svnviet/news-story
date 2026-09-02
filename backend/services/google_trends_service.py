from datetime import datetime, timezone


class GoogleTrendsService:
    def __init__(
        self,
        client,
        repository,
        *,
        default_geo="VN",
        matcher=None,
        sources=None,
        memberships=None,
        clusters=None,
    ):
        self.client = client
        self.repository = repository
        self.default_geo = default_geo.upper()
        # Optional: when all four are set, sync() reverse-matches each
        # trend's own news_items against already-scraped/clustered articles
        # (see GoogleTrendMatcher.backfill_from_news_items) instead of only
        # ever linking a trend the next time a *new* article happens to
        # match it. None by default so callers/tests that build this
        # service standalone (no clustering pieces at hand) are unaffected.
        self.matcher = matcher
        self.sources = sources
        self.memberships = memberships
        self.clusters = clusters

    def sync(self, geo=None):
        geo = self._geo(geo)
        observed_at = datetime.now(timezone.utc)
        trends = self.client.fetch_trending(geo)
        count = self.repository.sync(trends, geo=geo, observed_at=observed_at)
        backfilled = 0
        if self.matcher and count:
            for trend in self.repository.list(geo=geo, active=True, limit=500):
                backfilled += self.matcher.backfill_from_news_items(
                    trend, self.sources, self.memberships, self.clusters
                )
        return {
            "geo": geo,
            "count": count,
            "observed_at": observed_at,
            "backfilled": backfilled,
        }

    def list(self, *, geo=None, active=True, limit=100):
        return self.repository.list(geo=self._geo(geo), active=active, limit=limit)

    def _geo(self, value):
        geo = str(value or self.default_geo).strip().upper()
        if len(geo) != 2 or not geo.isalpha():
            raise ValueError("geo must be a two-letter country code")
        return geo
