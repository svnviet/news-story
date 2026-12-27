"""Shared-secret check for every story-api route (see api/app.py)."""

import hmac
import re

from fastapi import Header, HTTPException, Request
from services.signed_links import verify as verify_link
from settings import Config

config = Config()

# yb-integration fetches the finished render from this route to upload it to
# YouTube and sends no token, so it must stay reachable without one. Any
# other route needs X-Story-Api-Token once STORY_API_TOKEN is set.
_PUBLIC_VIDEO_FILE_PATH = re.compile(
    r"^/story-intelligence/"
    r"(clusters/[^/]+/video|clusters/[^/]+/videos/[^/]+|football/videos/[^/]+)/file$"
)


_EXPORT_PREFIX = "/story-intelligence/export/"


# A recap video can also be opened with a short-lived signed link (POST
# .../video-link), because <video src> cannot send the token header.
_RECAP_VIDEO_PATH = re.compile(r"^/story-intelligence/recap-groups/([^/]+)/video$")


# The /news-story/ dashboard sends no token. nginx's /story-api/ location sets
# this header on everything it forwards (overwriting whatever the browser
# sent). story-api listens on 127.0.0.1 only, so apart from nginx just local
# processes can send it. (The peer address is no use here: uvicorn's proxy
# headers handling replaces it with the browser's X-Forwarded-For address.)
UI_PROXY_HEADER = "x-story-ui-proxy"


def _from_ui_proxy(request) -> bool:
    if not config.STORY_API_TRUST_UI_PROXY:
        return False
    headers = getattr(request, "headers", None) or {}
    return headers.get(UI_PROXY_HEADER) == "1"


def verify_token(request: Request, x_story_api_token: str = Header(default="")):
    if not config.STORY_API_TOKEN:
        return
    reading = request.method in ("GET", "HEAD")
    # The UI proxy (public) may only read, and not the bulk export; anything
    # that changes or publishes something needs the full token.
    if reading and not request.url.path.startswith(_EXPORT_PREFIX) and _from_ui_proxy(request):
        return
    link = _RECAP_VIDEO_PATH.match(request.url.path)
    if request.method == "GET" and link and verify_link(
        config.STORY_API_TOKEN,
        f"recap-video:{link.group(1)}",
        request.query_params.get("exp"),
        request.query_params.get("sig"),
    ):
        return
    if request.method == "GET" and _PUBLIC_VIDEO_FILE_PATH.match(request.url.path):
        return
    if reading and config.STORY_API_READ_TOKEN and hmac.compare_digest(
        x_story_api_token.encode(), config.STORY_API_READ_TOKEN.encode()
    ):
        return
    if not hmac.compare_digest(x_story_api_token, config.STORY_API_TOKEN):
        raise HTTPException(401, "Invalid or missing X-Story-Api-Token")
