from datetime import datetime, timezone


class GoogleTrendsService:
    def __init__(self, client, repository, *, default_geo="VN"):
        self.client = client
        self.repository = repository
        self.default_geo = default_geo.upper()

    def sync(self, geo=None):
        geo = self._geo(geo)
        observed_at = datetime.now(timezone.utc)
        trends = self.client.fetch_trending(geo)
        count = self.repository.sync(trends, geo=geo, observed_at=observed_at)
        return {"geo": geo, "count": count, "observed_at": observed_at}

    def list(self, *, geo=None, active=True, limit=100):
        return self.repository.list(
            geo=self._geo(geo), active=active, limit=limit
        )

    def _geo(self, value):
        geo = str(value or self.default_geo).strip().upper()
        if len(geo) != 2 or not geo.isalpha():
            raise ValueError("geo must be a two-letter country code")
        return geo
