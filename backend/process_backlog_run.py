"""One-off: drain the category-recompute backlog in chunks, with progress
logging. Safe alongside the live story-api service (atomic job claiming).
Smaller chunk size (300) than the first attempt to reduce CPU contention
with the live service on this box. Run once, then delete this file.
"""

import sys
import time

from services.pipeline_job_submitter import PipelineJobSubmitter
from pipeline.story_pipeline_worker import StoryPipelineWorker
from settings.db import get_db

db = get_db()
CHUNK = 300

submitter = PipelineJobSubmitter(db)
worker = StoryPipelineWorker(db)

start_pending = db.cluster_jobs.count_documents({"status": {"$in": ["pending", "queued"]}})
print(f"start: total pending={start_pending}", flush=True)

batch_num = 0
while True:
    batch_num += 1
    t0 = time.monotonic()
    submitted = submitter.submit_batch(100)
    result = worker.process_queued_jobs(CHUNK)
    elapsed = time.monotonic() - t0

    total_pending = db.cluster_jobs.count_documents({"status": {"$in": ["pending", "queued"]}})
    recompute_pending = db.cluster_jobs.count_documents(
        {"trigger": "category-recompute", "status": {"$in": ["pending", "queued"]}}
    )
    print(
        f"batch {batch_num}: submitted_fresh={len(submitted)} "
        f"clustering={result['clustering']} verification={result['verification']} "
        f"context={result['context']} elapsed={elapsed:.1f}s "
        f"total_pending={total_pending} category_recompute_pending={recompute_pending}",
        flush=True,
    )
    sys.stdout.flush()

    if recompute_pending == 0:
        print("DONE: category-recompute backlog fully drained.", flush=True)
        break
    if result["clustering"]["completed"] == 0 and result["clustering"]["ineligible"] == 0 and result["clustering"]["failed"] == 0:
        print("STOPPING: no progress this batch.", flush=True)
        break
