"""Client for LinkFlow (https://api.lnkfl.sbs), the shortlink service in
use -- see https://api.lnkfl.sbs/developers and docs/youtube-shorts-cta-link.md.

Normalizes LinkFlow's response shape (`shortUrl` with no scheme, `slug`) to
the generic {"short_url": ..., "code": ...} shape the rest of this codebase
depends on (ShortlinkService, ShortlinkRepository) -- swapping to a
different provider later means changing this file, not those callers."""

import requests

from .http_service_client import HttpServiceClient


class ShortlinkClient:
    def __init__(
        self, base_url: str, api_key: str, *, http: HttpServiceClient | None = None
    ):
        if not api_key or not api_key.strip():
            raise ValueError("api_key is required")
        self.http = http or HttpServiceClient(
            base_url, headers={"Authorization": f"Bearer {api_key}"}
        )

    def create(self, long_url: str, *, slug: str | None = None) -> dict:
        payload = {"destinationUrl": long_url}
        if slug:
            payload["slug"] = slug
        try:
            body = self.http.request_json("POST", "/links", json=payload)
        except requests.HTTPError as exc:
            error = (
                (exc.response.json().get("error") or {})
                if exc.response is not None
                else {}
            )
            code = error.get("code", "UNKNOWN")
            message = error.get("message", str(exc))
            raise RuntimeError(f"LinkFlow error {code}: {message}") from exc
        short_url = body["shortUrl"]
        if not short_url.startswith(("http://", "https://")):
            short_url = f"https://{short_url}"
        return {"short_url": short_url, "code": body.get("slug")}
