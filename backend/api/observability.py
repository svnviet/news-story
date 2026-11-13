"""Reports this service, its background workers and their runs to the Obskit
platform.

Talks to the platform's REST API directly with `requests` instead of the
svn-obskit SDK: the SDK is a private repo and 0.1.0 imports `resource`
(POSIX-only), so it can't be installed/imported on this Windows host.

What gets reported:
  * service   -- POST /services/register + heartbeat; stopping=true on exit.
  * workers   -- one per in-process loop declared with .worker() (heartbeated
                 IDLE, or UNHEALTHY after a failed cycle, STOPPED on exit).
  * jobs      -- one per loop cycle (COMPLETED/FAILED). The loops already log
                 "[<worker>] <result>" per cycle and log.exception on failure,
                 so a logging handler turns those lines into jobs; the loops
                 themselves stay untouched.

Inert unless OBSKIT_PLATFORM_URL and OBSKIT_API_KEY are set. Every platform
call is best-effort: failures are logged and retried on the next beat, never
raised into the service, and job events are queued so logging never blocks.

Env: OBSKIT_PLATFORM_URL, OBSKIT_API_KEY, OBSKIT_INSTANCE_ID (fixed, one per
process; defaults to "<service>-api"), OBSKIT_ENVIRONMENT,
OBSKIT_SERVICE_VERSION, OBSKIT_SERVICE_NAME, OBSKIT_HEARTBEAT_SECONDS.
"""

import itertools
import logging
import os
import queue
import re
import socket
import threading
import time

import requests

logger = logging.getLogger(__name__)

SERVICE_NAME = os.environ.get("OBSKIT_SERVICE_NAME", "story-intelligence")
_TIMEOUT = 5
# "[name] ..." log prefix the background loops use; only names declared via
# ObskitReporter.worker() are reported.
_PREFIX = re.compile(r"^\[([a-z0-9][a-z0-9_-]*)\]\s*(.*)", re.S)
# "[name] started, interval=..." marks a loop starting, not a finished cycle.
_NOT_A_CYCLE = re.compile(r"^started\b")


class _CycleLogHandler(logging.Handler):
    """Queues one event per '[worker] ...' log line of a declared worker
    (never blocks, drops if the sender is far behind)."""

    def __init__(self, events: "queue.Queue", worker_names: list):
        super().__init__(level=logging.INFO)
        self.events = events
        self.worker_names = worker_names

    def emit(self, record):
        try:
            match = _PREFIX.match(record.getMessage())
            if (
                not match
                or match.group(1) not in self.worker_names
                or _NOT_A_CYCLE.match(match.group(2))
            ):
                return
            self.events.put_nowait(
                (match.group(1), record.levelno >= logging.ERROR, match.group(2))
            )
        except Exception:
            pass  # observability must never break logging


class ObskitReporter:
    def __init__(
        self,
        platform_url: str,
        api_key: str,
        *,
        service_name: str,
        instance_id: str,
        environment: str = "unknown",
        service_version: str | None = None,
        heartbeat_seconds: float = 30,
    ):
        self.base = platform_url.rstrip("/")
        self.service_name = service_name
        self.instance_id = instance_id
        self.environment = environment
        self.service_version = service_version
        self.heartbeat_seconds = heartbeat_seconds
        self.worker_names: list[str] = []
        self.service_id: str | None = None
        self.worker_ids: dict[str, str] = {}
        self.worker_failed: set[str] = set()
        self._http = requests.Session()
        self._http.headers["X-API-Key"] = api_key
        self._events: queue.Queue = queue.Queue(maxsize=1000)
        self._handler = _CycleLogHandler(self._events, self.worker_names)
        self._job_seq = itertools.count(1)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- HTTP ---------------------------------------------------------------

    def _post(self, path: str, body: dict):
        response = self._http.post(self.base + path, json=body, timeout=_TIMEOUT)
        response.raise_for_status()
        return response.json()

    def _identity(self) -> dict:
        return {"service_name": self.service_name, "instance_id": self.instance_id}

    # -- registration / heartbeat ------------------------------------------

    def _register_service(self) -> bool:
        try:
            out = self._post(
                "/services/register",
                {
                    **self._identity(),
                    "environment": self.environment,
                    "service_version": self.service_version,
                    "hostname": socket.gethostname(),
                },
            )
            self.service_id = out["service_id"]
            return True
        except Exception as exc:
            logger.warning("obskit: register failed (%s); will retry", exc)
            return False

    def _register_worker(self, name: str) -> None:
        try:
            out = self._post(
                "/workers/register",
                {
                    **self._identity(),
                    "worker_name": name,
                    "environment": self.environment,
                    "service_version": self.service_version,
                    "worker_type": "loop",
                },
            )
            self.worker_ids[name] = out["id"]
        except Exception as exc:
            logger.warning("obskit: worker %s register failed (%s)", name, exc)

    def _beat(self, *, stopping: bool = False) -> None:
        if not self.service_id and not self._register_service():
            return
        try:
            self._post(
                f"/services/{self.service_id}/heartbeat",
                {"instance_id": self.instance_id, "stopping": stopping},
            )
        except Exception as exc:
            logger.warning("obskit: heartbeat failed (%s)", exc)
            self.service_id = None  # re-register service and workers next beat
            self.worker_ids.clear()
            return
        for name in tuple(self.worker_names):
            if name not in self.worker_ids:
                self._register_worker(name)
            worker_id = self.worker_ids.get(name)
            if not worker_id:
                continue
            if stopping:
                status = "STOPPED"
            else:
                status = "UNHEALTHY" if name in self.worker_failed else "IDLE"
            try:
                path = "status" if stopping else "heartbeat"
                self._post(f"/workers/{worker_id}/{path}", {"status": status})
            except Exception as exc:
                logger.warning("obskit: worker %s heartbeat failed (%s)", name, exc)
                self.worker_ids.pop(name, None)

    # -- jobs ---------------------------------------------------------------

    def _report_cycle(self, worker: str, failed: bool, text: str) -> None:
        if failed:
            self.worker_failed.add(worker)
        else:
            self.worker_failed.discard(worker)
        job = {
            **self._identity(),
            "external_job_id": f"{worker}-{int(time.time())}-{next(self._job_seq)}",
            "status": "FAILED" if failed else "COMPLETED",
            "environment": self.environment,
            "worker_name": worker,
            "metadata": {"summary": text[:500]},
        }
        if failed:
            job["error"] = {"message": text[:500]}
        try:
            self._post("/jobs", job)
        except Exception as exc:
            logger.warning("obskit: job report failed (%s)", exc)

    # -- lifecycle ----------------------------------------------------------

    def worker(self, name: str) -> str:
        """Declare a background worker (the "[name]" its loop logs with).
        Call it where the loop is started, so a worker disabled by config is
        never reported. Idempotent."""
        if name not in self.worker_names:
            self.worker_names.append(name)
        return name

    def _run(self) -> None:
        next_beat = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= next_beat:
                self._beat()
                next_beat = time.monotonic() + self.heartbeat_seconds
            try:
                event = self._events.get(timeout=max(0.1, next_beat - time.monotonic()))
            except queue.Empty:
                continue
            self._report_cycle(*event)

    def initialize(self) -> None:
        logging.getLogger().addHandler(self._handler)
        # Own thread so startup never waits on the network.
        self._thread = threading.Thread(target=self._run, name="obskit", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        logging.getLogger().removeHandler(self._handler)
        if self.service_id:
            self._beat(stopping=True)  # intentional stop -> STOPPED, not a crash


class _NoopObservability:
    def worker(self, name):
        return name

    def initialize(self):
        pass

    def shutdown(self):
        pass


def setup_observability(app=None):
    """Returns an object with initialize()/shutdown() for the app lifespan."""
    url = os.environ.get("OBSKIT_PLATFORM_URL")
    key = os.environ.get("OBSKIT_API_KEY")
    if not url or not key:
        return _NoopObservability()
    return ObskitReporter(
        url,
        key,
        service_name=SERVICE_NAME,
        instance_id=os.environ.get("OBSKIT_INSTANCE_ID", f"{SERVICE_NAME}-api"),
        environment=os.environ.get("OBSKIT_ENVIRONMENT", "unknown"),
        service_version=os.environ.get("OBSKIT_SERVICE_VERSION"),
        heartbeat_seconds=float(os.environ.get("OBSKIT_HEARTBEAT_SECONDS", "30")),
    )
