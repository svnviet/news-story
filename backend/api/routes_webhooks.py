"""One inbound webhook endpoint for every source: POST
/story-intelligence/webhooks/{source}.

Not behind X-Story-Api-Token (the sender has no such token); each source has its
own HMAC secret instead (services/webhook_signature.py). A source with no secret
configured answers 503 and is effectively off. Handlers live in
services/*_webhook_handlers.py and are registered on the dispatcher.
"""

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, Request
from services.recap_group_service import RecapGroupError
from services.webhook_signature import WebhookSignatureError, verify, verify_vimo

from .responses import MongoJSONResponse

log = logging.getLogger("story_api.webhooks")
MAX_BODY_BYTES = 64 * 1024
SIGNATURE_HEADER = "x-webhook-signature"


def _verify_generic(secret, headers, body, max_skew_seconds):
    verify(secret, headers.get(SIGNATURE_HEADER, ""), body, max_skew_seconds=max_skew_seconds)


def _verify_vimo(secret, headers, body, max_skew_seconds):
    verify_vimo(secret, headers, body, max_skew_seconds=max_skew_seconds)


# Sources whose sender uses its own signing scheme; everything else uses X-Webhook-Signature.
VERIFIERS = {"vimo": _verify_vimo}


def create_webhooks_router(dispatcher, secrets: dict[str, str], max_skew_seconds=300):
    router = APIRouter()

    @router.post("/story-intelligence/webhooks/{source}")
    async def receive(source: str, request: Request):
        if not dispatcher.has_source(source):
            raise HTTPException(404, f"unknown webhook source {source!r}")
        secret = secrets.get(source)
        if not secret:
            raise HTTPException(503, f"webhook source {source!r} is not configured")
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, "webhook body too large")
        try:
            VERIFIERS.get(source, _verify_generic)(
                secret, request.headers, body, max_skew_seconds
            )
        except WebhookSignatureError as exc:
            log.warning("webhook %s rejected: %s", source, exc)
            raise HTTPException(401, "invalid webhook signature") from exc
        try:
            event = json.loads(body)
        except ValueError as exc:
            raise HTTPException(400, "body is not valid JSON") from exc
        if isinstance(event, dict) and "type" not in event and isinstance(event.get("event"), str):
            event["type"] = event["event"]  # vimo-ai names the event `event`
        if (
            not isinstance(event, dict)
            or not isinstance(event.get("type"), str)
            or not isinstance(event.get("data", {}), dict)
        ):
            raise HTTPException(400, "event needs a string `type` and an object `data`")
        try:
            # Handlers call other services over HTTP, so keep them off the event loop.
            result = await asyncio.to_thread(dispatcher.dispatch, source, event)
        except RecapGroupError as exc:
            # 5xx makes the sender retry, which is what we want for an upstream hiccup.
            raise HTTPException(exc.status_code, str(exc)) from exc
        return MongoJSONResponse({"received": True, "event_id": event.get("event_id"), **result})

    return router
