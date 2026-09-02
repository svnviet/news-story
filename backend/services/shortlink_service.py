"""Mint (or reuse) a short link for a cluster's Tin360 funnel URL.

Kept separate from clients/shortlink_client.py: the client only knows how
to talk to *a* shortlink service; this owns the reuse-by-cluster policy and
persistence, so callers never talk to the client (or the repository)
directly."""

from clients import ShortlinkClient
from repositories import ShortlinkRepository
from settings import Config


class ShortlinkService:
    def __init__(self, db, client=None, repository=None):
        self.repository = repository or ShortlinkRepository(db)
        self._client = client

    def _get_client(self):
        if self._client is None:
            self._client = ShortlinkClient(
                Config.SHORTLINK_SERVICE_URL, Config.SHORTLINK_API_KEY
            )
        return self._client

    def get_or_create(self, cluster_id, long_url) -> str:
        existing = self.repository.get(cluster_id, long_url)
        if existing:
            return existing["short_url"]
        client = self._get_client()
        result = client.create(long_url)
        record = self.repository.create(
            cluster_id,
            long_url,
            result["short_url"],
            client.http.base_url,
            code=result.get("code"),
        )
        return record["short_url"]
