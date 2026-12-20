"""Queue for the rematch layer: one job per date slice, run only while RAM is free.

    python -m pipeline.clustering.rematch_queue enqueue --from-days 30 --slice-days 1
    python -m pipeline.clustering.rematch_queue run
    python -m pipeline.clustering.rematch_queue status

Jobs are dry-run unless enqueued with ``--apply`` AND the worker is started with
``--allow-apply`` (two switches, so a stray worker never merges). A dry-run job
stores the merges it would make in ``cluster_rematch_plans`` for review.

Memory: before claiming a job and before every small batch the worker checks
available RAM (psutil). Below the floor it stops what it is doing, puts the job
back as pending with its cursor (no attempt is burned) and waits. Batches are
small and the process keeps no state between them.
"""

import argparse
import gc
import json
import time
from datetime import datetime, timedelta, timezone

import psutil
from job_worker import MANUAL_PRIORITY, MongoJobWorker, enqueue_latest
from repositories import ensure_indexes
from settings.config import _float_env, _int_env
from settings.db import get_db

from .rematch import SELECT_FLAGGED, SELECT_SINGLETONS, ClusterRematchService

JOB_KIND = "cluster_rematch"
MIN_FREE_MB = _int_env("SI_REMATCH_MIN_FREE_MB", 3072)
MIN_FREE_PERCENT = _float_env("SI_REMATCH_MIN_FREE_PERCENT", 15.0)
BATCH_SIZE = _int_env("SI_REMATCH_BATCH_SIZE", 25)


class MemoryGate:
    """True only when both free-RAM floors (absolute and percentage) hold."""

    def __init__(
        self, min_free_mb=MIN_FREE_MB, min_free_percent=MIN_FREE_PERCENT, probe=None
    ):
        self.min_free_mb = min_free_mb
        self.min_free_percent = min_free_percent
        self.probe = probe or psutil.virtual_memory

    def snapshot(self) -> dict:
        memory = self.probe()
        return {
            "available_mb": round(memory.available / 1024 / 1024),
            "available_percent": round(100 * memory.available / memory.total, 1),
        }

    def ok(self) -> bool:
        state = self.snapshot()
        return (
            state["available_mb"] >= self.min_free_mb
            and state["available_percent"] >= self.min_free_percent
        )


def enqueue_slices(
    db,
    *,
    from_days: float,
    slice_days: float = 1,
    select: str = SELECT_FLAGGED,
    min_title: float = 0.55,
    max_gap_hours: float = 48,
    apply: bool = False,
    now=None,
) -> int:
    """One job per slice, newest slice first (newest stories matter most)."""
    now = now or datetime.now(timezone.utc)
    oldest = now - timedelta(days=from_days)
    step = timedelta(days=slice_days)
    end, count = now, 0
    while end > oldest:
        start = max(oldest, end - step)
        identity = {
            "kind": JOB_KIND,
            "slice_start": start,
            "slice_end": end,
            "select": select,
            "apply": apply,
        }
        enqueue_latest(
            db.cluster_rematch_jobs,
            identity,
            {
                "min_title": min_title,
                "max_gap_hours": max_gap_hours,
                "cursor": None,
                "totals": {},
                # newer slices first: priority falls with age
                "priority": MANUAL_PRIORITY - min(99, int((now - end).days)),
            },
        )
        count += 1
        end = start
    return count


class RematchWorker(MongoJobWorker):
    def __init__(
        self,
        db,
        gate=None,
        allow_apply=False,
        batch_size=BATCH_SIZE,
        max_attempts=3,
        lease_minutes=15,
    ):
        super().__init__(
            db.cluster_rematch_jobs,
            max_attempts=max_attempts,
            lease_minutes=lease_minutes,
        )
        self.db = db
        self.gate = gate or MemoryGate()
        self.allow_apply = allow_apply
        self.batch_size = batch_size
        self.service = ClusterRematchService(db)

    def run(self, max_jobs=1, max_batches=None) -> dict:
        """Process up to `max_jobs` slices. Returns counters; ``paused`` is True
        when RAM fell below the floor (work resumes on the next call)."""
        counters = {"completed": 0, "failed": 0, "batches": 0, "paused": False}
        for _ in range(max(0, max_jobs)):
            if not self.gate.ok():
                counters["paused"] = True
                break
            job = self.claim({} if self.allow_apply else {"apply": False})
            if not job:
                break
            try:
                outcome = self._work(job, counters, max_batches)
            except Exception as exc:
                self.finish(job, "failed", error=f"{type(exc).__name__}: {exc}")
                counters["failed"] += 1
                continue
            if outcome == "paused":
                counters["paused"] = True
                break
            if outcome == "limit":
                break
            counters["completed"] += 1
        return counters

    def _release(self, job, totals, cursor):
        """Back to pending with progress kept; the claim's attempt is refunded
        because nothing failed -- the machine just had no memory to spare."""
        self.jobs.update_one(
            {"_id": job["_id"]},
            {
                "$set": {
                    "status": "pending",
                    "cursor": cursor,
                    "totals": totals,
                    "updated_at": datetime.now(timezone.utc),
                },
                "$inc": {"attempts": -1},
            },
        )

    def _work(self, job, counters, max_batches):
        totals = dict(job.get("totals") or {})
        cursor = job.get("cursor")
        while True:
            if not self.gate.ok():
                self._release(job, totals, cursor)
                return "paused"
            if max_batches is not None and counters["batches"] >= max_batches:
                self._release(job, totals, cursor)
                return "limit"
            result = self.service.run(
                limit=self.batch_size,
                select=job["select"],
                min_title=job["min_title"],
                max_gap_hours=job["max_gap_hours"],
                apply=job["apply"],
                start=job["slice_start"],
                end=job["slice_end"],
                after=cursor,
            )
            counters["batches"] += 1
            for key in ("visited", "merge", "no_match", "grown", "skipped"):
                totals[key] = totals.get(key, 0) + result.get(key, 0)
            if not job["apply"]:
                self._store_plan(job, result["decisions"])
            cursor, exhausted = result["next_cursor"], result["exhausted"]
            now = datetime.now(timezone.utc)
            # progress + heartbeat (keeps the lease from looking stale)
            self.jobs.update_one(
                {"_id": job["_id"]},
                {
                    "$set": {
                        "cursor": cursor,
                        "totals": totals,
                        "started_at": now,
                        "updated_at": now,
                    }
                },
            )
            del result
            gc.collect()
            if exhausted:
                break
        self.finish(job, "completed", result=totals)
        return "done"

    def _store_plan(self, job, decisions):
        merges = [d for d in decisions if d["action"] == "merge"]
        if merges:
            self.db.cluster_rematch_plans.insert_many(
                [
                    {**d, "membership_id": str(d["membership_id"]), "job_id": job["_id"]}
                    for d in merges
                ]
            )


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    enq = sub.add_parser("enqueue")
    enq.add_argument("--from-days", type=float, required=True)
    enq.add_argument("--slice-days", type=float, default=1)
    enq.add_argument(
        "--select", choices=[SELECT_FLAGGED, SELECT_SINGLETONS], default=SELECT_FLAGGED
    )
    enq.add_argument("--min-title", type=float, default=0.55)
    enq.add_argument("--max-gap-hours", type=float, default=48)
    enq.add_argument("--apply", action="store_true")
    run = sub.add_parser("run")
    run.add_argument("--allow-apply", action="store_true")
    run.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    run.add_argument("--poll-seconds", type=int, default=30)
    run.add_argument("--max-wait-minutes", type=int, default=120)
    sub.add_parser("status")
    return parser.parse_args()


def main():
    args = parse_args()
    db = get_db("core")
    ensure_indexes(db)
    if args.command == "enqueue":
        n = enqueue_slices(
            db,
            from_days=args.from_days,
            slice_days=args.slice_days,
            select=args.select,
            min_title=args.min_title,
            max_gap_hours=args.max_gap_hours,
            apply=args.apply,
        )
        print(f"enqueued {n} slice job(s), apply={args.apply}")
    elif args.command == "status":
        for status in ("pending", "processing", "completed", "failed"):
            print(status, db.cluster_rematch_jobs.count_documents({"status": status}))
        print("memory", MemoryGate().snapshot(), "ok" if MemoryGate().ok() else "LOW")
    else:
        worker = RematchWorker(
            db, allow_apply=args.allow_apply, batch_size=args.batch_size
        )
        waited = 0.0
        while True:
            counters = worker.run(max_jobs=1)
            print(json.dumps(counters), flush=True)
            if counters["paused"]:
                if waited >= args.max_wait_minutes * 60:
                    print("still low on memory, giving up for now")
                    break
                time.sleep(args.poll_seconds)
                waited += args.poll_seconds
                continue
            waited = 0.0
            if not counters["completed"] and not counters["failed"]:
                break


if __name__ == "__main__":
    main()
