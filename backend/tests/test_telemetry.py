import time

import mongomock
import pytest
from repositories.video_job_repository import VideoJobRepository
from services.observability import Telemetry
from services.video_workflow_tracer import (
    WORKFLOW_ID,
    VideoWorkflowTracer,
    run_context,
    trace_id_for,
)

from tests.fake_obs import FakeObs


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


def test_without_credentials_everything_is_a_noop(monkeypatch):
    monkeypatch.delenv("OBSKIT_PLATFORM_URL", raising=False)
    monkeypatch.delenv("OBSKIT_API_KEY", raising=False)
    t = Telemetry()
    t.initialize()
    assert not t.enabled
    assert t.worker("policy") is None
    assert t.tracker() is None
    with t.cycle("policy"):
        pass
    t.shutdown()


def test_registers_service_with_the_fixed_instance_id(telemetry, obs_env):
    assert obs_env.wait_for(
        lambda: any(p == "/services/register" for p, _, _ in obs_env.requests)
    )
    body = next(b for p, b, _ in obs_env.requests if p == "/services/register")
    assert body["service_name"] == "story-intelligence"
    assert body["instance_id"] == "story-intelligence-api"
    key = next(h for p, _, h in obs_env.requests if p == "/services/register")
    assert key.get("X-API-Key") == "test-key"


def test_cycle_reports_running_then_completed_with_worker_and_trace(telemetry, obs_env):
    telemetry.worker("policy")
    with telemetry.cycle("policy", kind="test"):
        pass
    assert obs_env.wait_for(lambda: len(obs_env.jobs()) >= 2)
    running, completed = obs_env.jobs()[:2]
    assert (running["status"], completed["status"]) == ("RUNNING", "COMPLETED")
    assert running["worker_name"] == "policy"
    assert running["external_job_id"] == completed["external_job_id"]
    assert completed["trace_id"]


def test_failed_cycle_reports_failed_with_error_and_reraises(telemetry, obs_env):
    telemetry.worker("policy")
    with pytest.raises(RuntimeError):
        with telemetry.cycle("policy"):
            raise RuntimeError("boom")
    assert obs_env.wait_for(lambda: any(j["status"] == "FAILED" for j in obs_env.jobs()))
    failed = next(j for j in obs_env.jobs() if j["status"] == "FAILED")
    assert failed["error"]["message"] == "boom"


def test_dead_platform_never_slows_or_breaks_the_service(monkeypatch):
    monkeypatch.setenv("OBSKIT_PLATFORM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("OBSKIT_API_KEY", "test-key")
    t = Telemetry()
    started = time.perf_counter()
    t.initialize()
    t.worker("policy")
    for _ in range(50):
        with t.cycle("policy"):
            pass
    assert time.perf_counter() - started < 3
    t.shutdown()


def _plan():
    return {"story_plan": {"headline": "h"}}


def _output():
    return {"videoUri": "u", "contentHash": "c", "fileSize": 1, "durationMs": 1000}


def _step_events(obs_env, kind):
    return [e for e in obs_env.events() if e["event_type"] == kind]


@pytest.fixture
def repo(telemetry):
    VideoJobRepository.clear_listeners()
    VideoJobRepository.add_listener(VideoWorkflowTracer(telemetry).on_event)
    yield VideoJobRepository(mongomock.MongoClient().db)
    VideoJobRepository.clear_listeners()


def test_video_generation_is_one_workflow_with_script_render_upload_steps(repo, obs_env):
    repo.set_generating("c1", "p1", _plan())
    run_id = repo.get("c1")["video_generation_id"]
    repo.mark_script_ready("c1")
    repo.mark_script_approved("c1")
    repo.mark_video_ready("c1", _output())
    repo.mark_uploading("c1")
    repo.mark_published("c1", "https://youtu.be/x")

    assert obs_env.wait_for(
        lambda: any(e["event_type"] == "WORKFLOW_COMPLETED" for e in obs_env.events())
    )
    events = obs_env.events()
    assert {e["context"]["workflow_run_id"] for e in events} == {run_id}
    assert {e["context"]["workflow_id"] for e in events} == {WORKFLOW_ID}
    assert {e["context"]["trace_id"] for e in events} == {trace_id_for(run_id)}
    sequence = [
        (e["event_type"], e["context"].get("step_id"))
        for e in events
        if e["event_type"].startswith(("STEP", "WORKFLOW"))
    ]
    assert sequence == [
        ("WORKFLOW_STARTED", None),
        ("STEP_STARTED", "script"),
        ("STEP_COMPLETED", "script"),
        ("STEP_STARTED", "render"),
        ("STEP_COMPLETED", "render"),
        ("STEP_STARTED", "upload"),
        ("STEP_COMPLETED", "upload"),
        ("WORKFLOW_COMPLETED", None),
    ]


def test_retry_is_attempt_two_of_the_same_step(repo, obs_env):
    repo.set_generating("c1", "p1", _plan())
    repo.mark_script_ready("c1")
    repo.mark_script_approved("c1")
    repo.mark_video_failed("c1", "ffmpeg exited 69", stage="VIDEO_RENDERING")
    repo.mark_retrying("c1", stage="VIDEO_RENDERING")

    assert obs_env.wait_for(
        lambda: len([e for e in _step_events(obs_env, "STEP_STARTED")]) >= 3
    )
    render = [
        e for e in obs_env.events() if e["context"].get("step_id") == "render"
    ]
    assert [e["event_type"] for e in render] == [
        "STEP_STARTED",
        "STEP_FAILED",
        "STEP_STARTED",
    ]
    assert [e["context"]["step_attempt_id"].rsplit(":", 1)[1] for e in render] == [
        "1",
        "1",
        "2",
    ]
    failed = next(e for e in render if e["event_type"] == "STEP_FAILED")
    assert "ffmpeg" in failed["data"]["error"]["message"]


def test_script_phase_failure_fails_the_script_step(repo, obs_env):
    repo.set_generating("c1", "p1", _plan())
    repo.mark_video_failed("c1", "bad script", stage="SCRIPT_GENERATION")
    assert obs_env.wait_for(
        lambda: any(e["event_type"] == "STEP_FAILED" for e in obs_env.events())
    )
    failed = next(e for e in obs_env.events() if e["event_type"] == "STEP_FAILED")
    assert failed["context"]["step_id"] == "script"


def test_listener_errors_never_break_a_state_transition():
    VideoJobRepository.clear_listeners()
    VideoJobRepository.add_listener(lambda event: 1 / 0)
    try:
        repo = VideoJobRepository(mongomock.MongoClient().db)
        job = repo.set_generating("c1", "p1", _plan())
        assert job["status"] == "GENERATING"
    finally:
        VideoJobRepository.clear_listeners()


def test_outgoing_calls_carry_the_runs_trace_headers(obs_env):
    from unittest.mock import Mock

    from services.observability import telemetry as global_telemetry

    import requests
    from clients import HttpServiceClient

    global_telemetry.initialize()  # run_context follows the process-wide instance
    try:
        session = Mock(spec=requests.Session)
        session.request.return_value = Mock(spec=requests.Response)
        client = HttpServiceClient("https://svc.test", session=session)
        with run_context("video_abc"):
            client.request("GET", "/x")
        headers = session.request.call_args.kwargs["headers"]
        assert headers["traceparent"].split("-")[1] == trace_id_for("video_abc")
        assert headers["x-obskit-workflow-run-id"] == "video_abc"
        assert headers["x-obskit-workflow-id"] == WORKFLOW_ID

        session.request.reset_mock()
        client.request("GET", "/x")  # no active run: nothing is added
        assert "traceparent" not in (session.request.call_args.kwargs["headers"] or {})
    finally:
        global_telemetry.shutdown()


def test_submit_creates_the_vimo_project_inside_the_runs_context(obs_env, monkeypatch):
    """The run id exists before the create call, so vimo-ai receives this
    run's workflow headers on create and reports its first stages into it."""
    from types import SimpleNamespace
    from unittest.mock import Mock

    from repositories import ClusterRepository
    from services.observability import telemetry as global_telemetry
    from services.video_publish_service import VideoPublishService
    from svn_obskit import current_context

    global_telemetry.initialize()
    db = mongomock.MongoClient().db
    db.story_clusters.insert_one({"cluster_id": "c1"})
    jobs = VideoJobRepository(db)
    jobs.set_draft("c1", _plan())
    seen = {}

    def create_video_project(request, *, idempotency_key):
        ctx = current_context()
        seen.update(run_id=ctx.workflow_run_id, workflow_id=ctx.workflow_id)
        return {"video_project_id": "p1"}

    vimo = Mock(create_video_project=create_video_project)
    pipeline = SimpleNamespace(
        video_jobs=jobs, vimo_client=vimo, youtube_client=None, clusters=ClusterRepository(db)
    )
    service = VideoPublishService(pipeline, db)
    monkeypatch.setattr(service, "_run_poll", lambda *a, **k: None)

    job = service.submit("c1")

    assert seen["workflow_id"] == WORKFLOW_ID
    assert seen["run_id"] == job["video_generation_id"]
    stored = db.cluster_video_generations.find_one({"video_generation_id": seen["run_id"]})
    assert stored["vimo_project_id"] == "p1"
