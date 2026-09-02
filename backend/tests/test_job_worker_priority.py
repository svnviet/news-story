from datetime import datetime, timedelta, timezone

import mongomock
from job_worker import (
    MANUAL_PRIORITY,
    SCHEDULE_PRIORITY,
    MongoJobWorker,
    enqueue_latest,
)


def test_manual_job_is_claimed_before_older_scheduled_job():
    jobs = mongomock.MongoClient().db.jobs
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    jobs.insert_one(
        {
            "name": "scheduled",
            "status": "pending",
            "attempts": 0,
            "priority": SCHEDULE_PRIORITY,
            "queued_at": old,
        }
    )
    enqueue_latest(
        jobs, {"name": "manual"}, {"priority": MANUAL_PRIORITY, "trigger": "manual"}
    )

    claimed = MongoJobWorker(jobs).claim()

    assert claimed["name"] == "manual"
    assert claimed["priority"] == MANUAL_PRIORITY


def test_fifo_is_preserved_between_jobs_with_the_same_priority():
    jobs = mongomock.MongoClient().db.jobs
    now = datetime.now(timezone.utc)
    for name, queued_at in (("first", now - timedelta(minutes=2)), ("second", now)):
        jobs.insert_one(
            {
                "name": name,
                "status": "pending",
                "attempts": 0,
                "priority": MANUAL_PRIORITY,
                "queued_at": queued_at,
            }
        )

    assert MongoJobWorker(jobs).claim()["name"] == "first"
