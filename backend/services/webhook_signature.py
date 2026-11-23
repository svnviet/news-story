"""HMAC signature for inbound webhooks, shared by every webhook source.

Header `X-Webhook-Signature: t=<unix seconds>,v1=<hex>` where
v1 = HMAC-SHA256(secret, f"{t}.".encode() + raw_body). The timestamp is part of
the signed text, so a captured request cannot be replayed after
`max_skew_seconds`. Several `v1=` entries are accepted so the sender can rotate
a secret without downtime.
"""

import hashlib
import hmac
import time


class WebhookSignatureError(Exception):
    pass


def sign(secret: str, body: bytes, timestamp: int | None = None) -> str:
    """Header value for `body`. Used by tests and by senders written in Python."""
    timestamp = int(time.time()) if timestamp is None else int(timestamp)
    digest = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify(
    secret: str,
    header: str,
    body: bytes,
    *,
    max_skew_seconds: int = 300,
    now: float | None = None,
) -> None:
    """Raises WebhookSignatureError (with a reason that is safe to return)."""
    if not secret:
        raise WebhookSignatureError("no secret configured")
    parts = [p.strip().split("=", 1) for p in (header or "").split(",") if "=" in p]
    timestamps = [v for k, v in parts if k == "t"]
    signatures = [v for k, v in parts if k == "v1"]
    if len(timestamps) != 1 or not signatures:
        raise WebhookSignatureError("malformed signature header")
    try:
        timestamp = int(timestamps[0])
    except ValueError as exc:
        raise WebhookSignatureError("malformed signature header") from exc
    current = time.time() if now is None else now
    if abs(current - timestamp) > max_skew_seconds:
        raise WebhookSignatureError("timestamp outside the allowed window")
    expected = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in signatures):
        raise WebhookSignatureError("signature mismatch")
