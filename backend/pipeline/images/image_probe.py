"""Can this image URL actually be downloaded and shown?

A crawled article may point at an image that is gone (404/410), blocked
(401/403), an HTML error page served with 200, or a 1x1 tracking pixel. Such
an image must not be attached to a cluster: the video service would fetch it
and fail, or show a blank frame.

The probe downloads only the first bytes (Range request) and checks the
status, the bytes' magic number and a minimum size. Verdicts:

- ok       -- downloaded and it is an image.
- broken   -- definitively not viewable (4xx, not an image, too small, bad URL).
- unknown  -- could not tell (timeout, connection error, 429/5xx). Never a
              reason to detach an image that was already attached.

Crawled URLs are untrusted input, so hosts that resolve to a private,
loopback or link-local address are refused (no server-side request forgery).
"""

import ipaddress
import logging
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

OK, BROKEN, UNKNOWN = "ok", "broken", "unknown"
_USER_AGENT = "Mozilla/5.0 (compatible; StoryIntelligenceImageCheck/1.0)"


@dataclass(frozen=True)
class ProbeResult:
    status: str
    reason: str = ""
    content_type: str | None = None
    size: int | None = None


def _sniff(head: bytes) -> str | None:
    """Image format from the first bytes, or None when it is not an image."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis", b"heic", b"heix"):
        return "image/avif" if head[8:11] == b"avi" else "image/heic"
    if head.startswith(b"BM"):
        return "image/bmp"
    return None


def _is_public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        ):
            return False
    return bool(infos)


class ImageProbe:
    def __init__(
        self,
        session=None,
        timeout=(3.0, 6.0),
        max_bytes=65536,
        min_bytes=512,
        attempts=2,
        retry_delay=0.5,
        max_workers=8,
        host_check=_is_public_host,
    ):
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.min_bytes = min_bytes
        self.attempts = attempts
        self.retry_delay = retry_delay
        self.max_workers = max_workers
        self.host_check = host_check

    def check(self, url: str) -> ProbeResult:
        parsed = urlparse(url or "")
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return ProbeResult(BROKEN, "invalid_url")
        if not self.host_check(parsed.hostname):
            return ProbeResult(BROKEN, "blocked_host")
        result = ProbeResult(UNKNOWN, "not_tried")
        for attempt in range(self.attempts):
            result = self._fetch(url)
            if result.status != UNKNOWN:
                return result
            if attempt + 1 < self.attempts:
                time.sleep(self.retry_delay)
        return result

    def check_many(self, urls) -> dict[str, ProbeResult]:
        unique = list(dict.fromkeys(urls))
        if not unique:
            return {}
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(unique))) as pool:
            return dict(zip(unique, pool.map(self.check, unique)))

    def _fetch(self, url: str) -> ProbeResult:
        try:
            response = self.session.get(
                url,
                headers={
                    "User-Agent": _USER_AGENT,
                    "Range": f"bytes=0-{self.max_bytes - 1}",
                    "Accept": "image/*,*/*;q=0.5",
                },
                timeout=self.timeout,
                stream=True,
                allow_redirects=True,
            )
        except requests.RequestException as exc:
            return ProbeResult(UNKNOWN, type(exc).__name__)
        try:
            final_host = urlparse(response.url or url).hostname
            if final_host and not self.host_check(final_host):
                return ProbeResult(BROKEN, "blocked_host")
            code = response.status_code
            if code in (429, 408) or code >= 500:
                return ProbeResult(UNKNOWN, f"http_{code}")
            if code not in (200, 206):
                return ProbeResult(BROKEN, f"http_{code}")
            try:
                body = b""
                for chunk in response.iter_content(8192):
                    body += chunk
                    if len(body) >= self.max_bytes:
                        break
            except requests.RequestException as exc:
                return ProbeResult(UNKNOWN, type(exc).__name__)
            declared = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            sniffed = _sniff(body[:16])
            if sniffed is None and declared != "image/svg+xml":
                return ProbeResult(BROKEN, "not_an_image", declared or None, len(body))
            # Fewer bytes than the range asked for means the whole file was
            # read, so a body under min_bytes is a tracking pixel or stub.
            size = len(body)
            if size < self.min_bytes:
                return ProbeResult(BROKEN, "too_small", sniffed or declared, size)
            return ProbeResult(OK, "", sniffed or declared, size)
        finally:
            response.close()
