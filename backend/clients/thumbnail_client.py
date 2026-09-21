"""Client for the thumbnail-compositing service (https://im.vimob.sbs).

POST /api/v1/thumbnails only returns an image_id, not the composited image
itself -- the caller must fetch the actual result from
GET /api/v1/images/{image_id}. create() resolves that into a ready-to-use
"url" so callers never need to know about the two-step handoff."""

import requests

from .http_service_client import HttpServiceClient


class ThumbnailClient:
    def __init__(self, base_url: str, *, http: HttpServiceClient | None = None):
        self.http = http or HttpServiceClient(base_url)

    def create(
        self,
        image_bytes: bytes,
        text: str,
        *,
        width: int | None = None,
        height: int | None = None,
        filename: str = "source.jpg",
        content_type: str = "image/jpeg",
    ) -> dict:
        """Uploads a source image + short overlay text, returns the service's
        {id, status, width, height, format, image_id} plus a resolved "url"
        for the composited result."""
        data = {"text": text}
        if width is not None:
            data["width"] = str(width)
        if height is not None:
            data["height"] = str(height)
        body = self.http.request_json(
            "POST",
            "/api/v1/thumbnails",
            data=data,
            files={"image": (filename, image_bytes, content_type)},
        )
        return {**body, "url": self.image_url(body["image_id"])}

    def image_url(self, image_id: str) -> str:
        return f"{self.http.base_url}/api/v1/images/{image_id}"

    @staticmethod
    def fetch_source_image(image_url: str, *, timeout_seconds: float = 30) -> bytes:
        """Downloads the candidate image bytes to upload as the "image" part
        above -- the service takes a file upload, not a URL reference, so
        whatever URL the image originally lives at (vimo-ai's own image
        search result, a cluster's own source-article image, etc.) has to be
        fetched here first."""
        response = requests.get(image_url, timeout=timeout_seconds)
        response.raise_for_status()
        return response.content
