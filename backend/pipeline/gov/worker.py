"""Durable worker: gov documents -> gov clusters (+ news attached, fact sheet).

A stage of the single StoryPipelineWorker, next to clustering / verification /
context, with the same job model (pending -> processing -> completed/failed,
leases, retries via MongoJobWorker).

Work is discovered, not pushed: a document needs a job when something that
feeds its cluster changed since it was last processed, namely its PDF text, a
news cluster that cites it, or a fact-sheet revision of such a cluster. The
change signature is kept per document, so a quiet tick costs one scan and
creates no jobs, and a failed job is found again by the next scan.
"""

import hashlib
import logging
import time

from job_worker import PIPELINE_PRIORITY, MongoJobWorker, enqueue_latest
from policy.gov_clusters import CITATION_CONFIDENCE, WINDOW_DAYS, GovClusterService
from services.gov_cluster_adapter import GovClusterAdapter

logger = logging.getLogger("story_api.gov")

DISCOVER_INTERVAL_SECONDS = 300
JOB_VERSION = "gov-cluster-v1"


class GovClusterWorker(MongoJobWorker):
    def __init__(self, db, max_attempts=3, lease_minutes=15, discover_interval=DISCOVER_INTERVAL_SECONDS):
        super().__init__(db.gov_cluster_jobs, max_attempts=max_attempts, lease_minutes=lease_minutes)
        self.db = db
        self.store = GovClusterAdapter(db)
        self.service = GovClusterService(self.store)
        self.state = db.gov_cluster_state
        self.discover_interval = discover_interval
        self._last_discovery = 0.0

    # ---- discovery ------------------------------------------------------

    def signatures(self) -> dict[str, str]:
        """document_number -> signature of everything that feeds its cluster."""
        docs = self.service.eligible_documents()
        snapshots = {
            str(row["item_id"]): row.get("content_hash")
            for row in self.db.gov_item_snapshots.find(
                {"item_id": {"$in": [d["_id"] for d in docs]}}, {"item_id": 1, "content_hash": 1}
            )
        }
        out = {}
        for doc in docs:
            number = doc["document_number"]
            cited = self.store.cited_cluster_ids([number], CITATION_CONFIDENCE)
            revisions = self.store.sheet_revisions(cited)
            raw = "|".join(
                [snapshots.get(str(doc["_id"])) or "", doc.get("title") or "", JOB_VERSION]
                + [f"{c}:{revisions.get(c, 0)}" for c in cited]
            )
            out[number] = hashlib.sha1(raw.encode()).hexdigest()
        return out

    def discover(self, force: bool = False) -> int:
        if not force and time.monotonic() - self._last_discovery < self.discover_interval:
            return 0
        self._last_discovery = time.monotonic()
        queued = 0
        for number, signature in self.signatures().items():
            seen = self.state.find_one({"_id": number})
            if seen and seen.get("signature") == signature:
                continue
            enqueue_latest(
                self.jobs, {"document_number": number},
                {"signature": signature, "priority": PIPELINE_PRIORITY, "input_version": JOB_VERSION},
            )
            queued += 1
        return queued

    # ---- processing -----------------------------------------------------

    def run(self, limit: int = 100) -> dict:
        counters = {"discovered": self.discover(), "completed": 0, "failed": 0,
                    "created": 0, "updated": 0, "unchanged": 0, "waiting": 0}
        jobs = []
        for _ in range(max(0, limit)):
            job = self.claim()
            if not job:
                break
            jobs.append(job)
        if not jobs:
            return counters
        # One grouping pass serves the whole batch: grouping looks at every
        # document of the window, so doing it per job would repeat the work.
        try:
            result = self.service.run(only={job["document_number"] for job in jobs})
        except Exception as exc:
            logger.exception("[gov] batch of %s job(s) failed", len(jobs))
            for job in jobs:
                self.finish(job, "failed", error=f"{type(exc).__name__}: {exc}")
            counters["failed"] += len(jobs)
            return counters
        for key in ("created", "updated", "unchanged", "waiting"):
            counters[key] = result.get(key, 0)
        for job in jobs:
            self.state.update_one(
                {"_id": job["document_number"]}, {"$set": {"signature": job.get("signature")}}, upsert=True
            )
            self.finish(job, "completed", result={"batch": len(jobs)})
        counters["completed"] += len(jobs)
        return counters
