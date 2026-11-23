"""The weekly recap as one OBS workflow: select -> review -> render."""

import pytest
from services.observability import Telemetry
from services.recap_group_service import RecapGroupInvalid
from services.recap_workflow_tracer import (
    WORKFLOW_ID,
    RecapWorkflowTracer,
    trace_id_for,
)

from tests.fake_obs import FakeObs
from tests.test_recap_groups import NOW, FakeVimo, _build, db  # noqa: F401  (db is a fixture)


@pytest.fixture
def obs_env(monkeypatch):
    fake = FakeObs()
    monkeypatch.setenv("OBSKIT_PLATFORM_URL", fake.url)
    monkeypatch.setenv("OBSKIT_API_KEY", "test-key")
    monkeypatch.setenv("OBSKIT_INSTANCE_ID", "story-intelligence-api")
    yield fake
    fake.close()


@pytest.fixture
def telemetry(obs_env):
    t = Telemetry()
    t.initialize()
    yield t
    t.shutdown()


def _attempt(event):
    attempt_id = event["context"].get("step_attempt_id")
    return int(attempt_id.rsplit(":", 1)[1]) if attempt_id else None


def _flow(obs_env):
    """(event, step, attempt) in arrival order."""
    return [
        (e["event_type"], e["context"].get("step_id"), _attempt(e))
        for e in obs_env.events()
        if e["event_type"].startswith(("STEP", "WORKFLOW"))
    ]


def _wait_for(obs_env, event_type, count=1):
    assert obs_env.wait_for(
        lambda: sum(e["event_type"] == event_type for e in obs_env.events()) >= count
    )


def test_a_recap_is_one_workflow_select_review_render(db, telemetry, obs_env):
    service, vimo = _build(db, tracer=RecapWorkflowTracer(telemetry))
    gid = service.trigger_weekly(now=NOW)["group"]["group_id"]
    service.send(gid)
    vimo.remote_status = "COMPLETED"
    service.refresh_status(gid)

    _wait_for(obs_env, "WORKFLOW_COMPLETED")
    events = obs_env.events()
    assert {e["context"]["workflow_run_id"] for e in events} == {gid}
    assert {e["context"]["workflow_id"] for e in events} == {WORKFLOW_ID}
    assert {e["context"]["trace_id"] for e in events} == {trace_id_for(gid)}
    assert _flow(obs_env) == [
        ("WORKFLOW_STARTED", None, None),
        ("STEP_STARTED", "select", 1),
        ("STEP_COMPLETED", "select", 1),
        ("STEP_STARTED", "review", 1),
        ("STEP_COMPLETED", "review", 1),
        ("STEP_STARTED", "render", 1),
        ("STEP_COMPLETED", "render", 1),
        ("WORKFLOW_COMPLETED", None, None),
    ]


def test_failed_render_then_reopen_is_attempt_two_of_review_and_render(db, telemetry, obs_env):
    service, vimo = _build(db, tracer=RecapWorkflowTracer(telemetry))
    gid = service.trigger_weekly(now=NOW)["group"]["group_id"]
    service.send(gid)
    vimo.remote_status = "FAILED"
    service.refresh_status(gid)
    service.reopen(gid)
    service.send(gid)

    _wait_for(obs_env, "STEP_STARTED", count=5)
    assert obs_env.wait_for(lambda: len(_flow(obs_env)) >= 11)
    flow = _flow(obs_env)
    assert ("STEP_FAILED", "render", 1) in flow and ("WORKFLOW_FAILED", None, None) in flow
    assert flow[-3:] == [
        ("STEP_STARTED", "review", 2),
        ("STEP_COMPLETED", "review", 2),
        ("STEP_STARTED", "render", 2),
    ]


def test_a_failed_selection_fails_the_select_step_and_the_workflow(db, telemetry, obs_env):
    service, _ = _build(db, tracer=RecapWorkflowTracer(telemetry))

    def boom(*args, **kwargs):
        raise RuntimeError("mongo down")

    service.selector.select = boom
    with pytest.raises(RuntimeError):
        service.trigger_weekly(now=NOW)

    _wait_for(obs_env, "WORKFLOW_FAILED")
    flow = _flow(obs_env)
    assert flow[:2] == [("WORKFLOW_STARTED", None, None), ("STEP_STARTED", "select", 1)]
    assert ("STEP_FAILED", "select", 1) in flow and flow[-1] == ("WORKFLOW_FAILED", None, None)
    assert service.list() == []


def test_a_bad_cluster_in_a_manual_group_leaves_no_group_and_a_failed_select(db, telemetry, obs_env):
    service, _ = _build(db, tracer=RecapWorkflowTracer(telemetry))
    with pytest.raises(Exception):
        service.create("Tay", ["does-not-exist"])
    _wait_for(obs_env, "WORKFLOW_FAILED")
    assert service.list() == []


def test_merged_source_group_ends_its_workflow_as_cancelled(db, telemetry, obs_env):
    service, _ = _build(db, tracer=RecapWorkflowTracer(telemetry))
    a = service.create("A", ["w1"])["group_id"]
    b = service.create("B", ["p1"])["group_id"]
    service.merge(a, [b])
    _wait_for(obs_env, "WORKFLOW_CANCELLED")
    cancelled = [e for e in obs_env.events() if e["event_type"] == "WORKFLOW_CANCELLED"]
    assert cancelled[0]["context"]["workflow_run_id"] == b


def test_calls_to_vimo_carry_the_recaps_workflow_context(db, telemetry):
    from svn_obskit import current_context

    seen = {}

    class SpyVimo(FakeVimo):
        def create_composition(self, request, *, idempotency_key):
            ctx = current_context()
            seen.update(run_id=ctx.workflow_run_id, workflow_id=ctx.workflow_id, trace_id=ctx.trace_id)
            return super().create_composition(request, idempotency_key=idempotency_key)

    service, _ = _build(db, vimo=SpyVimo(), tracer=RecapWorkflowTracer(telemetry))
    gid = service.trigger_weekly(now=NOW)["group"]["group_id"]
    service.send(gid)
    assert seen == {"run_id": gid, "workflow_id": WORKFLOW_ID, "trace_id": trace_id_for(gid)}


def test_without_obs_the_recap_works_and_the_tracer_is_inert(db):
    tracer = RecapWorkflowTracer(Telemetry())  # never initialized
    service, vimo = _build(db, tracer=tracer)
    gid = service.trigger_weekly(now=NOW)["group"]["group_id"]
    assert service.send(gid)["status"] == "sent"
    with pytest.raises(RecapGroupInvalid):
        service.send(service.create("nhỏ", ["w1"])["group_id"])
