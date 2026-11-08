"""Shared-secret check for every story-api route (see api/app.py)."""

import hmac
import re

from fastapi import Header, HTTPException, Request
from settings import Config

config = Config()

# yb-integration fetches the finished render from this route to upload it to
# YouTube and sends no token, so it must stay reachable without one. Any
# other route needs X-Story-Api-Token once STORY_API_TOKEN is set.
_PUBLIC_VIDEO_FILE_PATH = re.compile(r"^/story-intelligence/clusters/[^/]+/video/file$")


def verify_token(request: Request, x_story_api_token: str = Header(default="")):
    if not config.STORY_API_TOKEN:
        return
    if request.method == "GET" and _PUBLIC_VIDEO_FILE_PATH.match(request.url.path):
        return
    if not hmac.compare_digest(x_story_api_token, config.STORY_API_TOKEN):
        raise HTTPException(401, "Invalid or missing X-Story-Api-Token")
