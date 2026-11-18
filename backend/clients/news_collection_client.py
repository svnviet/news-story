"""Client for news-collection's Flask app -- builds the /news/<slug> landing-page
URL (news_landing() in web/app.py). The slug (readable, derived from the title,
no sha) is owned by news-collection: it is read from the source item when
already assigned, otherwise obtained by asking news-collection, whose
/news/<source_item_key> route 301-redirects to the slug URL (and assigns it).
Kept in the client layer so every outbound reference to another service's URL
scheme goes through clients/, matching VimoClient/YouTubeIntegrationClient.
"""

import logging
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)


class NewsCollectionClient:
    def __init__(self, base_url: str, timeout_seconds: float = 5):
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def landing_url(self, source_item_key: str, news_slug: str | None = None) -> str:
        slug = news_slug or self._resolve_slug(source_item_key)
        return f"{self.base_url}/news/{slug or source_item_key}"

    def _resolve_slug(self, source_item_key: str) -> str | None:
        """Slug via news-collection's 301; None (caller falls back to the old
        key URL, which still redirects) if it is unreachable."""
        try:
            response = requests.head(
                f"{self.base_url}/news/{source_item_key}",
                allow_redirects=False,
                timeout=self.timeout_seconds,
            )
        except requests.RequestException:
            log.warning("news-collection slug lookup failed", exc_info=True)
            return None
        location = response.headers.get("Location")
        if response.status_code != 301 or not location:
            return None
        return urlparse(location).path.rsplit("/", 1)[-1] or None
