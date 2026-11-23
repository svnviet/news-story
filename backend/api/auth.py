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
_PUBLIC_VIDEO_FILE_PATH = re.compile(r"^/story-intelligence/clusters/[^/]+/video/file$")


# A recap video can also be opened with a short-lived signed link (POST
# .../video-link), because <video src> cannot send the token header.
_RECAP_VIDEO_PATH = re.compile(r"^/story-intelligence/recap-groups/([^/]+)/video$")


def verify_token(request: Request, x_story_api_token: str = Header(default="")):
    if not config.STORY_API_TOKEN:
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
    if not hmac.compare_digest(x_story_api_token, config.STORY_API_TOKEN):
        raise HTTPException(401, "Invalid or missing X-Story-Api-Token")
