"""Client for news-collection's Flask app -- currently just builds the
/news/<source_item_key> landing-page URL (news_landing() in web/app.py),
not an HTTP call. Kept in the client layer anyway (not inlined in
dashboard_service.py) so every outbound reference to another service's URL
scheme goes through clients/, matching VimoClient/YouTubeIntegrationClient.
"""


class NewsCollectionClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def landing_url(self, source_item_key: str) -> str:
        return f"{self.base_url}/news/{source_item_key}"
