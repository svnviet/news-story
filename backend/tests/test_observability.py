import logging
import time

from api.observability import ObskitReporter


class FakeReporter(ObskitReporter):
    def __init__(self, workers=()):
        super().__init__("https://obs.test", "key", service_name="svc", instance_id="svc-api")
        for name in workers:
            self.worker(name)
        self.calls = []

    def _post(self, path, body):
        self.calls.append((path, body))
        if path == "/services/register":
            return {"service_id": "S1"}
        if path == "/workers/register":
            return {"id": "W-" + body["worker_name"]}
        return {}


def paths(rep):
    return [p for p, _ in rep.calls]


def test_beat_registers_service_then_workers_and_heartbeats_idle():
    rep = FakeReporter(workers=("policy", "auto-publish"))
    rep._beat()
    assert paths(rep)[:2] == ["/services/register", "/services/S1/heartbeat"]
    assert ("/workers/W-policy/heartbeat", {"status": "IDLE"}) in rep.calls
    assert ("/workers/W-auto-publish/heartbeat", {"status": "IDLE"}) in rep.calls


def test_stopping_marks_workers_stopped():
    rep = FakeReporter(workers=("policy",))
    rep._beat()
    rep.calls.clear()
    rep._beat(stopping=True)
    assert ("/services/S1/heartbeat", {"instance_id": "svc-api", "stopping": True}) in rep.calls
    assert ("/workers/W-policy/status", {"status": "STOPPED"}) in rep.calls


def test_log_lines_become_jobs_and_failures_mark_worker_unhealthy():
    rep = FakeReporter(workers=("policy",))
    rep.initialize()
    try:
        log = logging.getLogger("services.policy_worker_loop")
        log.setLevel(logging.INFO)
        log.info("[policy] started, interval=3600s")  # not a cycle
        log.info("[policy] {'intake': 1}")
        log.info("some unrelated line")
        log.error("[policy] worker cycle failed")
        deadline = time.time() + 5
        while time.time() < deadline and sum(p == "/jobs" for p in paths(rep)) < 2:
            time.sleep(0.05)
    finally:
        rep.shutdown()
    jobs = [b for p, b in rep.calls if p == "/jobs"]
    assert [j["status"] for j in jobs] == ["COMPLETED", "FAILED"]
    assert jobs[0]["worker_name"] == "policy" and jobs[1]["error"]["message"]
    assert "policy" in rep.worker_failed


def test_platform_errors_never_raise():
    rep = FakeReporter(workers=("policy",))

    def boom(path, body):
        raise RuntimeError("down")

    rep._post = boom
    rep._beat()
    rep._report_cycle("policy", False, "x")


def test_only_declared_workers_are_reported():
    rep = FakeReporter(workers=("policy",))  # google-trends not declared (disabled)
    rep.initialize()
    try:
        log = logging.getLogger("services.test")
        log.setLevel(logging.INFO)
        log.info("[google-trends] geo=VN keywords=10")
        log.info("[policy] {'ok': 1}")
        deadline = time.time() + 5
        while time.time() < deadline and not any(p == "/jobs" for p, _ in rep.calls):
            time.sleep(0.05)
    finally:
        rep.shutdown()
    jobs = [b for p, b in rep.calls if p == "/jobs"]
    assert [j["worker_name"] for j in jobs] == ["policy"]
    registered = [b["worker_name"] for p, b in rep.calls if p == "/workers/register"]
    assert registered == ["policy"]
