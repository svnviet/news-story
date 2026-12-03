"""Shared inbound webhook endpoint + the shared background poll for recaps."""

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from services import auto_publish_worker_loop
from services.recap_group_service import RecapUpstreamError
from services.vimo_webhook_handlers import VimoWebhookHandlers
from services.webhook_dispatcher import WebhookDispatcher
from services.webhook_signature import WebhookSignatureError, sign, sign_vimo, verify

from api.routes_webhooks import create_webhooks_router
from tests.test_recap_groups import NOW, FakeVimo, _build, db  # noqa: F401  (db is a fixture)

SECRET = "s3cret"


def _post(client, source, payload, *, secret=SECRET, timestamp=None, raw=None):
    body = raw if raw is not None else json.dumps(payload).encode()
    headers = {}
    if secret and source == "vimo":
        headers = sign_vimo(secret, body, timestamp)
    elif secret:
        headers = {"X-Webhook-Signature": sign(secret, body, timestamp)}
    return client.post(f"/story-intelligence/webhooks/{source}", content=body, headers=headers)


# --- signature ----------------------------------------------------------------


def test_signature_round_trip_and_tampering():
    body = b'{"type":"composition.completed"}'
    header = sign(SECRET, body, 1_000)
    verify(SECRET, header, body, now=1_000)
    with pytest.raises(WebhookSignatureError, match="mismatch"):
        verify(SECRET, header, body + b" ", now=1_000)
    with pytest.raises(WebhookSignatureError, match="mismatch"):
        verify("other", header, body, now=1_000)


def test_signature_rejects_stale_malformed_and_missing_and_accepts_rotation():
    body = b"{}"
    header = sign(SECRET, body, 1_000)
    with pytest.raises(WebhookSignatureError, match="window"):
        verify(SECRET, header, body, now=1_000 + 301)
    for bad in ("", "garbage", "t=abc,v1=00", "v1=00", "t=1000"):
        with pytest.raises(WebhookSignatureError, match="malformed"):
            verify(SECRET, bad, body, now=1_000)
    # secret rotation: the sender signs with the old and the new secret
    rotated = sign("old", body, 1_000) + "," + sign(SECRET, body, 1_000).split(",", 1)[1]
    verify(SECRET, rotated, body, now=1_000)
    with pytest.raises(WebhookSignatureError):
        verify("", header, body, now=1_000)


# --- dispatcher -----------------------------------------------------------------


def test_dispatcher_prefers_the_longest_prefix_and_ignores_unknown_types():
    dispatcher = WebhookDispatcher()
    dispatcher.register("vimo", "composition.", lambda e: {"which": "general"})
    dispatcher.register("vimo", "composition.completed", lambda e: {"which": "specific"})
    assert dispatcher.dispatch("vimo", {"type": "composition.completed"}) == {"which": "specific"}
    assert dispatcher.dispatch("vimo", {"type": "composition.failed"}) == {"which": "general"}
    assert dispatcher.dispatch("vimo", {"type": "other.thing"}) == {
        "handled": False, "reason": "unknown_event_type",
    }
    assert dispatcher.has_source("vimo") and not dispatcher.has_source("nope")


# --- the HTTP endpoint ------------------------------------------------------------


@pytest.fixture
def hook(db):
    service, vimo = _build(db)
    publisher = Mock()
    dispatcher = WebhookDispatcher()
    VimoWebhookHandlers(service, service.video_jobs, publisher).register(dispatcher, "vimo")
    app = FastAPI()  # no verify_token: the endpoint is authenticated by its signature
    app.include_router(create_webhooks_router(dispatcher, {"vimo": SECRET, "off": ""}))
    dispatcher.register("off", "x.", lambda e: {})
    client = TestClient(app)
    gid = service.trigger_weekly(now=NOW)["group"]["group_id"]
    service.send(gid)
    return client, service, vimo, publisher, gid


def test_completion_webhook_refreshes_the_recap_group_from_vimo(hook):
    client, service, vimo, _, gid = hook
    vimo.remote_status = "COMPLETED"
    reply = _post(client, "vimo", {
        "event_id": "evt_1", "type": "composition.completed",
        "data": {"composition_id": "comp-1", "status": "COMPLETED"},
    })
    assert reply.status_code == 200
    assert reply.json() == {
        "received": True, "event_id": "evt_1", "handled": True, "group_id": gid, "status": "completed",
    }
    assert service.get(gid)["status"] == "completed"


def test_the_payload_status_is_never_trusted(hook):
    client, service, vimo, _, gid = hook
    vimo.remote_status = "RENDERING"  # vimo-ai's real state
    reply = _post(client, "vimo", {
        "type": "composition.completed", "data": {"composition_id": "comp-1", "status": "COMPLETED"},
    })
    assert reply.json()["status"] == "rendering"
    assert service.get(gid)["status"] == "rendering"


def test_a_repeated_webhook_is_harmless(hook):
    client, service, vimo, _, gid = hook
    vimo.remote_status = "COMPLETED"
    payload = {"type": "composition.completed", "data": {"composition_id": "comp-1"}}
    first = _post(client, "vimo", payload).json()
    revision = service.get(gid)["revision"]
    second = _post(client, "vimo", payload).json()
    assert first["status"] == second["status"] == "completed"
    assert service.get(gid)["revision"] == revision  # nothing was rewritten the second time


def test_unknown_things_are_acknowledged_not_failed(hook):
    client, *_ = hook
    assert _post(client, "vimo", {"type": "composition.completed", "data": {"composition_id": "nope"}}).json()["reason"] == "unknown_composition"
    assert _post(client, "vimo", {"type": "composition.completed", "data": {}}).json()["reason"] == "missing_composition_id"
    assert _post(client, "vimo", {"type": "something.else", "data": {}}).json()["reason"] == "unknown_event_type"
    assert _post(client, "vimo", {"type": "video_project.completed", "data": {"video_project_id": "nope"}}).json()["reason"] == "unknown_video_project"
    assert _post(client, "vimo", {"type": "something.else", "data": {}}).status_code == 200  # never a retry-inducing error


def test_authentication_and_validation_errors(hook):
    client, *_ = hook
    event = {"type": "composition.completed", "data": {"composition_id": "comp-1"}}
    assert _post(client, "vimo", event, secret=None).status_code == 401  # unsigned
    assert _post(client, "vimo", event, secret="wrong").status_code == 401
    assert _post(client, "vimo", event, timestamp=int(time.time()) - 3600).status_code == 401  # replay
    assert _post(client, "nope", event).status_code == 404
    assert _post(client, "off", {"type": "x.y", "data": {}}).status_code == 503  # no secret set
    assert _post(client, "vimo", None, raw=b"not json").status_code == 400
    assert _post(client, "vimo", None, raw=b'{"data": {}}').status_code == 400  # no type
    assert _post(client, "vimo", None, raw=b'{"type": "a.b", "data": []}').status_code == 400
    assert _post(client, "vimo", None, raw=b"{" + b" " * 70_000 + b"}").status_code == 413


def test_video_project_webhook_reattaches_a_poller_only_while_generating(hook):
    client, service, _, publisher, _ = hook
    service.video_jobs.collection.update_one({"cluster_id": "w1"}, {"$set": {"status": "GENERATING"}})
    reply = _post(client, "vimo", {"type": "video_project.completed", "data": {"video_project_id": "proj-w1"}})
    assert reply.json()["action"] == "poll_attached"
    publisher.continue_polling.assert_called_once_with("w1", "proj-w1", "gen-w1")

    publisher.reset_mock()
    again = _post(client, "vimo", {"type": "video_project.completed", "data": {"video_project_id": "proj-p1"}})
    assert again.json()["action"] == "none"  # already PUBLISHED: nothing to poll
    publisher.continue_polling.assert_not_called()


def test_an_upstream_failure_is_a_5xx_so_the_sender_retries(hook):
    client, service, vimo, _, _ = hook

    def boom(composition_id):
        raise RuntimeError("vimo down")

    vimo.get_composition = boom
    reply = _post(client, "vimo", {"type": "composition.completed", "data": {"composition_id": "comp-1"}})
    assert reply.status_code == RecapUpstreamError.status_code


# --- background poll (reconcile) -----------------------------------------------------


def test_reconcile_finishes_a_group_nobody_asked_about(db):
    service, vimo = _build(db)
    gid = service.trigger_weekly(now=NOW)["group"]["group_id"]
    service.send(gid)
    assert service.has_in_flight()
    assert service.reconcile(3600)["changed"] == 1  # sent -> rendering
    assert service.get(gid)["status"] == "rendering"
    assert service.reconcile(3600)["changed"] == 0  # nothing new

    vimo.remote_status = "COMPLETED"
    counts = service.reconcile(3600)
    assert counts == {"checked": 1, "changed": 1, "timed_out": 0, "errors": 0}
    assert service.get(gid)["status"] == "completed" and not service.has_in_flight()
    assert service.reconcile(3600)["checked"] == 0


def test_reconcile_fails_a_group_stuck_past_the_render_limit(db):
    service, _ = _build(db)
    gid = service.trigger_weekly(now=NOW)["group"]["group_id"]
    service.send(gid)
    long_ago = datetime.now(timezone.utc) - timedelta(hours=4)
    service.groups.collection.update_one(
        {"group_id": gid}, {"$set": {"vimo.sent_at": long_ago.replace(tzinfo=None)}}  # naive, as Mongo returns it
    )
    counts = service.reconcile(3 * 3600)
    assert counts["timed_out"] == 1
    group = service.get(gid)
    assert group["status"] == "failed" and group["vimo"]["failure"]["code"] == "RENDER_TIMEOUT"


def test_reconcile_counts_an_unreachable_vimo_and_keeps_going(db):
    service, vimo = _build(db)
    gid = service.trigger_weekly(now=NOW)["group"]["group_id"]
    service.send(gid)

    def boom(composition_id):
        raise RuntimeError("vimo down")

    vimo.get_composition = boom
    assert service.reconcile(3600)["errors"] == 1
    assert service.get(gid)["status"] == "sent"  # untouched; the next tick tries again


# --- wired into the shared loop ----------------------------------------------------


def test_the_shared_reconcile_loop_also_polls_recaps(monkeypatch):
    calls = []

    class Recaps:
        def has_in_flight(self):
            return True

        def reconcile(self, max_age):
            calls.append(max_age)
            return {"checked": 1, "changed": 1, "timed_out": 0, "errors": 0}

    class Pipeline:
        recap_groups = Recaps()

    fake_publisher = Mock()
    fake_publisher.reconcile_generating.return_value = {}
    monkeypatch.setattr(auto_publish_worker_loop, "VideoPublishService", lambda *a, **k: fake_publisher)
    monkeypatch.setattr(auto_publish_worker_loop, "AutoPublishWorker", lambda *a, **k: Mock(run=lambda: {}))

    async def run_one_tick():
        wakeup = asyncio.Event()
        task = asyncio.create_task(
            auto_publish_worker_loop.run_auto_publish_worker_forever(Pipeline(), None, 3600, wakeup=wakeup)
        )
        for _ in range(100):
            if calls:
                break
            await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run_one_tick())
    assert calls == [auto_publish_worker_loop.Config.VIMO_MAX_RENDER_SECONDS]


def test_vimo_native_webhook_format_is_accepted(hook):
    client, service, vimo, _, gid = hook
    vimo.remote_status = "COMPLETED"
    body = json.dumps({
        "id": "evt_9", "event": "composition.completed", "resource_type": "composition",
        "resource_id": "comp-1", "created_at": "2026-11-23T08:00:00Z", "data": {"status": "COMPLETED"},
    }).encode()
    ok = client.post("/story-intelligence/webhooks/vimo", content=body, headers=sign_vimo(SECRET, body))
    assert ok.status_code == 200 and ok.json()["status"] == "completed"
    stale = client.post("/story-intelligence/webhooks/vimo", content=body,
                        headers=sign_vimo(SECRET, body, int(time.time()) - 3600))
    assert stale.status_code == 401
    forged = client.post("/story-intelligence/webhooks/vimo", content=body, headers=sign_vimo("x", body))
    assert forged.status_code == 401
