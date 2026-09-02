"""Backfill YouTube publication mappings from existing video jobs.

Dry-run by default. Production usage:
    PYTHONPATH=backend python backend/migrate_cluster_publications.py --apply
"""

import argparse
import hashlib
from datetime import datetime, timezone

from repositories import ClusterPublicationRepository
from settings.db import get_db

STATUS_MAP = {
    "PUBLISHED": "published",
    "UPLOADING": "uploading",
    "UPLOAD_FAILED": "failed",
}


def backfill(db, *, apply=False):
    publications = ClusterPublicationRepository(db)
    publications.ensure_indexes()
    counters = {"eligible": 0, "created": 0, "existing": 0}

    for job in db.cluster_video_jobs.find({"status": {"$in": list(STATUS_MAP)}}):
        cluster_id = job["cluster_id"]
        counters["eligible"] += 1
        if publications.get(cluster_id, "youtube"):
            counters["existing"] += 1
            continue
        if not apply:
            continue

        now = datetime.now(timezone.utc)
        suffix = hashlib.sha256(f"{cluster_id}|youtube".encode()).hexdigest()[:12]
        status = STATUS_MAP[job["status"]]
        document = {
            "publication_id": f"publication_{suffix}",
            "cluster_id": cluster_id,
            "platform": "youtube",
            "destination_id": None,
            "status": status,
            "attempts": 1,
            "upload_job_id": job.get("yb_job_id"),
            "public_url": job.get("youtube_url"),
            "created_at": job.get("published_at") or now,
            "updated_at": now,
        }
        if status == "published":
            document["published_at"] = job.get("published_at") or now
        if status == "failed":
            document["last_error"] = job.get("error_message")
        publications.collection.insert_one(document)
        counters["created"] += 1

    return counters


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply", action="store_true", help="write mappings; otherwise report only"
    )
    args = parser.parse_args()
    result = backfill(get_db("core"), apply=args.apply)
    mode = "APPLY" if args.apply else "DRY RUN"
    print(f"{mode}: {result}")
