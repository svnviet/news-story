"""Reports this service, its background loops and the video pipeline to the
OBS platform through the svn-obskit SDK.

Inert until OBSKIT_PLATFORM_URL and OBSKIT_API_KEY are both set: nothing is
initialized (no JSON log handler, no heartbeat thread, no network), and every
helper here degrades to a no-op, so the service behaves exactly as before.

Env (see backend/.env.example): OBSKIT_PLATFORM_URL, OBSKIT_API_KEY,
OBSKIT_ENVIRONMENT, OBSKIT_SERVICE_VERSION, OBSKIT_INSTANCE_ID (fixed, one per
process), OBSKIT_OUTBOX_PATH, OBSKIT_OTLP_ENDPOINT, OBSKIT_METRICS_PORT.
"""

import contextlib
import itertools
import logging
import os
import time

SERVICE_NAME = os.environ.get("OBSKIT_SERVICE_NAME", "story-intelligence")
# A fixed instance id keeps a restart from registering a duplicate instance
# (the SDK otherwise appends host, pid and a random suffix).
os.environ.setdefault("OBSKIT_INSTANCE_ID", f"{SERVICE_NAME}-api")
os.environ.setdefault("OBSKIT_ENVIRONMENT", "production")

logger = logging.getLogger(__name__)


class Telemetry:
    def __init__(self):
        self._sdk = None  # built once, so /metrics and initialize() share it
        self._obs = None  # set only while initialized
        self._workers = {}
        self._job_seq = itertools.count(1)

    @property
    def enabled(self) -> bool:
        return self._obs is not None

    @staticmethod
    def configured() -> bool:
        return bool(
            os.environ.get("OBSKIT_PLATFORM_URL") and os.environ.get("OBSKIT_API_KEY")
        )

    def initialize(self):
        """Once per process, before any worker() call: the SDK only heartbeats
        workers that exist after initialize()."""
        if self._obs is not None or not self.configured():
            return
        try:
            self._obs = self._sdk_instance().initialize()
        except Exception:
            self._obs = None
            logger.exception("obskit: initialize failed; continuing without it")

    def shutdown(self):
        """Marks a planned stop as STOPPED instead of a crash."""
        if self._obs is None:
            return
        obs, self._obs = self._obs, None
        self._workers.clear()
        self._sdk = None  # a later initialize() starts from a fresh SDK object
        try:
            obs.shutdown()
        except Exception:
            logger.exception("obskit: shutdown failed")

    def _sdk_instance(self):
        if self._sdk is None:
            from svn_obskit import Observability

            self._sdk = Observability(SERVICE_NAME)
        return self._sdk

    def mount_metrics(self, app, path="/metrics"):
        """Prometheus scrape route; answers 503 until initialize() has run."""
        try:
            self._sdk_instance().mount_metrics(app, path)
        except Exception:
            logger.warning("obskit: /metrics not mounted", exc_info=True)

    def worker(self, name: str, worker_type: str = "loop"):
        if self._obs is None:
            return None
        if name not in self._workers:
            self._workers[name] = self._obs.worker(name, worker_type=worker_type)
        return self._workers[name]

    def cycle(self, name: str, **metadata):
        """One cycle of a background loop as one OBS job on that loop's worker.
        Raise inside the `with` to mark the job FAILED; the caller catches."""
        worker = self.worker(name)
        if worker is None:
            return contextlib.nullcontext()
        job_id = f"{name}-{int(time.time())}-{next(self._job_seq)}"
        return worker.job(job_id, metadata=metadata or None)

    def tracker(self):
        if self._obs is None:
            return None
        return self._obs.tracker


telemetry = Telemetry()
