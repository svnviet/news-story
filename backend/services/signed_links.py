"""Short-lived signed links, so a browser <video> element can stream a file
from a route that normally needs the X-Story-Api-Token header (a media element
cannot send custom headers). The link is bound to one resource and expires; the
signing key is the service token, which never appears in the URL."""

import hashlib
import hmac
import time


def _digest(secret: str, resource: str, expires: int) -> str:
    return hmac.new(secret.encode(), f"{resource}.{expires}".encode(), hashlib.sha256).hexdigest()


def sign(secret: str, resource: str, ttl_seconds: int = 3600, now: float | None = None) -> dict:
    expires = int((time.time() if now is None else now) + ttl_seconds)
    return {"exp": expires, "sig": _digest(secret, resource, expires)}


def verify(secret: str, resource: str, exp: str | int | None, sig: str | None, now: float | None = None) -> bool:
    if not secret or not sig or exp is None:
        return False
    try:
        expires = int(exp)
    except (TypeError, ValueError):
        return False
    if expires < (time.time() if now is None else now):
        return False
    return hmac.compare_digest(_digest(secret, resource, expires), sig)
