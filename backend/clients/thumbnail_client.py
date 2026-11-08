"""Client for the thumbnail/image service (https://im.vimob.sbs): renders a
title over a background photo into a YouTube-ready thumbnail and serves the
result back by image_id."""

import requests

from .http_service_client import HttpServiceClient

MAX_BACKGROUND_BYTES = 10 * 1024 * 1024  # the service's own upload limit


class ThumbnailClient:
    def __init__(self, base_url: str, *, http: HttpServiceClient | None = None):
        self.http = http or HttpServiceClient(base_url)

    def image_url(self, image_id: str) -> str:
        """Public URL of a rendered thumbnail -- what yb-integration gets as
        thumbnail_url."""
        return f"{self.http.base_url}/api/v1/images/{image_id}"

    def download_background(self, url: str) -> tuple[bytes, str]:
        """(bytes, content_type) of a background photo, refusing anything
        over the service's 10 MB upload limit before sending it on."""
        response = self.http.session.get(url, timeout=self.http.timeout_seconds, stream=True)
        response.raise_for_status()
        data = response.raw.read(MAX_BACKGROUND_BYTES + 1, decode_content=True)
        if len(data) > MAX_BACKGROUND_BYTES:
            raise ValueError("Ảnh nền vượt quá 10 MB")
        content_type = response.headers.get("Content-Type", "image/jpeg").split(";")[0]
        return data, content_type

    def create(
        self,
        image: bytes,
        text: str,
        *,
        content_type: str = "image/jpeg",
        style: str | None = None,
        width: int | None = None,
        height: int | None = None,
        badge_text: str | None = None,
        footer_text: str | None = None,
    ) -> dict:
        """POST /api/v1/thumbnails. Returns the service's body (id, width,
        height, image_id, lines for banner) plus a ready-to-use `image_url`.
        None fields are omitted so the service's own defaults apply; an
        empty badge_text/footer_text is sent as-is, since "" hides them."""
        form = {
            key: str(value)
            for key, value in (
                ("text", text),
                ("style", style),
                ("width", width),
                ("height", height),
                ("badge_text", badge_text),
                ("footer_text", footer_text),
            )
            if value is not None
        }
        # requests encodes multipart text fields as UTF-8, which the service
        # requires -- diacritics become "?" otherwise.
        try:
            body = self.http.request_json(
                "POST",
                "/api/v1/thumbnails",
                data=form,
                files={"image": ("background", image, content_type)},
            )
        except requests.HTTPError as exc:
            detail = ""
            if exc.response is not None:
                try:
                    detail = exc.response.json().get("detail", "")
                except ValueError:
                    detail = exc.response.text
            raise ThumbnailServiceError(
                exc.response.status_code if exc.response is not None else 502,
                str(detail) or str(exc),
            ) from exc
        return {**body, "image_url": self.image_url(body["image_id"])}


class ThumbnailServiceError(RuntimeError):
    """The thumbnail service rejected the request; status is its HTTP code
    (422 for bad text/size, 415 for a non-JPEG/PNG/WEBP background)."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail
