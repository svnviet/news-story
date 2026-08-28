"""Client for an external shortlink-creation service.

No provider is chosen/deployed yet (see docs/youtube-shorts-cta-link.md) --
this defines the contract callers depend on: POST {base_url}/shortlinks
with {"url": long_url} -> {"short_url": ..., "code": ...}. Whatever backs
that contract later (self-hosted redirect, third-party API) only needs an
adapter here, not a change to every caller."""

from .http_service_client import HttpServiceClient


class ShortlinkClient:
    def __init__(self, base_url: str, *, http: HttpServiceClient | None = None):
        self.http = http or HttpServiceClient(base_url)

    def create(self, long_url: str) -> dict:
        return self.http.request_json("POST", "/shortlinks", json={"url": long_url})
